"""Scenario transactions, authorization and private file lifecycle."""
import hashlib
import json
import logging
import os
import re
import shutil
import tempfile
import time
import uuid
from datetime import timedelta
from pathlib import Path

from sqlalchemy import delete, func, select, update

from agent.agent_studio.scenario_data import (
    MAX_CELLS, MAX_ROWS, ScenarioLimit, contract, inspect_table, load_training, number, timestamp,
)
from agent.agent_studio.scenario_import import read_result
from agent.agent_studio.scenario_model import predict, train
from agent.agent_studio.service import AgentStudioNotFound, AgentStudioPermissionError, AgentStudioService
from config import config
from models.agent_studio.entities import StudioAgent
from models.agent_studio.scenario import ScenarioDataset as Dataset, ScenarioFeedback as Feedback
from models.agent_studio.scenario import ScenarioModel as Model, ScenarioPrediction as Prediction
from models.storage.database import get_database

logger = logging.getLogger(__name__)
ID = re.compile(r"[0-9a-f]{32}")
LEASE = timedelta(seconds=60)


class ScenarioConflict(ValueError):
    pass


def encode(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def digest(value):
    return hashlib.sha256(encode(value).encode()).hexdigest()


def uid():
    return uuid.uuid4().hex


def request_id(payload):
    value = payload.get("request_id")
    if not isinstance(value, str) or not ID.fullmatch(value):
        raise ValueError("request_id 必须为 32 位小写十六进制 UUID")
    return value


def pagination(payload, key="page"):
    page, size = payload.get(key, 1), payload.get("page_size", 20)
    if type(page) is not int or not 1 <= page <= 1_000_000 or type(size) is not int or not 1 <= size <= 100:
        raise ValueError("页码或分页大小无效")
    return page, size


def paged(session, entity, filters, page, size):
    total = session.scalar(select(func.count()).select_from(entity).where(*filters))
    order = entity.version_no if entity is Model else entity.created_at
    items = session.scalars(select(entity).where(*filters).order_by(order.desc(), entity.id.desc())
                            .offset((page - 1) * size).limit(size)).all()
    return total, items


def dataset_info(row, detailed=False):
    result = dict(dataset_id=row.id, filename=row.filename, sha256=row.sha256,
                  size_bytes=row.size_bytes, created_at=row.created_at.isoformat())
    details = json.loads(row.details)
    result.update(details if detailed else {key: details[key] for key in ("sheet_name", "row_count")})
    return result


def model_info(row, agent, detailed=False):
    result = dict(model_id=row.id, version_no=row.version_no, status=row.status, dataset_id=row.dataset_id or None,
                  source="local" if row.dataset_id else "external",
                  active=agent.scenario_active_model_id == row.id, error=row.error,
                  created_at=row.created_at.isoformat())
    if detailed:
        result.update(schema=json.loads(row.schema_json), schema_hash=row.schema_hash,
                      report=json.loads(row.report) if row.report else None)
    return result


def prediction_info(row):
    result = json.loads(row.result)
    error = None if row.actual is None else result["value"] - row.actual
    return dict(result, model_id=row.model_id, prediction_id=row.id, target_time=row.target_time,
                created_at=row.created_at.isoformat(), actual=row.actual, actual_revision=row.revision,
                error=error, absolute_error=abs(error) if error is not None else None)


class ScenarioService:
    def __init__(self, db=None, root=None):
        self.db = db if db is not None else get_database()
        self.root = Path(root if root is not None else config.FILE_STORAGE_DIR) / "agent-scenarios"

    def initialize(self):
        from client.orm_client import ORMClient
        AgentStudioService(ORMClient(self.db)).init_tables()

    @staticmethod
    def _agent(session, agent_id, user, lock=False, *, published=False):
        statement = select(StudioAgent).where(StudioAgent.id == agent_id)
        agent = session.scalar(statement.with_for_update() if lock else statement)
        if not agent:
            raise AgentStudioNotFound("智能体不存在")
        if published and not agent.api_enabled:
            raise AgentStudioPermissionError("智能体 API 未发布")
        if not published and not AgentStudioService.can_manage({"created_by": agent.created_by}, user):
            raise AgentStudioPermissionError("无权访问该场景")
        if agent.agent_type != "scenario":
            raise ValueError("此入口仅适用于场景型智能体")
        return agent

    @staticmethod
    def _owned(session, entity, agent_id, resource_id):
        if not isinstance(resource_id, str) or not ID.fullmatch(resource_id):
            raise AgentStudioNotFound("场景记录不存在")
        row = session.scalar(select(entity).where(entity.id == resource_id, entity.agent_id == agent_id))
        if row is None:
            raise AgentStudioNotFound("场景记录不存在")
        return row

    def authorize(self, agent_id, user):
        with self.db.transaction() as session:
            self._agent(session, agent_id, user)

    def _path(self, agent_id, dataset_id):
        return self.root / str(agent_id) / dataset_id

    def upload(self, agent_id, user, stream, filename):
        self.authorize(agent_id, user)
        filename = Path(str(filename).replace("\\", "/")).name
        extension = Path(filename).suffix.lower()
        if extension not in (".csv", ".xlsx") or len(filename) > 255:
            raise ValueError("请选择文件名不超过 255 字符的 CSV 或 XLSX")
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        size, checksum = 0, hashlib.sha256()
        temporary = final = None
        try:
            with tempfile.NamedTemporaryFile(dir=self.root, prefix=".upload-", delete=False) as output:
                temporary = Path(output.name)
                limit = min(int(config.FILE_STORAGE_MAX_BYTES), 256 * 1024**2)
                for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                    size += len(chunk)
                    if size > limit:
                        raise ScenarioLimit(f"上传文件超过 {limit // 1024**2} MiB")
                    checksum.update(chunk)
                    output.write(chunk)
            details = inspect_table(temporary, extension)
            checksum = checksum.hexdigest()
            with self.db.transaction() as session:
                self._agent(session, agent_id, user, lock=True)
                cached = session.scalar(select(Dataset).where(Dataset.agent_id == agent_id, Dataset.sha256 == checksum))
                if cached:
                    existing_path = self._path(agent_id, cached.id)
                    if not existing_path.is_file():
                        os.replace(temporary, existing_path)
                    return dataset_info(cached, True)
                dataset_id = uid()
                path = self._path(agent_id, dataset_id)
                path.parent.mkdir(mode=0o700, exist_ok=True)
                os.replace(temporary, path)
                final = path
                row = Dataset(id=dataset_id, agent_id=agent_id, created_by=user["username"],
                              filename=filename, details=encode(details), size_bytes=size, sha256=checksum)
                session.add(row)
                session.flush()
                result = dataset_info(row, True)
            final = None
            return result
        finally:
            for path in (temporary, final):
                if path:
                    path.unlink(missing_ok=True)

    def state(self, agent_id, user, payload):
        with self.db.transaction() as session:
            agent = self._agent(session, agent_id, user)
            dataset_total, datasets = paged(session, Dataset, [Dataset.agent_id == agent_id],
                                            *pagination(payload, "dataset_page"))
            version_total, models = paged(session, Model, [Model.agent_id == agent_id],
                                          *pagination(payload, "version_page"))
            active = session.get(Model, agent.scenario_active_model_id) if agent.scenario_active_model_id else None
            latest = session.scalar(select(Model).where(Model.agent_id == agent_id).order_by(Model.version_no.desc()).limit(1))
            training_status = session.scalar(select(Model.status).where(
                Model.agent_id == agent_id, Model.status.in_(("queued", "running"))
            ).limit(1))
            return dict(active_model=model_info(active, agent, True) if active and active.agent_id == agent_id else None,
                        latest_model=model_info(latest, agent, True) if latest else None,
                        training_status=training_status,
                        datasets=[dataset_info(row) for row in datasets], dataset_total=dataset_total,
                        versions=[model_info(row, agent) for row in models], version_total=version_total)

    def dataset(self, agent_id, user, dataset_id):
        with self.db.transaction() as session:
            self._agent(session, agent_id, user)
            return dataset_info(self._owned(session, Dataset, agent_id, dataset_id), True)

    def model(self, agent_id, user, model_id):
        with self.db.transaction() as session:
            agent = self._agent(session, agent_id, user)
            return model_info(self._owned(session, Model, agent_id, model_id), agent, True)

    def enqueue(self, agent_id, user, payload):
        key = request_id(payload)
        include_feedback = payload.get("include_feedback", False)
        if type(include_feedback) is not bool:
            raise ValueError("include_feedback 必须为布尔值")
        with self.db.transaction() as session:
            agent = self._agent(session, agent_id, user, lock=True)
            dataset = self._owned(session, Dataset, agent_id, payload.get("dataset_id"))
            details = json.loads(dataset.details)
            schema = contract(payload.get("schema"), details["headers"])
            schema_hash = digest(schema)
            signature = digest([dataset.id, schema_hash, include_feedback])
            existing = session.scalar(select(Model).where(Model.agent_id == agent_id, Model.request_id == key))
            if existing:
                if existing.request_hash != signature:
                    raise ScenarioConflict("训练请求 ID 已用于其他内容")
                return model_info(existing, agent)
            busy = session.scalar(select(Model.id).where(Model.agent_id == agent_id,
                                                           Model.status.in_(("queued", "running"))).limit(1))
            if busy:
                raise ScenarioConflict("该场景已有训练任务，请等待结束")
            version = session.scalar(select(func.max(Model.version_no)).where(Model.agent_id == agent_id)) or 0
            row = Model(id=uid(), agent_id=agent_id, version_no=version + 1, dataset_id=dataset.id,
                        request_id=key, request_hash=signature, schema_json=encode(schema),
                        schema_hash=schema_hash, status="queued")
            if include_feedback:
                if schema["order_mode"] != "target_time":
                    raise ValueError("只有按目标时间训练的场景可合并回填")
                cap = min(MAX_ROWS, MAX_CELLS // len(schema["features"])) - details["row_count"]
                feedback = session.execute(select(Prediction.id, Prediction.actual, Prediction.revision).where(
                    Prediction.agent_id == agent_id, Prediction.schema_hash == schema_hash,
                    Prediction.actual.is_not(None), Prediction.target_time.is_not(None),
                ).limit(max(0, cap) + 1)).all()
                if feedback and len(feedback) > cap:
                    raise ScenarioLimit("加上回填后的样本超过训练限制")
                session.add_all(Feedback(model_id=row.id, prediction_id=f.id, actual=f.actual, revision=f.revision)
                                for f in feedback)
            session.add(row)
            session.flush()
            return model_info(row, agent)

    def import_model(self, agent_id, user, stream, filename):
        self.authorize(agent_id, user)
        filename = Path(str(filename).replace("\\", "/")).name
        if Path(filename).suffix.lower() != ".json" or len(filename) > 255:
            raise ValueError("请选择文件名不超过 255 字符的 JSON 训练结果")
        schema, artifact, backtest = read_result(stream)
        try:
            signature = digest([schema, artifact, backtest])
        except UnicodeError:
            raise ValueError("训练结果包含无效的 Unicode 字符") from None
        with self.db.transaction() as session:
            agent = self._agent(session, agent_id, user, lock=True)
            # Only local versions reference a historical dataset. Keep the existing non-null column.
            existing = session.scalar(select(Model).where(
                Model.agent_id == agent_id, Model.dataset_id == "", Model.request_hash == signature
            ))
            if existing:
                return model_info(existing, agent, True)
            version = session.scalar(select(func.max(Model.version_no)).where(Model.agent_id == agent_id)) or 0
            model = Model(id=uid(), agent_id=agent_id, version_no=version + 1, dataset_id="",
                          request_id=uid(), request_hash=signature, schema_json=encode(schema), schema_hash=digest(schema),
                          status="succeeded", artifact=encode(artifact), finished_at=func.current_timestamp(),
                          report=encode(dict(filename=filename, algorithm=artifact["algorithm"], backtest=backtest)))
            session.add(model)
            if agent.scenario_active_model_id is None:
                agent.scenario_active_model_id = model.id
            session.flush()
            return model_info(model, agent, True)

    def activate(self, agent_id, user, model_id, payload):
        if "expected_active_model_id" not in payload:
            raise ValueError("缺少 expected_active_model_id")
        with self.db.transaction() as session:
            agent = self._agent(session, agent_id, user, lock=True)
            model = self._owned(session, Model, agent_id, model_id)
            if model.status != "succeeded":
                raise ScenarioConflict("只能启用已就绪的模型版本")
            if agent.scenario_active_model_id != model_id:
                if agent.scenario_active_model_id != payload["expected_active_model_id"]:
                    raise ScenarioConflict("生效版本已改变，请刷新后重试")
                agent.scenario_active_model_id = model_id
            return model_info(model, agent, True)

    def forecast(self, agent_id, user, payload):
        return self._forecast(agent_id, user, payload)

    def forecast_published(self, agent_id, user, payload):
        return self._forecast(agent_id, user or {"username": "api"}, payload, published=True)

    def _forecast(self, agent_id, user, payload, *, published=False):
        key = request_id(payload)
        features = payload.get("features")
        if not isinstance(features, dict) or len(features) > 128:
            raise ValueError("指标必须按名称提交，最多 128 项")
        try:
            inputs = [features, payload.get("expected_model_id"), payload.get("target_time")]
            if published:
                inputs.append("published")
            signature = digest(inputs)
        except (TypeError, ValueError):
            raise ValueError("预测输入含无效数值") from None
        with self.db.transaction() as session:
            agent = self._agent(session, agent_id, user, lock=True, published=published)
            existing = session.scalar(select(Prediction).where(Prediction.agent_id == agent_id, Prediction.request_id == key))
            if existing:
                if existing.request_hash != signature:
                    raise ScenarioConflict("预测请求 ID 已用于其他内容")
                return prediction_info(existing)
            active = agent.scenario_active_model_id
            if not active:
                raise ScenarioConflict("请先训练或导入模型版本")
            if payload.get("expected_model_id", active) != active:
                raise ScenarioConflict("生效模型已切换，请刷新字段后重试")
            model = session.get(Model, active)
            if model is None or model.agent_id != agent_id or model.status != "succeeded":
                raise RuntimeError("生效模型不可用")
            try:
                schema, artifact = json.loads(model.schema_json), json.loads(model.artifact)
            except (TypeError, ValueError):
                raise RuntimeError(f"版本 {model.version_no} 的模型参数损坏") from None
            when = payload.get("target_time")
            if when is not None:
                when = timestamp(when, schema)
            try:
                value, warnings = predict(artifact, schema, features)
            except RuntimeError as exc:
                raise RuntimeError(f"版本 {model.version_no} {exc}") from None
            features = {field["name"]: number(features[field["name"]], field["type"])
                        for field in schema["features"]}
            row = Prediction(id=uid(), agent_id=agent_id, model_id=active, schema_hash=model.schema_hash,
                             request_id=key, request_hash=signature, features=encode(features), target_time=when,
                             result=encode(dict(value=value, unit=schema["target_unit"], target=schema["target_column"],
                                                version_no=model.version_no, warnings=warnings)), created_by=user["username"])
            session.add(row)
            session.flush()
            return prediction_info(row)

    def predictions(self, agent_id, user, payload):
        page, size = pagination(payload)
        with self.db.transaction() as session:
            self._agent(session, agent_id, user)
            filters = [Prediction.agent_id == agent_id]
            if payload.get("model_id") is not None:
                model = self._owned(session, Model, agent_id, payload["model_id"])
                filters.append(Prediction.model_id == model.id)
            total, rows = paged(session, Prediction, filters, page, size)
            return dict(total=total, page=page, page_size=size, predictions=[prediction_info(row) for row in rows])

    def actual(self, agent_id, user, prediction_id, payload):
        value, expected = number(payload.get("actual")), payload.get("expected_revision")
        if type(expected) is not int or expected < 0:
            raise ValueError("实测修订号无效")
        with self.db.transaction() as session:
            self._agent(session, agent_id, user, lock=True)
            row = self._owned(session, Prediction, agent_id, prediction_id)
            if row.actual != value:
                if row.revision != expected:
                    raise ScenarioConflict("实测已被修改，请刷新后重试")
                number(json.loads(row.result)["value"] - value)
                row.actual, row.actual_at = value, session.scalar(select(func.current_timestamp()))
                row.revision += 1
            return prediction_info(row)

    def delete(self, agent_id, user):
        with self.db.transaction() as session:
            agent = self._agent(session, agent_id, user, lock=True)
            session.execute(delete(Feedback).where(Feedback.model_id.in_(select(Model.id).where(Model.agent_id == agent_id))))
            for entity in (Prediction, Model, Dataset):
                session.execute(delete(entity).where(entity.agent_id == agent_id))
            session.delete(agent)
        try:
            shutil.rmtree(self.root / str(agent_id))
        except FileNotFoundError:
            pass
        except OSError:
            logger.warning("场景文件待后台清理 agent_id=%s", agent_id)
        return True

    def cleanup(self, grace=86400):
        cutoff = time.time() - grace
        for folder in self.root.glob("*"):
            if folder.name.startswith(".upload-") and folder.is_file():
                if folder.stat().st_mtime < cutoff:
                    folder.unlink(missing_ok=True)
            elif folder.is_dir() and not folder.is_symlink() and folder.name.isascii() and folder.name.isdecimal():
                with self.db.transaction() as session:
                    existing = set(session.scalars(select(Dataset.id).where(Dataset.agent_id == int(folder.name))))
                for path in folder.iterdir():
                    if ID.fullmatch(path.name) and path.stat().st_mtime < cutoff and path.name not in existing:
                        path.unlink(missing_ok=True)
                try:
                    folder.rmdir()
                except OSError:
                    pass

    def claim(self):
        with self.db.transaction() as session:
            # Keep the range read and the writes in distinct transactions. Under
            # MySQL REPEATABLE READ, range UPDATE gap locks can otherwise deadlock
            # two consumers as they transition a queued entry to running.
            expired = session.execute(select(Model.id, Model.token).where(
                Model.status == "running", Model.lease_until <= func.current_timestamp()
            ).limit(20)).all()
            candidates = session.execute(select(Model.id, Model.agent_id).where(Model.status == "queued")
                                         .order_by(Model.created_at, Model.id).limit(8)).all()
        for model_id, token in expired:
            with self.db.transaction() as session:
                session.execute(update(Model).where(
                    Model.id == model_id, Model.token == token, Model.status == "running",
                    Model.lease_until <= func.current_timestamp(),
                ).values(status="failed", error="训练租约已过期，请手动重训",
                         finished_at=func.current_timestamp()))
        for model_id, agent_id in candidates:
            token = uid()
            with self.db.transaction() as session:
                now = session.scalar(select(func.current_timestamp()))
                changed = session.execute(update(Model).where(
                    Model.id == model_id, Model.agent_id == agent_id, Model.status == "queued",
                ).values(status="running", token=token, lease_until=now + LEASE)).rowcount
            if changed == 1:
                return agent_id, model_id, token
        return None

    @staticmethod
    def _lease(task):
        agent_id, model_id, token = task
        return (Model.id == model_id, Model.agent_id == agent_id, Model.status == "running",
                Model.token == token, Model.lease_until > func.current_timestamp())

    def renew(self, task):
        with self.db.transaction() as session:
            now = session.scalar(select(func.current_timestamp()))
            return session.execute(update(Model).where(*self._lease(task)).values(lease_until=now + LEASE)).rowcount == 1

    def fit(self, task):
        agent_id, model_id, _ = task
        with self.db.transaction() as session:
            model = session.scalar(select(Model).where(*self._lease(task)))
            if not model:
                return None
            dataset = self._owned(session, Dataset, agent_id, model.dataset_id)
            schema = json.loads(model.schema_json)
            source = self._path(agent_id, dataset.id)
            extension, rows, expected_sha = Path(dataset.filename).suffix.lower(), json.loads(dataset.details)["row_count"], dataset.sha256
            feedback = [(stamp, json.loads(features), actual) for stamp, features, actual in session.execute(
                select(Prediction.target_time, Prediction.features, Feedback.actual).join(
                    Feedback, Feedback.prediction_id == Prediction.id).where(
                    Feedback.model_id == model_id, Prediction.agent_id == agent_id)
            )]
        if not source.is_file():
            raise ValueError("训练源文件已丢失，请重新上传后训练")
        with source.open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != expected_sha:
                raise ValueError("训练源文件摘要不符，请重新上传")
        x, y, times = load_training(source, extension, schema, rows, feedback)
        artifact, report = train(x, y, times, schema)
        serialized = encode(artifact)
        predict(json.loads(serialized), schema, dict(zip(artifact["features"], x[-1].tolist())))
        return serialized, encode(report)

    def finish(self, task, result=None, error=None):
        with self.db.transaction() as session:
            agent = session.scalar(select(StudioAgent).where(StudioAgent.id == task[0]).with_for_update())
            if not agent:
                return False
            changed = session.execute(update(Model).where(*self._lease(task)).values(
                status="succeeded" if result is not None else "failed", error=error,
                artifact=result[0] if result else None, report=result[1] if result else None,
                finished_at=func.current_timestamp(),
            )).rowcount
            if changed == 1 and result is not None and agent.scenario_active_model_id is None:
                agent.scenario_active_model_id = task[1]
            return changed == 1
