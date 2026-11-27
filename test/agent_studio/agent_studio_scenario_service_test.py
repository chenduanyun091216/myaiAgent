import io
import json
from pathlib import Path
from datetime import datetime
from tempfile import TemporaryDirectory

from sqlalchemy import create_engine

from agent.agent_studio.scenario_service import ScenarioConflict, ScenarioService, uid
from agent.agent_studio.service import AgentStudioNotFound, AgentStudioPermissionError, AgentStudioService
from client.orm_client import ORMClient
from models.agent_studio.scenario import ScenarioFeedback, ScenarioModel
from models.storage.database import BusinessDatabase
from test.agent_studio.agent_studio_scenario_model_test import schema_for

ALICE, BOB = {"username": "alice"}, {"username": "bob"}


def expect(error, callback):
    try:
        callback()
    except error:
        return
    raise AssertionError(f"Expected {error.__name__}")


def csv_source():
    return io.BytesIO(("日期,指标,实际\n" + "\n".join(
        f"2025-01-{i:02},{i},{10+4*i}" for i in range(1, 30))).encode())


def test_training_prediction_feedback_and_late_worker():
    with TemporaryDirectory() as directory:
        url = f"sqlite:///{Path(directory) / 'scenario.sqlite'}"
        engine = create_engine(url)
        db = BusinessDatabase(engine)
        studio = AgentStudioService(ORMClient(db))
        agent = studio.create_agent({"name": "预测", "agent_type": "scenario"}, ALICE)
        assert agent["runtime_engine"] == "regression"
        agent_id = agent["id"]
        assert studio.list_agents(BOB) == []
        expect(ValueError, lambda: studio.publish_agent(agent_id, ALICE))
        service = ScenarioService(db, directory)
        expect(AgentStudioPermissionError, lambda: service.state(agent_id, BOB, {}))
        dataset = service.upload(agent_id, ALICE, csv_source(), "input.csv")
        assert service.upload(agent_id, ALICE, csv_source(), "same.csv")["dataset_id"] == dataset["dataset_id"]
        foreign = studio.create_agent({"name":"另一个", "agent_type":"scenario"}, BOB)["id"]
        expect(AgentStudioNotFound, lambda: service.dataset(foreign, BOB, dataset["dataset_id"]))
        schema = schema_for(["指标"], order_mode="target_time", time_column="日期")
        body = dict(request_id=uid(), dataset_id=dataset["dataset_id"], schema=schema)
        first = service.enqueue(agent_id, ALICE, body)
        assert service.enqueue(agent_id, ALICE, body) == first
        expect(ScenarioConflict, lambda: service.enqueue(agent_id, ALICE, dict(body, request_id=uid())))
        job = service.claim()
        assert service.claim() is None
        assert service.renew(job)
        assert service.finish(job, service.fit(job))
        assert not service.finish(job, error="late")
        request = dict(request_id=uid(), features={"指标": 30}, target_time="2025-01-30")
        record = service.forecast(agent_id, ALICE, request)
        assert record["model_id"] == first["model_id"]
        assert abs(record["value"] - 130) < 3
        engine.dispose()
        engine = create_engine(url)
        db = BusinessDatabase(engine)
        service = ScenarioService(db, directory)
        assert service.forecast(agent_id, ALICE, request) == record
        returned = service.actual(agent_id, ALICE, record["prediction_id"], dict(actual=0, expected_revision=0))
        assert returned["actual"] == 0 and returned["actual_revision"] == 1
        expect(ScenarioConflict, lambda: service.actual(agent_id, ALICE, record["prediction_id"],
                                                        dict(actual=1, expected_revision=0)))
        second = service.enqueue(agent_id, ALICE, dict(body, request_id=uid(), include_feedback=True))
        service.actual(agent_id, ALICE, record["prediction_id"], dict(actual=130, expected_revision=1))
        with db.transaction() as session:
            frozen = session.get(ScenarioFeedback, (second["model_id"], record["prediction_id"]))
            assert frozen.actual == 0 and frozen.revision == 1
        job = service.claim()
        assert service.finish(job, service.fit(job))
        assert service.activate(agent_id, ALICE, second["model_id"],
                                {"expected_active_model_id":first["model_id"]})["active"]
        assert service.forecast(agent_id, ALICE, request)["model_id"] == first["model_id"]
        service.activate(agent_id, ALICE, first["model_id"], {"expected_active_model_id":second["model_id"]})
        third = service.enqueue(agent_id, ALICE, dict(body, request_id=uid()))
        expired = service.claim()
        with db.transaction() as session:
            session.get(ScenarioModel, third["model_id"]).lease_until = datetime(2000, 1, 1)
        assert not service.renew(expired)
        assert service.claim() is None
        assert service.model(agent_id, ALICE, third["model_id"])["status"] == "failed"
        assert service.state(agent_id, ALICE, {})["active_model"]["model_id"] == first["model_id"]
        assert service.delete(agent_id, ALICE)
        assert not service.finish(expired, error="late")
        assert not (service.root / str(agent_id)).exists()
        engine.dispose()


def _mysql_process(socket, root, method, args, barrier, queue):
    from sqlalchemy.engine import URL

    url = URL.create("mysql+pymysql", username="root", database="scenario_qa",
                     query={"unix_socket":socket})
    engine = create_engine(url, hide_parameters=True)
    try:
        barrier.wait(15)
        service = ScenarioService(BusinessDatabase(engine), root)
        try:
            queue.put(getattr(service, method)(*args))
        except ScenarioConflict:
            queue.put("conflict")
    except Exception as exc:
        queue.put(("failed", type(exc).__name__))
    finally:
        engine.dispose()


def test_scenario_mysql_worker_races():
    """Opt in with a new disposable skip-networking MySQL and empty scenario_qa database."""
    import multiprocessing
    import os
    import unittest

    from sqlalchemy.engine import URL

    from test.storage.network_guard import allow_unix_socket

    value = os.environ.get("JXAI_TEST_SCENARIO_MYSQL_SOCKET")
    if not value:
        raise unittest.SkipTest("缺少本轮创建的隔离 MySQL")
    socket = Path(value).resolve()
    if (socket.parent.parent != Path("/private/tmp") or not socket.parent.name.startswith("studio-mysql-qa.")
            or socket.name != "mysql.sock" or not socket.is_socket()):
        raise ValueError("必须使用本轮 /private/tmp/studio-mysql-qa.* 下的隔离 MySQL socket")

    context = multiprocessing.get_context("spawn")

    def race(root, *calls):
        queue = context.Queue()
        barrier = context.Barrier(len(calls))
        jobs = [context.Process(target=_mysql_process, args=(str(socket), root, method, args, barrier, queue))
                for method, args in calls]
        for job in jobs:
            job.start()
        try:
            results = [queue.get(timeout=30) for _ in jobs]
            assert all(not (isinstance(row, tuple) and row[0] == "failed") for row in results), results
            return results
        finally:
            for job in jobs:
                job.join(5)
                if job.is_alive():
                    job.terminate()
                    job.join()
            queue.close()
            queue.join_thread()

    url = URL.create("mysql+pymysql", username="root", database="scenario_qa",
                     query={"unix_socket":str(socket)})
    with TemporaryDirectory() as directory, allow_unix_socket(str(socket)):
        engine = create_engine(url, hide_parameters=True)
        db = BusinessDatabase(engine)
        service = ScenarioService(db, directory)
        agent = None
        try:
            studio = AgentStudioService(ORMClient(db))
            agent = studio.create_agent({"name":"场景隔离验收", "agent_type":"scenario"}, ALICE)["id"]
            source = service.upload(agent, ALICE, csv_source(), "source.csv")
            payload = dict(request_id=uid(), dataset_id=source["dataset_id"],
                           schema=schema_for(["指标"], order_mode="target_time", time_column="日期"))
            queued = race(directory, ("enqueue", (agent, ALICE, payload)), ("enqueue", (agent, ALICE, payload)))
            assert queued[0] == queued[1]
            claims = race(directory, ("claim", ()), ("claim", ()))
            assert claims.count(None) == 1
            task = next(job for job in claims if job)
            assert task[1] == queued[0]["model_id"]
            assert service.finish(task, service.fit(task))
            first = task[1]
            second = service.enqueue(agent, ALICE, dict(payload, request_id=uid()))["model_id"]
            task = service.claim()
            assert service.finish(task, service.fit(task))
            request = dict(request_id=uid(), features={"指标":30}, expected_model_id=first)
            switched = race(directory, ("activate", (agent, ALICE, second, {"expected_active_model_id":first})),
                            ("forecast", (agent, ALICE, request)))
            forecasts = [row for row in switched if isinstance(row, dict) and "prediction_id" in row]
            if forecasts:
                assert forecasts[0]["model_id"] == first
                assert race(directory, ("forecast", (agent, ALICE, request)))[0] == forecasts[0]
            else:
                assert "conflict" in switched
            fresh = race(directory, ("forecast", (agent, ALICE, dict(request, request_id=uid(),
                                                                    expected_model_id=second))))[0]
            assert fresh["model_id"] == second and abs(fresh["value"] - 130) < 3
            third = service.enqueue(agent, ALICE, dict(payload, request_id=uid()))
            result_file = io.BytesIO(json.dumps({
                "schema": payload["schema"],
                "artifact": {"format_version": 1, "algorithm": "median", "features": ["指标"],
                             "unit": "kWh", "intercept": 10},
            }).encode())
            import_call = ("import_model", (agent, ALICE, result_file, "external.json"))
            imports = race(directory, import_call, import_call)
            assert imports[0] == imports[1] and not imports[0]["active"]
            state = service.state(agent, ALICE, {})
            assert state["training_status"] == "queued"
            assert state["latest_model"]["model_id"] == imports[0]["model_id"]
            task = service.claim()
            assert task[1] == third["model_id"]
            result = service.fit(task)
            assert service.delete(agent, ALICE)
            agent = None
            assert race(directory, ("finish", (task, result)))[0] is False
        finally:
            if agent is not None:
                service.delete(agent, ALICE)
            engine.dispose()


def test_scene_column_migrates_existing_workshop_rows():
    from sqlalchemy import inspect, text
    from unittest.mock import patch

    with TemporaryDirectory() as directory:
        path = Path(directory) / "old-workshop.sqlite"
        engine = create_engine(f"sqlite:///{path}")
        try:
            with patch("agent.agent_studio.service.get_default_runtime_engine", return_value="agent"):
                service = AgentStudioService(ORMClient(BusinessDatabase(engine)))
                old = service.create_agent({"name":"旧对话助手", "instructions":"回答问题"}, ALICE)
                with engine.begin() as connection:
                    connection.execute(text("ALTER TABLE jxai_agent_studio DROP COLUMN scenario_active_model_id"))
                assert "scenario_active_model_id" not in {
                    column["name"] for column in inspect(engine).get_columns("jxai_agent_studio")
                }
            engine.dispose()
            engine = create_engine(f"sqlite:///{path}")
            migrated = AgentStudioService(ORMClient(BusinessDatabase(engine)))
            assert migrated.get_agent(old["id"])["agent_type"] == "dialogue"
            assert migrated.get_agent(old["id"])["scenario_active_model_id"] is None
            assert migrated.create_agent({"name":"新场景", "agent_type":"scenario"}, ALICE)["runtime_engine"] == "regression"
        finally:
            engine.dispose()
