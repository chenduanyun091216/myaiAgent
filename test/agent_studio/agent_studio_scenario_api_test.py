import json
from tempfile import TemporaryDirectory
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.pool import StaticPool

from agent.agent_studio.scenario_service import ScenarioService
from agent.agent_studio.service import AgentStudioService
from client.orm_client import ORMClient
from models.storage.database import BusinessDatabase
from test.agent_studio.agent_studio_scenario_model_test import schema_for
from test.agent_studio.agent_studio_scenario_service_test import ALICE, BOB, csv_source
from views import agent_studio_scenario_view as scenario
from views import agent_studio_view as studio


def test_scenario_manager_contract():
    app = FastAPI()
    app.include_router(studio.agent_studio_router)
    app.include_router(scenario.router)
    engine = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
    db = BusinessDatabase(engine)
    with TemporaryDirectory() as directory:
        service = ScenarioService(db, directory)
        agent_service = AgentStudioService(ORMClient(db))
        with patch.object(scenario, "ScenarioService", return_value=service), patch.object(studio, "_service", return_value=agent_service), TestClient(app) as client:
            root = "/jxai/apijson/manager/agent-studio/agents"
            with patch.object(studio, "_current_user", return_value=ALICE):
                created = client.post(root, json={"name":"预测", "agent_type":"scenario"}).json()["agent"]
            path = f"{root}/{created['id']}/scenario"
            with patch.object(studio, "_current_user", return_value=None):
                assert client.post(path + "/state/query", json={}).status_code == 401
            with patch.object(studio, "_current_user", return_value=BOB):
                assert client.post(path + "/state/query", json={}).status_code == 403
                assert client.post(path + "/models/import", files={"file":("model.json", b"{}")}).status_code == 403
            with patch.object(studio, "_current_user", return_value=ALICE):
                assert client.post(path + "/datasets", json={}).status_code == 415
                uploaded = client.post(path + "/datasets", files={"file":("demo.csv", csv_source())})
                assert uploaded.status_code == 201, uploaded.text
                dataset_id = uploaded.json()["dataset_id"]
                assert client.post(f"{path}/datasets/{dataset_id}/query", json={}).json()["row_count"] == 29
                duplicate = client.post(path + "/predict", content='{"features":{"a":1,"a":2}}',
                                        headers={"content-type":"application/json"})
                assert duplicate.status_code == 400 and "重复" in duplicate.json()["error"]
                with patch.object(studio, "_prepare_chat_agent_history", side_effect=AssertionError):
                    assert client.post(f"{root}/{created['id']}/run", json={"stream":True}).status_code == 400
    engine.dispose()


def test_scenario_full_application_encryption_and_training():
    from test.auth.api_response_integration_test import APIResponseIntegrationTest
    from config import config
    from agent.agent_studio.scenario_service import uid

    fixture = APIResponseIntegrationTest()
    try:
        fixture.setUp()
        fixture.login("contractreader")
        root = "/jxai/apijson/manager/agent-studio/agents"
        with TemporaryDirectory() as directory, patch.object(config, "FILE_STORAGE_DIR", directory):
            created = fixture.data(fixture.post_json(root, {"name":"预测", "agent_type":"scenario"}))["agent"]
            path = f"{root}/{created['id']}/scenario"
            assert fixture.client.post(path + "/state/query", json={}).status_code == 400
            assert fixture.client.post(path + "/state/query", content="{}", headers={"Content-Type":"text/plain"}).status_code == 415
            uploaded = fixture.data(fixture.client.post(path + "/datasets", files={"file":("demo.csv", csv_source())}), 201)
            job = fixture.data(fixture.post_json(path + "/models/train", {
                "request_id":uid(), "dataset_id":uploaded["dataset_id"],
                "schema":schema_for(["指标"], order_mode="target_time", time_column="日期"),
            }), 202)
            service = ScenarioService()
            claim = service.claim()
            assert service.finish(claim, service.fit(claim))
            result = fixture.data(fixture.post_json(path + "/predict", {"request_id":uid(), "features":{"指标":30}}))
            assert result["model_id"] == job["model_id"] and abs(result["value"]-130)<3
            actual = fixture.data(fixture.post_json(f"{path}/predictions/{result['prediction_id']}/actual",
                                                  {"actual":0,"expected_revision":0}))
            assert actual["actual"] == 0
    finally:
        fixture.doCleanups()


def test_external_result_import_predict_and_switch():
    import time

    from agent.agent_studio.scenario_service import uid
    from config import config
    from test.auth.api_response_integration_test import APIResponseIntegrationTest
    from test.auth.request_encryption_test import encrypt_json
    from utils.response_encryption import encrypt_response_data

    fixture = APIResponseIntegrationTest()
    try:
        fixture.setUp()
        fixture.login("contractreader")
        root = "/jxai/apijson/manager/agent-studio/agents"
        agent = fixture.data(fixture.post_json(root, {"name":"外网预测", "agent_type":"scenario"}))["agent"]
        path = f"{root}/{agent['id']}/scenario"
        publish = f"{root}/{agent['id']}/publish"
        public = f"/jxai/apijson/agents/{agent['id']}/run"
        assert fixture.post_json(publish, {}).status_code == 400
        schema = schema_for(["指标"])
        artifact = dict(format_version=1, algorithm="ridge_linear", features=["指标"], unit="kWh",
                        intercept=50, mean=[10], scale=[2], constant_indices=[], coef=[4], ranges={"指标":[0, 20]})
        result = dict(schema=schema, artifact=artifact, backtest=dict(test_rows=20, mae=1.5, rmse=2))

        def upload(payload, name="result.json"):
            data = json.dumps(payload, ensure_ascii=False).encode() if isinstance(payload, dict) else payload
            return fixture.client.post(path + "/models/import", files={"file":(name, data)})

        for bad in (
            b'{"schema":{},"schema":{},"artifact":{}}',
            dict(result, artifact=dict(artifact, algorithm="unsupported")),
            dict(result, artifact=dict(artifact, coef=[[4]])),
            dict(result, artifact=dict(artifact, intercept=float("inf"))),
            dict(result, artifact=dict(artifact, scale=[0])),
            dict(result, artifact=dict(artifact, features=["其他"])),
            dict(result, schema=dict(schema, features=[{"name":""}])),
            dict(result, backtest=dict(test_rows=20, mae=-1, rmse=2)),
        ):
            assert upload(bad).status_code == 400
        assert upload(result, "model.pkl").status_code == 400
        assert upload(b" " * (1024**2 + 1)).status_code == 413
        assert upload(b" " * (2 * 1024**2)).status_code == 413
        assert fixture.data(fixture.post_json(path + "/state/query", {}))["version_total"] == 0

        first = fixture.data(upload(result), 201)
        assert first["source"] == "external" and first["dataset_id"] is None and first["active"]
        assert first["report"]["backtest"] == result["backtest"]
        assert fixture.data(upload(result, "copy.json"), 201)["model_id"] == first["model_id"]
        state = fixture.data(fixture.post_json(path + "/state/query", {}))
        assert state["datasets"] == [] and state["version_total"] == 1
        assert state["active_model"]["model_id"] == first["model_id"]
        prediction = dict(request_id=uid(), expected_model_id=first["model_id"], features={"指标":16})
        initial = fixture.data(fixture.post_json(path + "/predict", prediction))
        assert initial["value"] == 62 and initial["model_id"] == first["model_id"]
        assert fixture.post_json(public, {"features":{"指标":16}}).status_code == 403
        assert fixture.data(fixture.post_json(publish, {}))["agent"]["api_enabled"]
        assert fixture.post_json(public, {"features":{"其他":16}}).status_code == 400
        api_first = fixture.data(fixture.post_json(public, {"features":{"指标":16}}))
        assert api_first["value"] == 62 and api_first["model_id"] == first["model_id"]

        second = fixture.data(upload(dict(schema=schema,
            artifact=dict(artifact, algorithm="ridge_quadratic", intercept=60, coef=[4, 3]))), 201)
        assert not second["active"] and second["version_no"] == 2
        fixture.data(fixture.post_json(f"{path}/models/{second['model_id']}/activate",
                                       {"expected_active_model_id":first["model_id"]}))
        fresh = fixture.data(fixture.post_json(path + "/predict",
            dict(prediction, request_id=uid(), expected_model_id=second["model_id"])))
        assert fresh["value"] == 99 and fresh["model_id"] == second["model_id"]
        assert fixture.data(fixture.post_json(path + "/predict", prediction)) == initial
        fixture.login("contractadmin")
        assert fixture.data(fixture.post_json(public, {"features":{"指标":16}}))["value"] == 99
        manager_cookies = dict(fixture.client.cookies)
        fixture.client.cookies.clear()
        body = {"request_id":uid(), "features":{"指标":16}}
        headers = {"Content-Type":"application/json", "X-Request-Encrypted":"AES"}
        content = encrypt_json(body, fixture.key)
        assert fixture.client.post(public, content=content, headers=headers).status_code == 401
        bda_key = "synthetic-bda123"
        settings = {"bda_req_spell_aes_key":bda_key, "bda_req_spell_routes":[{"method":"POST", "path":public}]}
        stamp = encrypt_response_data(str(time.time_ns() // 1_000_000).encode(), bda_key.encode()).decode()
        headers[config.BDA_REQ_SPELL_NAME] = stamp
        with patch("models.manager.async_config.get_app_config", return_value=settings):
            assert fixture.client.post(public, json=body, headers={config.BDA_REQ_SPELL_NAME:stamp}).status_code == 400
            external = fixture.data(fixture.client.post(public, content=content, headers=headers))
            assert external["value"] == 99 and external["model_id"] == second["model_id"]
            assert "actual" not in external
            assert fixture.data(fixture.client.post(public, content=content, headers=headers)) == external
            fixture.client.cookies.update(manager_cookies)
            fixture.data(fixture.client.delete(publish))
            fixture.client.cookies.clear()
            assert fixture.client.post(public, content=content, headers=headers).status_code == 403
    finally:
        fixture.doCleanups()
