import json
from test.storage.statements import record_statement
import unittest
import asyncio
import hashlib
import io
import re
import tempfile
from contextlib import nullcontext
from pathlib import Path
from unittest.mock import patch
from starlette.requests import ClientDisconnect, Request

from models.wichat.service import WiChatService
from models.files.storage import FileStorageError, FileStorageService
from models.wichat.avatar import AVATAR_PRESETS, random_avatar_preset
from views import file_view, wichat_view
from views.wichat_view import MAX_FILE_BYTES


class FakeMySQL:
    def __init__(self, member=True, file_row=None):
        self.member = member
        self.file_row = file_row
        self.updates = []
        self.messages = {}
        self.next_id = 17
        self.queries = []
        self.many = []

    def transaction(self):
        return nullcontext()

    def execute_query(self, sql, params=None):
        sql, params = record_statement(sql, params)
        self.queries.append((sql, params))
        if "FROM jxai_wichat_member WHERE conversation_id" in sql:
            return [{"1": 1}] if self.member else []
        if "FROM jxai_file WHERE file_id" in sql:
            return [self.file_row] if self.file_row else []
        if "FROM jxai_wichat_attachment" in sql:
            return []
        if "FROM jxai_wichat_message WHERE conversation_id=%s AND sender=%s AND client_id=%s" in sql:
            row = self.messages.get(tuple(params))
            return [row] if row else []
        return []

    def execute_update(self, sql, params=None):
        sql, params = record_statement(sql, params)
        self.updates.append((sql, params))
        if "INSERT IGNORE INTO jxai_wichat_message" in sql:
            cid, sender, client_id, body, attachment_id, forward_meta, reply_meta, *message_meta = params
            key = (cid, sender, client_id)
            if key not in self.messages:
                self.messages[key] = {"id": self.next_id, "body": body, "attachment_id": attachment_id, "forward_meta": forward_meta, "reply_meta": reply_meta, "kind": message_meta[0] if message_meta else "normal", "llm_answer": message_meta[1] if len(message_meta) > 1 else None}
                self.next_id += 1
        return 1

    def execute_many(self, sql, rows):
        sql, _ = record_statement(sql)
        self.many.append((sql, rows))
        return len(rows)


class WiChatServiceTest(unittest.TestCase):
    def test_conversation_list_survives_sync_cursor_failure(self):
        class Service:
            db = object()
            async def conversations(self, username):
                self.username = username
                return [{"id": "chat", "unread": 1}]
        service = Service()
        with patch.object(wichat_view, "_actor_async", return_value={"username": "alice"}), \
                patch.object(wichat_view, "_svc", return_value=service), \
                patch.object(wichat_view, "enabled", return_value=True), \
                patch.object(wichat_view, "current_cursor", side_effect=RuntimeError("sync unavailable")):
            response = asyncio.run(wichat_view.conversations(object()))
        self.assertEqual(response["conversations"], [{"id": "chat", "unread": 1}])
        self.assertEqual(response["unread"], 1)
        self.assertIsNone(response["sync_cursor"])

    def test_abao_conversation_is_sorted_ahead_of_pinned_conversations(self):
        class ConversationDB:
            def __init__(self):
                self.query_count = 0
            def execute_query(self, _sql, _params=None):
                self.query_count += 1
                if self.query_count == 1:
                    return [
                        {"id": "pinned", "kind": "direct"},
                        {"id": "abao", "kind": "direct"},
                        {"id": "recent", "kind": "group"},
                    ]
                return [
                    {"conversation_id": "pinned", "username": "alice"},
                    {"conversation_id": "pinned", "username": "bob"},
                    {"conversation_id": "abao", "username": "alice"},
                    {"conversation_id": "abao", "username": "abao"},
                ]

        conversations = WiChatService(ConversationDB()).conversations("alice")
        self.assertEqual([row["id"] for row in conversations], ["abao", "pinned", "recent"])
        self.assertTrue(conversations[0]["is_abao"])
        self.assertFalse(conversations[1]["is_abao"])

    def test_abao_conversation_cannot_be_pinned_unpinned_or_hidden(self):
        service = WiChatService(FakeMySQL())
        with patch.object(service, "is_abao_conversation", return_value=True):
            with self.assertRaisesRegex(PermissionError, "不支持置顶"):
                service.pin_conversation("abao", "alice", True)
            with self.assertRaisesRegex(PermissionError, "不支持取消置顶"):
                service.reorder_conversations("alice", ["abao"], "abao")
            with self.assertRaisesRegex(PermissionError, "不能删除"):
                service.hide_conversation("abao", "alice")
        self.assertEqual(service.db.updates, [])

    def test_order_endpoint_returns_forbidden_when_unpinning_abao(self):
        class Request:
            async def json(self): return {"ids": ["abao"], "unpin_id": "abao"}
        class Service:
            def reorder_conversations(self, *_args):
                raise PermissionError("A宝会话不支持取消置顶")

        with patch.object(wichat_view, "_actor_async", return_value={"username": "alice"}), \
                patch.object(wichat_view, "_svc", return_value=Service()):
            response = asyncio.run(wichat_view.order_conversations(Request()))
        self.assertEqual(response.status_code, 403)

    def test_interrupted_upload_request_stops_before_file_persistence(self):
        body = (
            b'--qa-boundary\r\nContent-Disposition: form-data; name="conversation_id"\r\n\r\nqa\r\n'
            b'--qa-boundary\r\nContent-Disposition: form-data; name="file"; filename="partial.txt"\r\n'
            b'Content-Type: text/plain\r\n\r\npartial bytes'
        )
        messages = iter([
            {"type": "http.request", "body": body, "more_body": True},
            {"type": "http.disconnect"},
        ])

        async def receive():
            return next(messages)

        request = Request({
            "type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1",
            "method": "POST", "scheme": "http", "path": "/jxai/apijson/manager/wichat/upload",
            "raw_path": b"/jxai/apijson/manager/wichat/upload", "query_string": b"",
            "headers": [(b"content-type", b"multipart/form-data; boundary=qa-boundary")],
            "client": ("127.0.0.1", 1), "server": ("127.0.0.1", 2),
        }, receive)

        class ChatService:
            def ensure_sendable(self, *_args):
                return None

        async def run():
            with patch.object(wichat_view, "_actor_async", return_value={"username": "qa_alice"}), \
                    patch.object(wichat_view, "_svc", return_value=ChatService()), \
                    patch.object(FileStorageService, "save_stream") as persist:
                with self.assertRaises(ClientDisconnect):
                    await wichat_view.upload(request)
                persist.assert_not_called()

        asyncio.run(run())

    def test_group_details_reads_member_details_once_and_uses_personal_remark(self):
        class GroupDB:
            def __init__(self): self.queries = []
            def execute_query(self, sql, params=None):
                sql, params = record_statement(sql, params)
                self.queries.append((sql, params))
                if "FROM jxai_wichat_conversation WHERE id=%s" in sql:
                    return [{"id": "group-1", "kind": "group", "title": "项目群", "created_by": "alice"}]
                return [
                    {"username": "alice", "conversation_remark": "我这边的备注"},
                    {"username": "bob", "conversation_remark": ""},
                ]

        db = GroupDB()
        details = WiChatService(db).group_details("group-1", "alice")
        self.assertEqual(details["remark"], "我这边的备注")
        self.assertEqual(details["title"], "项目群")
        self.assertFalse(details["is_dissolved"])
        self.assertEqual(len(db.queries), 2)
        self.assertTrue(any("m.conversation_remark" in sql for sql, _ in db.queries))
        self.assertIn("ORDER BY CASE WHEN m.username=%s THEN 0 ELSE 1 END", db.queries[1][0])

        with self.assertRaises(PermissionError):
            WiChatService(GroupDB()).group_details("group-1", "outsider")

    def test_group_member_add_is_available_to_members(self):
        class Request:
            async def json(self): return {"usernames": ["carol", "dave"]}

        class Service:
            db = FakeMySQL()
            def conversation(self, _conversation_id): return {"kind": "group", "created_by": "owner"}
            def is_member(self, _conversation_id, username): return username in {"member", "owner"}
            def add_group_members(self, conversation_id, usernames, actor):
                return WiChatService(self.db).add_group_members(conversation_id,usernames,actor)

        service=Service()
        def group_queries(sql,params=None):
            sql,params=record_statement(sql,params)
            if "jxai_wichat_conversation WHERE id=%s" in sql:
                return [{"kind":"group","created_by":"owner","dissolved_at":None}]
            if "FROM jxai_user WHERE status='approved'" in sql:
                return [{"username":name} for name in ("carol", "dave")]
            return [{"1":1}]
        service.db.execute_query=group_queries
        with patch.object(wichat_view,"_actor",return_value={"username":"member"}),patch.object(wichat_view,"_svc",return_value=service):
            result=asyncio.run(wichat_view.group_member_add(Request(),"group-1"))
        self.assertTrue(result["success"])
        self.assertIn("INSERT IGNORE INTO jxai_wichat_member",service.db.many[-1][0])
        self.assertEqual([row[1] for row in service.db.many[-1][1]], ["carol", "dave"])

    def test_group_member_add_rejects_nonmembers(self):
        class Request:
            async def json(self): return {"username": "carol"}

        class Service:
            db = FakeMySQL()
            def conversation(self, _conversation_id): return {"kind": "group", "created_by": "owner"}
            def is_member(self, _conversation_id, _username): return False

        with patch.object(wichat_view,"_actor",return_value={"username":"outsider"}),patch.object(wichat_view,"_svc",return_value=Service()):
            result=asyncio.run(wichat_view.group_member_add(Request(),"group-1"))
        self.assertEqual(result.status_code,403)

    def test_creator_exit_disbands_group_instead_of_removing_creator(self):
        class Service:
            def conversation(self, _conversation_id): return {"kind":"group","created_by":"creator","dissolved_at":None}
            def is_member(self, _conversation_id, _username): return True
            def disband_group(self, conversation_id, username): self.disbanded=(conversation_id,username);return True
            def remove_group_member(self, *_args): raise AssertionError("creator stays in the group history")

        service=Service()
        with patch.object(wichat_view,"_actor",return_value={"username":"creator"}),patch.object(wichat_view,"_svc",return_value=service):
            result=asyncio.run(wichat_view.group_member_remove(None,"group-1","creator"))
        self.assertEqual(result,{"success":True,"disbanded":True})
        self.assertEqual(service.disbanded,("group-1","creator"))

    def test_send_endpoint_rejects_dissolved_group_before_quote_lookup(self):
        class Request:
            async def json(self): return {"body":"message","client_id":"client-1"}

        class Service:
            def ensure_sendable(self,*_args): raise PermissionError("讨论组已解散，仅可查看历史聊天记录")
            def send(self,*_args,**_kwargs): raise AssertionError("dissolved group cannot accept messages")

        with patch.object(wichat_view,"_actor",return_value={"username":"alice"}),patch.object(wichat_view,"_svc",return_value=Service()):
            response=asyncio.run(wichat_view.send(Request(),"group-1"))
        self.assertEqual(response.status_code,403)

    def test_group_remark_is_saved_to_the_current_membership(self):
        class Request:
            async def json(self): return {"remark": "  项目群  "}

        class Service:
            db = FakeMySQL()
            def conversation(self, _conversation_id): return {"kind": "group", "created_by": "owner"}
            def is_member(self, _conversation_id, _username): return True
            def update_group_remark(self, conversation_id, username, remark):
                return WiChatService(self.db).update_group_remark(conversation_id,username,remark)

        service=Service()
        with patch.object(wichat_view,"_actor",return_value={"username":"member"}),patch.object(wichat_view,"_svc",return_value=service):
            result=asyncio.run(wichat_view.update_group_remark(Request(),"group-1"))
        self.assertEqual(result["remark"],"项目群")
        self.assertEqual(service.db.updates[-1][1],("项目群","group-1","member"))

    def test_current_conversation_search_requires_membership_and_passes_scope(self):
        class Request:
            pass

        class Service:
            def __init__(self, member): self.member=member;self.args=None
            def is_member(self, _conversation_id, _username): return self.member
            def search(self, *args): self.args=args;return {"users":[],"messages":[]}

        service=Service(True)
        with patch.object(wichat_view,"_actor",return_value={"username":"alice"}),patch.object(wichat_view,"_svc",return_value=service):
            result=asyncio.run(wichat_view.search(Request(),{"q":"needle","conversation_id":"group-1"}))
        self.assertEqual(service.args,("alice","needle",30,"group-1"))
        self.assertEqual(result["messages"],[])

        denied=Service(False)
        with patch.object(wichat_view,"_actor",return_value={"username":"alice"}),patch.object(wichat_view,"_svc",return_value=denied):
            response=asyncio.run(wichat_view.search(Request(),{"q":"needle","conversation_id":"group-1"}))
        self.assertEqual(response.status_code,403)

    def test_user_profile_selects_only_displayable_profile_fields(self):
        class ProfileDB:
            def execute_query(self, sql, params=None):
                sql, params = record_statement(sql, params)
                self.sql, self.params = sql, params
                return [{"username": "bob", "full_name": "Bob", "organization": "JXAI", "application_reason": "team", "status": "approved", "is_admin": 0}]

        db = ProfileDB()
        profile = WiChatService(db).user_profile("bob")
        self.assertEqual(profile["username"], "bob")
        self.assertEqual(db.params, ("bob",))
        self.assertNotIn("password_hash", db.sql)

    def test_user_profile_route_requires_both_users_in_the_same_conversation(self):
        class Request:
            pass

        class Service:
            def is_member(self, conversation_id, username):
                return conversation_id == "group-1" and username in {"alice", "bob"}

            def user_profile(self, username):
                return {"username": username, "full_name": "Bob", "organization": "JXAI", "application_reason": "team", "status": "approved", "is_admin": False}

        with patch.object(wichat_view, "_actor", return_value={"username": "alice"}), patch.object(wichat_view, "_svc", return_value=Service()):
            result = asyncio.run(wichat_view.user_profile(Request(), "bob", {"conversation_id": "group-1"}))
            denied = asyncio.run(wichat_view.user_profile(Request(), "carol", {"conversation_id": "group-1"}))
        self.assertEqual(result["user"]["username"], "bob")
        self.assertEqual(denied.status_code, 403)

    def test_opening_existing_direct_chat_unhides_only_the_requesting_member(self):
        class DirectChatDB:
            def __init__(self):
                self.updates = []

            def execute_query(self, sql, params=None):
                sql, params = record_statement(sql, params)
                if "FROM jxai_user WHERE username=%s" in sql:
                    return [{"1": 1}]
                if "FROM jxai_wichat_conversation WHERE direct_key=%s" in sql:
                    return [{"id": "direct-1"}]
                return []

            def execute_update(self, sql, params=None):
                sql, params = record_statement(sql, params)
                self.updates.append((sql, params))
                return 1

        db = DirectChatDB()
        self.assertEqual(WiChatService(db).direct("alice", "bob"), "direct-1")
        self.assertIn(
            ("UPDATE jxai_wichat_member SET is_hidden=0 WHERE conversation_id=%s AND username=%s", ("direct-1", "alice")),
            db.updates,
        )

    def test_conversations_include_member_avatar_profiles(self):
        class ConversationDB:
            def execute_query(self, sql, params=None):
                sql, params = record_statement(sql, params)
                if "SELECT c.id,c.kind" in sql:
                    return [{"id": "group-1", "kind": "group", "title": "项目协作"}]
                if "SELECT m.conversation_id,u.username,u.full_name" in sql:
                    return [{"conversation_id": "group-1", "username": "alice", "full_name": "Alice", "avatar_mode": "preset", "avatar_preset": "portrait_01", "avatar_file_id": None}]
                return []

        conversations = WiChatService(ConversationDB()).conversations("alice")
        self.assertEqual(conversations[0]["avatar_users"][0]["username"], "alice")

    def test_non_member_cannot_send(self):
        with self.assertRaises(PermissionError):
            WiChatService(FakeMySQL(member=False)).send("c1", "alice", "hello", "client-1")

    def test_member_message_uses_client_id_and_advances_conversation(self):
        db = FakeMySQL()
        message_id = WiChatService(db).send("c1", "alice", "hello", "client-1")
        self.assertEqual(message_id, 17)
        self.assertTrue(any("INSERT IGNORE INTO jxai_wichat_message" in sql for sql, _ in db.updates))
        self.assertTrue(any("last_message_at=CURRENT_TIMESTAMP" in sql for sql, _ in db.updates))

    def test_member_attachment_metadata_is_snapshotted_with_message(self):
        db = FakeMySQL(file_row={
            "source": "microchat", "created_by": "alice", "original_name": "proof.pdf",
            "media_type": "application/pdf", "size_bytes": 123, "within_retention": 1,
        })
        WiChatService(db).send("c1", "alice", "", "client-file", "f" * 32)
        attachment = next((params for sql, params in db.updates if "INSERT IGNORE INTO jxai_wichat_attachment" in sql), None)
        self.assertEqual(attachment, ("c1", 17, "f" * 32, "proof.pdf", "application/pdf", 123))

    def test_expired_server_attachment_cannot_be_attached_to_a_new_message(self):
        db = FakeMySQL(file_row={
            "source": "microchat", "created_by": "alice", "original_name": "old.pdf",
            "media_type": "application/pdf", "size_bytes": 123, "within_retention": 0,
        })
        with self.assertRaisesRegex(PermissionError, "文件已过期"):
            WiChatService(db).send("c1", "alice", "", "client-expired", "f" * 32)
        self.assertFalse(any("INSERT IGNORE INTO jxai_wichat_message" in sql for sql, _ in db.updates))

    def test_file_manager_cannot_delete_a_shared_unexpired_attachment(self):
        from datetime import datetime, timedelta, timezone
        from sqlalchemy import update
        from models.files.entities import StoredFile
        from models.manager.users import ManagerUserService
        from test.storage.support import isolated_storage

        with isolated_storage(), tempfile.TemporaryDirectory() as directory, patch("models.wichat.sync.notify"):
            users = ManagerUserService()
            for name in ("alice", "bob"):
                users.create_user(name, "test-only-password")
            chat = WiChatService()
            cid = chat.direct("alice", "bob")
            files = FileStorageService(root_dir=directory)
            file_id = files.save_bytes(b"attachment", "audit.txt", created_by="alice", source="microchat")["file_id"]
            mid = chat.send(cid, "alice", "", "shared", file_id)
            with self.assertRaisesRegex(PermissionError, "保留期"):
                files.delete_file(file_id, is_admin=True)
            self.assertEqual(chat.messages(cid, "bob")[0]["id"], mid)
            expired_at = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(days=91)
            chat.db.execute_update(update(StoredFile).values(created_at=expired_at).where(StoredFile.file_id == file_id))
            self.assertEqual(chat.cleanup_expired_attachments(files), 1)
            self.assertTrue(chat.messages(cid, "bob")[0]["attachment_expired"])

    def test_forward_rejects_expired_attachments_before_writing_any_copy(self):
        class ForwardDB(FakeMySQL):
            def execute_query(self, sql, params=None):
                sql, params = record_statement(sql, params)
                self.queries.append((sql, params))
                if "SELECT * FROM jxai_wichat_message" in sql:
                    return [{"id": 5, "sender": "alice", "body": "old file", "attachment_id": "f" * 32}]
                if "FROM jxai_file WHERE file_id=%s AND source='microchat'" in sql:
                    self.file_query = sql
                    return []
                if "FROM jxai_wichat_member WHERE conversation_id" in sql:
                    return [{"1": 1}]
                return []

        db = ForwardDB()
        with self.assertRaisesRegex(PermissionError, "文件已过期"):
            WiChatService(db).forward_messages("alice", ["target"], [5])
        self.assertIn("coalesce(expires_at, TIMESTAMPADD(DAY, 90, created_at)) > CURRENT_TIMESTAMP", db.file_query)
        self.assertFalse(any("INSERT IGNORE INTO jxai_wichat_message" in sql for sql, _ in db.updates))

    def test_quote_metadata_is_saved_and_replay_is_idempotent(self):
        class QuoteDB(FakeMySQL):
            def execute_query(self, statement, params=None):
                sql, _ = record_statement(statement, params)
                if "FROM jxai_wichat_message WHERE id=" in sql and "recalled_at IS NULL" in sql:
                    return [{"id": 9}]
                return super().execute_query(statement, params)

        db = QuoteDB()
        service = WiChatService(db)
        quote = {"message_id": 9, "sender": "bob", "sender_name": "Bob", "body": "quoted"}
        first = service.send("c1", "alice", "reply", "client-quote", reply_meta=quote)
        second = service.send("c1", "alice", "reply", "client-quote", reply_meta=quote)
        self.assertEqual(first, second)
        self.assertEqual(db.messages[("c1", "alice", "client-quote")]["reply_meta"], '{"message_id": 9, "sender": "bob", "sender_name": "Bob", "body": "quoted"}')

    def test_idempotency_key_is_scoped_to_conversation(self):
        db = FakeMySQL()
        service = WiChatService(db)
        first = service.send("c1", "alice", "one", "same-key")
        second = service.send("c2", "alice", "two", "same-key")
        self.assertNotEqual(first, second)
        select = next(params for sql, params in db.updates if "INSERT IGNORE INTO jxai_wichat_message" in sql)
        self.assertEqual(select[0], "c1")

    def test_reused_idempotency_key_with_different_payload_is_rejected(self):
        db = FakeMySQL()
        service = WiChatService(db)
        service.send("c1", "alice", "original", "same-key")
        with self.assertRaisesRegex(ValueError, "已用于其他内容"):
            service.send("c1", "alice", "changed", "same-key")
        self.assertFalse(any("jxai_wichat_attachment" in sql for sql, _ in db.updates))

    def test_non_microchat_file_cannot_be_attached(self):
        db = FakeMySQL(file_row={"source": "upload", "created_by": "alice"})
        with self.assertRaises(PermissionError):
            WiChatService(db).send("c1", "alice", "", "client-1", "f" * 32)

    def test_message_history_query_excludes_prejoin_and_hidden_messages(self):
        db = FakeMySQL()
        WiChatService(db).messages("c1", "alice")
        sql = db.queries[-1][0]
        self.assertIn("x.id>m.joined_after", sql)
        self.assertIn("NOT EXISTS(SELECT 1 FROM jxai_wichat_hidden", sql)
        self.assertIn("coalesce(f.expires_at, TIMESTAMPADD(DAY, 90, f.created_at)) <= CURRENT_TIMESTAMP", sql)

    def test_history_search_is_scoped_to_membership_and_hidden_filter(self):
        db = FakeMySQL()
        result = WiChatService(db).search("alice", "needle", 200)
        self.assertEqual(result, {"users": [], "messages": []})
        user_sql, user_params = db.queries[-2]
        message_sql, message_params = db.queries[-1]
        self.assertIn("status='approved'", user_sql)
        self.assertIn("instr(username,%s)>0", user_sql)
        self.assertEqual(user_params, ("alice", "needle", "needle", 50))
        self.assertIn("m.username=%s", message_sql)
        self.assertIn("x.id>m.joined_after", message_sql)
        self.assertIn("NOT EXISTS(SELECT 1 FROM jxai_wichat_hidden", message_sql)
        self.assertIn("instr(x.body,%s)>0", message_sql)
        self.assertEqual(message_params, ("alice", "alice", "alice", "needle", "needle", 50))

    def test_history_search_can_be_limited_to_one_conversation(self):
        db = FakeMySQL()
        result = WiChatService(db).search("alice", "needle", 30, "group-1")
        self.assertEqual(result, {"users": [], "messages": []})
        self.assertEqual(len(db.queries), 1)
        message_sql, message_params = db.queries[0]
        self.assertIn("x.conversation_id='group-1'", message_sql)
        self.assertIn("m.username=%s", message_sql)
        self.assertEqual(message_params, ("alice", "alice", "alice", "needle", "needle", 30))

    def test_quote_lookup_requires_same_conversation_membership_and_visibility(self):
        db = FakeMySQL()
        self.assertIsNone(WiChatService(db).quoted_message("c1", "alice", 9))
        sql, params = db.queries[-1]
        self.assertIn("m.username=%s", sql)
        self.assertIn("x.id=%s AND x.conversation_id=%s", sql)
        self.assertIn("x.id>m.joined_after", sql)
        self.assertIn("NOT EXISTS(SELECT 1 FROM jxai_wichat_hidden", sql)
        self.assertEqual(params, ("alice", 9, "c1", "alice"))

    def test_send_endpoint_rejects_quote_target_outside_visible_history(self):
        class Request:
            async def json(self): return {"body": "reply", "client_id": "quote-client", "reply_to_id": 9}

        class Service:
            def quoted_message(self, *_args): return None
            def ensure_sendable(self, *_args): return None
            def send(self, *_args, **_kwargs): raise AssertionError("must not send without a visible quote target")

        with patch.object(wichat_view, "_actor", return_value={"username": "alice"}), patch.object(wichat_view, "_svc", return_value=Service()):
            response = asyncio.run(wichat_view.send(Request(), "c1"))
        self.assertEqual(response.status_code, 404)

    def test_init_tables_creates_complete_fresh_schema(self):
        from sqlalchemy import inspect
        from test.storage.orm_support import MemoryDatabase
        database = MemoryDatabase()
        self.addCleanup(database.storage.engine.dispose)
        WiChatService(database).init_tables()
        schema = inspect(database.storage.engine)
        columns = {row['name'] for row in schema.get_columns('jxai_wichat_message')}
        self.assertTrue({'reply_meta', 'kind', 'llm_answer'}.issubset(columns))
        constraints = schema.get_unique_constraints('jxai_wichat_message')
        self.assertIn(['sender', 'conversation_id', 'client_id'], [row['column_names'] for row in constraints])
        attachment_columns = {row['name'] for row in schema.get_columns('jxai_wichat_attachment')}
        self.assertTrue({'original_name', 'expired_at'}.issubset(attachment_columns))

    def test_attachment_retention_snapshots_metadata_before_deleting_server_blob(self):
        class RetentionDB:
            def __init__(self):
                self.updates = []
                self.select_count = 0
                self.queries = []

            def execute_query(self, sql, params=None):
                sql, params = record_statement(sql, params)
                self.queries.append((sql, params))
                if "FROM jxai_file WHERE source='microchat'" in sql:
                    self.select_count += 1
                    return [{"file_id": "f" * 32, "original_name": "old.pdf", "media_type": "application/pdf", "size_bytes": 50}] if self.select_count == 1 else []
                return []

            def execute_update(self, sql, params=None):
                sql, params = record_statement(sql, params)
                self.updates.append((sql, params))
                return 1

        class Storage:
            def __init__(self): self.deleted = []
            def delete_file(self, file_id, is_admin=False):
                self.deleted.append((file_id, is_admin))
                return True

        db, storage = RetentionDB(), Storage()
        removed = WiChatService(db).cleanup_expired_attachments(storage)
        self.assertEqual(removed, 1)
        self.assertEqual(storage.deleted, [("f" * 32, True)])
        self.assertIn("coalesce(expires_at, TIMESTAMPADD(DAY, 90, created_at)) <= CURRENT_TIMESTAMP", db.queries[0][0])
        self.assertTrue(any("original_name=CASE WHEN" in sql for sql, _ in db.updates))
        self.assertTrue(any("expired_at=COALESCE(expired_at,CURRENT_TIMESTAMP)" in sql for sql, _ in db.updates))

    def test_attachment_retention_keeps_blob_when_metadata_snapshot_fails(self):
        class RetentionDB:
            last_error = None
            def execute_query(self, sql, params=None):
                sql, params = record_statement(sql, params)
                if "FROM jxai_file WHERE source='microchat'" in sql:
                    return [{"file_id": "f" * 32, "original_name": "old.pdf", "media_type": "application/pdf", "size_bytes": 50}]
                return []
            def execute_update(self, _sql, _params=None):
                _sql, _params = record_statement(_sql, _params)
                self.last_error = RuntimeError("database unavailable")
                return 0

        class Storage:
            def delete_file(self, *_args, **_kwargs):
                raise AssertionError("delete must wait until history metadata is safe")

        with self.assertLogs("models.wichat.service", level="ERROR"):
            removed = WiChatService(RetentionDB()).cleanup_expired_attachments(Storage())
        self.assertEqual(removed, 0)

    def test_expired_download_returns_410_only_to_a_visible_conversation_member(self):
        class ExpiredDB:
            def __init__(self): self.sql = ""
            def execute_query(self, sql, params=None):
                sql, params = record_statement(sql, params)
                self.sql = sql
                return [{"1": 1}] if params[1] == "alice" else []

        class Storage:
            mysql_client = ExpiredDB()
            def get_file(self, _file_id): return None

        class Request:
            cookies = {}
            headers = {}

        storage = Storage()
        with (
            patch.object(file_view, "approved_manager_user", return_value={"username": "alice"}),
            patch.object(file_view, "_current_user", return_value={"username": "alice"}),
            patch.object(file_view, "_service", return_value=storage),
        ):
            expired = asyncio.run(file_view.download_file(Request(), "f" * 32))
        self.assertEqual(expired.status_code, 410)
        self.assertIn("coalesce(expires_at, TIMESTAMPADD(DAY, 90, created_at)) <= CURRENT_TIMESTAMP", storage.mysql_client.sql)

        class ExistingFileStorage(Storage):
            def get_file(self, _file_id):
                return {"file_id": "f" * 32, "source": "microchat", "media_type": "application/pdf"}

            def read_bytes(self, _file_id):
                raise AssertionError("a file past its retention deadline must not be read")

        with (
            patch.object(file_view, "approved_manager_user", return_value={"username": "alice"}),
            patch.object(file_view, "_current_user", return_value={"username": "alice"}),
            patch.object(file_view, "_service", return_value=ExistingFileStorage()),
        ):
            still_on_disk = asyncio.run(file_view.download_file(Request(), "f" * 32))
        self.assertEqual(still_on_disk.status_code, 410)

        with (
            patch.object(file_view, "approved_manager_user", return_value={"username": "outsider"}),
            patch.object(file_view, "_current_user", return_value={"username": "outsider"}),
            patch.object(file_view, "_service", return_value=storage),
        ):
            hidden = asyncio.run(file_view.download_file(Request(), "f" * 32))
        self.assertEqual(hidden.status_code, 404)

    def test_favorite_toggle_persists_with_real_isolated_database(self):
        from test.storage.support import isolated_storage
        from models.manager.users import ManagerUserService
        with isolated_storage():
            users = ManagerUserService()
            for username in ("alice", "bob"):
                self.assertIsNone(users.create_user(username, "test-only-password")[1])
            chat = WiChatService()
            cid = chat.create_group("alice", "test", ["bob"])
            mid = chat.send(cid, "alice", "test message", "favorite-test")
            self.assertFalse(chat.messages(cid, "alice")[0]["is_favorite"])
            chat.add_favorites("alice", [mid])
            chat.add_favorites("bob", [mid])
            self.assertTrue(chat.messages(cid, "alice")[0]["is_favorite"])
            chat.remove_favorites("alice", [mid])
            chat.remove_favorites("alice", [mid])
            self.assertFalse(chat.messages(cid, "alice")[0]["is_favorite"])
            self.assertTrue(chat.messages(cid, "bob")[0]["is_favorite"])
            self.assertEqual(chat.favorites("alice"), [])
            self.assertEqual(len(chat.favorites("bob")), 1)

    def test_forward_targets_include_all_contacts_and_member_groups(self):
        from test.storage.support import isolated_storage
        from models.manager.users import ManagerUserService
        with isolated_storage():
            users = ManagerUserService()
            for username in ("alice", "bob", "carol"):
                self.assertIsNone(users.create_user(username, "test-only-password")[1])
            chat = WiChatService()
            hidden_group = chat.create_group("alice", "Hidden team", ["bob"])
            chat.hide_conversation(hidden_group, "alice")
            dissolved_group = chat.create_group("alice", "Old team", ["bob"])
            chat.disband_group(dissolved_group, "alice")
            self.assertCountEqual([item["username"] for item in chat.contacts("alice")], ["bob", "carol", "abao"])
            targets = chat.forward_groups("alice")
            self.assertEqual([item["id"] for item in targets], [hidden_group])

    def test_forward_can_create_new_direct_and_target_existing_group(self):
        from test.storage.support import isolated_storage
        from models.manager.users import ManagerUserService
        with isolated_storage():
            users = ManagerUserService()
            for username in ("alice", "bob", "carol"):
                self.assertIsNone(users.create_user(username, "test-only-password")[1])
            chat = WiChatService()
            source = chat.create_group("alice", "Source", ["bob"])
            message_id = chat.send(source, "alice", "forward test", "forward-test")
            group = chat.create_group("alice", "Destination", ["bob"])
            direct = chat.direct("alice", "carol")
            self.assertEqual(chat.forward_messages("alice", [direct, group], [message_id]), 2)
            self.assertEqual(chat.messages(direct, "carol")[0]["body"], "forward test")
            self.assertEqual(chat.messages(group, "bob")[0]["body"], "forward test")

    def test_cancel_favorite_is_scoped_to_actor_and_message_ids(self):
        db = FakeMySQL()
        WiChatService(db).remove_favorites("alice", [7, 8])
        sql, params = db.updates[0]
        self.assertIn("DELETE FROM jxai_wichat_favorite", sql)
        self.assertIn("username=%s", sql)
        self.assertIn("message_id IN", sql)
        self.assertEqual(params, ("alice",))
        self.assertIn("IN 7, 8", sql)

    def test_cancel_favorite_route_validates_ids_and_auth(self):
        class Request:
            async def json(self):
                return {"message_ids": [7]}
        service = type("Service", (), {"db": FakeMySQL()})()
        service.remove_favorites = lambda username, ids: WiChatService(service.db).remove_favorites(username, ids)
        with patch.object(wichat_view, "_actor", return_value={"username": "alice"}), patch.object(wichat_view, "_svc", return_value=service):
            self.assertEqual(asyncio.run(wichat_view.remove_favorites(Request())), {"success": True})
        with patch.object(wichat_view, "_actor", return_value=None):
            self.assertEqual(asyncio.run(wichat_view.remove_favorites(Request())).status_code, 401)
        class InvalidRequest:
            async def json(self):
                return {"message_ids": [True]}
        service.db.updates.clear()
        with patch.object(wichat_view, "_actor", return_value={"username": "alice"}), patch.object(wichat_view, "_svc", return_value=service):
            self.assertEqual(asyncio.run(wichat_view.remove_favorites(InvalidRequest())).status_code, 400)
        self.assertEqual(service.db.updates, [])

    def test_cancel_favorite_write_failure_is_reported(self):
        class FailedDB:
            last_error = "write failed"
            def execute_update(self, *_args): return 0
        with self.assertRaisesRegex(ValueError, "取消收藏失败"):
            WiChatService(FailedDB()).remove_favorites("alice", [7])

    def test_messages_include_current_user_favorite_state(self):
        db = FakeMySQL()
        WiChatService(db).messages("conversation", "alice")
        sql, params = db.queries[0]
        self.assertIn("AS is_favorite", sql)
        self.assertIn("fav.username=%s", sql)
        self.assertIn("fav.message_id=x.id", sql)
        self.assertEqual(params[:2], ("alice", "conversation"))

    def test_favorites_require_post_join_visible_message(self):
        class Request:
            async def json(self):
                return {"message_ids": [7]}

        class Service:
            def __init__(self):
                self.db = FakeMySQL()
            def is_member(self, *_args):
                return True
            def add_favorites(self, username, ids):
                WiChatService(self.db).add_favorites(username,ids)

        service = Service()
        with patch.object(wichat_view, "_actor", return_value={"username": "alice"}), patch.object(wichat_view, "_svc", return_value=service):
            asyncio.run(wichat_view.favorites(Request()))
        sql = service.db.queries[0][0]
        self.assertIn("x.id>m.joined_after", sql)
        self.assertIn("NOT EXISTS(SELECT 1 FROM jxai_wichat_hidden", sql)
        self.assertFalse(any("INSERT IGNORE INTO jxai_wichat_favorite" in sql for sql, _ in service.db.updates))

    def test_favorite_listing_excludes_prejoin_and_hidden_messages(self):
        service = type("Service", (), {"db": FakeMySQL()})()
        service.favorites = lambda username: WiChatService(service.db).favorites(username)
        with patch.object(wichat_view, "_actor", return_value={"username": "alice"}), patch.object(wichat_view, "_svc", return_value=service):
            asyncio.run(wichat_view.list_favorites(None))
        sql = service.db.queries[0][0]
        self.assertIn("x.id>m.joined_after", sql)
        self.assertIn("NOT EXISTS(SELECT 1 FROM jxai_wichat_hidden", sql)

    def test_stream_upload_hashes_and_allows_exact_limit(self):
        payload = b"12345"
        with tempfile.TemporaryDirectory() as directory:
            service = FileStorageService(mysql_client=FakeMySQL(), root_dir=directory)
            result = service.save_stream(io.BytesIO(payload), "proof.txt", "text/plain", "alice", "microchat", max_bytes=len(payload))
            self.assertEqual(result["size_bytes"], len(payload))
            self.assertEqual(result["sha256"], hashlib.sha256(payload).hexdigest())
            blob = service._blob_path(result["sha256"])
            self.assertEqual(blob.read_bytes(), payload)

    def test_stream_upload_rejects_limit_plus_one_and_cleans_temp_file(self):
        with tempfile.TemporaryDirectory() as directory:
            service = FileStorageService(mysql_client=FakeMySQL(), root_dir=directory)
            with self.assertRaisesRegex(FileStorageError, "文件超过大小限制"):
                service.save_stream(io.BytesIO(b"123456"), "proof.txt", "text/plain", "alice", "microchat", max_bytes=5)
            self.assertEqual(list(Path(directory).iterdir()), [])

    def test_microchat_explicit_limit_is_not_reduced_by_generic_file_limit(self):
        with tempfile.TemporaryDirectory() as directory, patch("models.files.storage.config.FILE_STORAGE_MAX_BYTES", 5):
            service = FileStorageService(mysql_client=FakeMySQL(), root_dir=directory)
            result = service.save_stream(
                io.BytesIO(b"123456"), "proof.txt", "text/plain", "alice", "microchat",
                max_bytes=MAX_FILE_BYTES,
            )
            self.assertEqual(result["size_bytes"], 6)

    def test_upload_limit_is_exactly_256_mib(self):
        self.assertEqual(MAX_FILE_BYTES, 256 * 1024 * 1024)

    def test_new_attachment_expiry_is_persisted_by_actual_size(self):
        from datetime import datetime, timedelta
        from test.storage.support import isolated_storage

        threshold = 128 * 1024 * 1024
        with isolated_storage(), tempfile.TemporaryDirectory() as directory:
            files = FileStorageService(root_dir=directory)
            for size, days in ((threshold - 1, 180), (threshold, 30),
                               (threshold + 1, 30), (MAX_FILE_BYTES, 30)):
                with self.subTest(size=size), patch.object(
                    files, "_persist_stream", return_value=("a" * 64, size)
                ):
                    uploaded = files.save_stream(io.BytesIO(), "test.bin", source="microchat", max_bytes=MAX_FILE_BYTES)
                    saved = files.get_file(uploaded["file_id"], allow_missing=True)
                    self.assertEqual(uploaded["expires_at"], saved["expires_at"])
                    self.assertEqual(
                        datetime.fromisoformat(saved["expires_at"]) - datetime.fromisoformat(saved["created_at"]),
                        timedelta(days=days),
                    )

    def test_short_retention_blocks_chat_access_and_cleanup_at_deadline(self):
        from sqlalchemy import func, update
        from models.files.entities import StoredFile
        from models.manager.users import ManagerUserService
        from models.storage.expressions import date_offset
        from test.storage.support import isolated_storage

        with isolated_storage(), tempfile.TemporaryDirectory() as directory, patch("models.wichat.sync.notify"):
            users = ManagerUserService()
            for username in ("alice", "bob"):
                users.create_user(username, "test-only-password")
            chat = WiChatService()
            conversation = chat.direct("alice", "bob")
            files = FileStorageService(root_dir=directory)
            payload = b"shared blob"
            old_file = files.save_bytes(payload, "legacy.txt", created_by="alice", source="microchat")
            persist = files._persist_stream

            def short_file(stream, limit):
                key, _ = persist(stream, limit)
                return key, 128 * 1024 * 1024

            with patch.object(files, "_persist_stream", side_effect=short_file):
                short = files.save_stream(io.BytesIO(payload), "short.txt", created_by="alice", source="microchat")
            long = files.save_stream(io.BytesIO(payload), "long.txt", created_by="alice", source="microchat")
            with self.assertRaisesRegex(PermissionError, "不能设为常用下载"):
                files.update_common_download(short["file_id"], True, "alice")
            message = chat.send(conversation, "alice", "", "short", short["file_id"])
            self.assertFalse(chat.quoted_message(conversation, "bob", message)["attachment_expired"])
            chat.db.execute_update(update(StoredFile).where(StoredFile.file_id == short["file_id"]).values(
                created_at=date_offset(func.current_timestamp(), -30), expires_at=func.current_timestamp()))
            chat.db.execute_update(update(StoredFile).where(StoredFile.file_id == long["file_id"]).values(
                created_at=date_offset(func.current_timestamp(), -100), expires_at=date_offset(func.current_timestamp(), 80)))
            self.assertTrue(chat.quoted_message(conversation, "bob", message)["attachment_expired"])
            self.assertTrue(files.get_file(short["file_id"])["wichat_expired"])
            self.assertFalse(files.get_file(long["file_id"])["wichat_expired"])
            with self.assertRaisesRegex(PermissionError, "文件已过期"):
                chat.send(conversation, "alice", "", "expired", short["file_id"])
            self.assertEqual(chat.cleanup_expired_attachments(files), 1)
            self.assertIsNone(files.get_file(short["file_id"]))
            self.assertEqual(files.read_bytes(old_file["file_id"]), payload)
            self.assertEqual(files.read_bytes(long["file_id"]), payload)

    def test_oversize_upload_returns_413_with_size_limit(self):
        from contextlib import asynccontextmanager
        from starlette.datastructures import FormData, UploadFile

        class ParsedRequest:
            @asynccontextmanager
            async def form(self):
                with io.BytesIO() as file:
                    yield FormData({"conversation_id": "c1", "file": UploadFile(
                        file, size=MAX_FILE_BYTES + 1, filename="large.bin")})

        with patch.object(wichat_view, "_actor_async", return_value={"username": "alice"}), \
                patch.object(wichat_view, "_svc", return_value=WiChatService(FakeMySQL())), \
                patch.object(wichat_view, "_file_operation") as save:
            response = asyncio.run(wichat_view.upload(ParsedRequest()))
        self.assertEqual(response.status_code, 413)
        self.assertEqual(json.loads(response.body)["error"], "文件不能超过 256M")
        save.assert_not_called()

    def test_avatar_catalog_has_realistic_and_cartoon_presets(self):
        self.assertEqual(len(AVATAR_PRESETS), 70)
        self.assertTrue(any(value.startswith("realistic_") for value in AVATAR_PRESETS))
        self.assertTrue(any(value.startswith("cartoon_") for value in AVATAR_PRESETS))
        self.assertTrue(all(f"head_{index:02d}" in AVATAR_PRESETS for index in range(1, 31)))
        self.assertNotIn("head_31", AVATAR_PRESETS)
        self.assertIn(random_avatar_preset(), AVATAR_PRESETS)

    def test_avatar_endpoint_accepts_a_cartoon_preset_and_rejects_unknown_values(self):
        class Form:
            def __init__(self, values): self.values = values
            def get(self, key): return self.values.get(key)
            def multi_items(self): return []
        class FormContext:
            def __init__(self, values): self.form = Form(values)
            async def __aenter__(self): return self.form
            async def __aexit__(self, *_args): return False
        class Request:
            def __init__(self, values): self.values = values
            def form(self): return FormContext(self.values)
        service = WiChatService(FakeMySQL())
        with patch.object(wichat_view, "_actor", return_value={"username": "alice"}), patch.object(wichat_view, "_svc", return_value=service):
            result = asyncio.run(wichat_view.set_avatar(Request({"mode": "preset", "preset": "cartoon_16"})))
            rejected = asyncio.run(wichat_view.set_avatar(Request({"mode": "preset", "preset": "unknown"})))
            for index in range(1, 31):
                preset = f"head_{index:02d}"
                saved = asyncio.run(wichat_view.set_avatar(Request({"mode": "preset", "preset": preset})))
                self.assertEqual(saved["avatar_preset"], preset)
                self.assertEqual(service.db.updates[-1][1], ("preset", preset, None, "alice"))
        self.assertEqual(result["avatar_preset"], "cartoon_16")
        self.assertEqual(service.db.updates[0][1], ("preset", "cartoon_16", None, "alice"))
        self.assertEqual(rejected.status_code, 400)

    def test_file_manager_filter_scopes_microchat_files_to_joined_members(self):
        db = FakeMySQL()
        FileStorageService(mysql_client=db).list_files(is_admin=True, microchat_username="alice")
        sql = next(query for query, _ in db.queries if "SELECT file_id, original_name" in query)
        self.assertIn("source <> 'microchat' OR EXISTS", sql)
        self.assertIn("message_id>joined_after", sql)

    def test_messages_endpoint_returns_older_page_cursor(self):
        class Service:
            def __init__(self):
                self.db = FakeMySQL()
                self.args = None
            def is_member(self, *_args):
                return True
            def messages(self, cid, username, before, limit):
                self.args = (cid, username, before, limit)
                return [{"id": 9, "created_at": None}, {"id": 8, "created_at": None}]
            def mark_read(self, *_args):
                self.marked_read = _args

        service = Service()
        with patch.object(wichat_view, "_actor", return_value={"username": "alice"}), patch.object(wichat_view, "_svc", return_value=service):
            response = asyncio.run(wichat_view.messages(None, "c1", {"before": 10, "limit": 2}))
        self.assertEqual(service.args, ("c1", "alice", 10, 2))
        self.assertTrue(response["has_more"])
        self.assertEqual([message["id"] for message in response["messages"]], [8, 9])

    def test_search_endpoint_caps_query_and_requires_approved_actor(self):
        class Request:
            async def json(self): return {}

        service = type("Service", (), {"search": lambda self, username, query, limit: {"users": [], "messages": []}})()
        with patch.object(wichat_view, "_actor", return_value={"username": "alice"}), patch.object(wichat_view, "_svc", return_value=service):
            empty = asyncio.run(wichat_view.search(type("Request", (), {"query_params": {}})(), {"q": "   "}))
        self.assertEqual(empty, {"success": True, "users": [], "messages": []})

        captured = {}
        service.search = lambda username, query, limit: captured.update(username=username, query=query, limit=limit) or {"users": [], "messages": []}
        with patch.object(wichat_view, "_actor", return_value={"username": "alice"}), patch.object(wichat_view, "_svc", return_value=service):
            result = asyncio.run(wichat_view.search(None, {"q": "x" * 130}))
        self.assertEqual(captured, {"username": "alice", "query": "x" * 100, "limit": 30})
        self.assertEqual(result["success"], True)

    def test_send_endpoint_resolves_quote_only_from_visible_current_conversation(self):
        class Request:
            async def json(self): return {"body": "reply", "client_id": "quote-client", "reply_to_id": 9}

        class Service:
            def __init__(self): self.sent = None
            def ensure_sendable(self, *_args): return None
            def quoted_message(self, cid, username, message_id):
                self.lookup = (cid, username, message_id)
                return {"id": 9, "sender": "bob", "sender_name": "Bob", "body": "quoted text", "attachment_name": ""}
            def send(self, *args, **kwargs): self.sent = (args, kwargs); return 18

        service = Service()
        with patch.object(wichat_view, "_actor", return_value={"username": "alice"}), patch.object(wichat_view, "_svc", return_value=service):
            result = asyncio.run(wichat_view.send(Request(), "c1"))
        self.assertEqual(result, {"success": True, "message_id": 18})
        self.assertEqual(service.lookup, ("c1", "alice", 9))
        self.assertEqual(service.sent[1]["reply_meta"], {"message_id": 9, "sender": "bob", "sender_name": "Bob", "body": "quoted text", "attachment_name": ""})

    def test_dissolved_group_blocks_service_send(self):
        class DissolvedDB(FakeMySQL):
            def execute_query(self, sql, params=None):
                sql, params = record_statement(sql, params)
                if "FROM jxai_wichat_conversation WHERE id=%s" in sql:
                    return [{"kind":"group","dissolved_at":"2026-09-27 12:00:00"}]
                return super().execute_query(sql,params)

        with self.assertRaisesRegex(PermissionError,"已解散"):
            WiChatService(DissolvedDB()).send("g1","alice","new message","client-1")

    def test_creator_disband_marks_group_without_removing_history_members(self):
        class GroupDB(FakeMySQL):
            def execute_query(self, sql, params=None):
                sql, params = record_statement(sql, params)
                if "FROM jxai_wichat_conversation WHERE id=%s" in sql:
                    return [{"kind":"group","created_by":"alice","dissolved_at":None}]
                return super().execute_query(sql,params)

        db=GroupDB()
        self.assertTrue(WiChatService(db).disband_group("g1","alice"))
        sql,params=db.updates[-1]
        self.assertIn("SET dissolved_at=CURRENT_TIMESTAMP",sql)
        self.assertEqual(params,("g1",))


if __name__ == "__main__":
    unittest.main()
