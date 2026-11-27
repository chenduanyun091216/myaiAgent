import unittest
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from views import manager_view


class DataQueryEntryTest(unittest.IsolatedAsyncioTestCase):
    async def test_requires_current_account_password_and_query_permission(self):
        user = {"username": "alice", "status": "approved", "allowed_menus": ["data-distribution:query"]}
        cookies = {manager_view.config.MANAGER_COOKIE_NAME: manager_view.create_manager_session("alice", session_id="first")}
        request = SimpleNamespace(cookies=cookies, url=SimpleNamespace(scheme="http"))
        data = {"credentials": {"encrypted": True}}
        with (
            patch.object(manager_view, "_logged_in_user_async", return_value=user) as current,
            patch.object(manager_view, "decrypt_manager_credentials", return_value={"username": "bob", "password": "test-only"}) as decrypt,
            patch.object(manager_view, "_service") as service,
        ):
            verify = service.return_value.aauthenticate_login = AsyncMock()
            current.return_value = None
            self.assertEqual((await manager_view.verify_data_query_entry(request, data)).status_code, 401)
            current.return_value = {**user, "allowed_menus": []}
            self.assertEqual((await manager_view.verify_data_query_entry(request, data)).status_code, 403)
            current.return_value = user
            unverified = await manager_view.verify_data_query_entry(request, {})
            self.assertEqual(unverified.status_code, 200)
            self.assertEqual(json.loads(unverified.body), {"success": True, "verified": False})
            self.assertEqual((await manager_view.verify_data_query_entry(request, data)).status_code, 400)
            verify.assert_not_awaited()

            decrypt.return_value["username"] = "alice"
            verify.return_value = (None, "invalid", None)
            self.assertEqual((await manager_view.verify_data_query_entry(request, data)).status_code, 400)
            verify.return_value = (None, "paused", None)
            self.assertEqual((await manager_view.verify_data_query_entry(request, data)).status_code, 429)
            verify.return_value = (user, "ok", None)
            response = await manager_view.verify_data_query_entry(request, data)
            self.assertEqual(json.loads(response.body), {"success": True})
            self.assertIn("Max-Age=900", response.headers["set-cookie"])
            proof = response.headers["set-cookie"].split(";", 1)[0].split("=", 1)[1]
            cookies[manager_view._DATA_QUERY_COOKIE] = proof
            current_expiry = int(proof.split(".", 1)[0])
            with patch.object(manager_view, "time") as clock:
                clock.time.return_value = current_expiry - 1
                active = await manager_view.verify_data_query_entry(request, {})
                self.assertTrue(json.loads(active.body)["verified"])
                clock.time.return_value = current_expiry
                expired = await manager_view.verify_data_query_entry(request, {})
                self.assertFalse(json.loads(expired.body)["verified"])
            cookies[manager_view.config.MANAGER_COOKIE_NAME] = manager_view.create_manager_session("alice", session_id="second")
            replaced = await manager_view.verify_data_query_entry(request, {})
            self.assertFalse(json.loads(replaced.body)["verified"])
            verify.assert_awaited_with("alice", "test-only")
            service.return_value.aset_active_session.assert_not_called()
