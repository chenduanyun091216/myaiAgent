from contextlib import contextmanager
from unittest.mock import patch

from models.manager.users import ManagerUserService


def test_collection_owners_use_one_read_when_already_initialized():
    class Database:
        def __init__(self):
            self.reads = 0
            self.inserts = []

        def execute_query(self, _statement):
            self.reads += 1
            return [
                {"collection_name": "books", "owner_username": "alice"},
                {"collection_name": "faq", "owner_username": "bob"},
            ]

        @contextmanager
        def transaction(self):
            yield self

        def insert_missing(self, *_args):
            self.inserts.append(_args)

    database = Database()
    with patch("models.manager.users.ORMClient", return_value=database):
        owners = ManagerUserService().ensure_collection_owners(["books", "faq", "books"])

    assert owners == {"books": "alice", "faq": "bob"}
    assert database.reads == 1
    assert database.inserts == []


def test_collection_owner_batch_inserts_missing_rows_and_returns_defaults():
    class Database:
        def __init__(self):
            self.reads = 0
            self.inserts = []

        def execute_query(self, _statement):
            self.reads += 1
            if self.reads == 1:
                return [{"collection_name": "books", "owner_username": "alice"}]
            return [{"collection_name": "archive", "owner_username": "bdaadm"}]

        @contextmanager
        def transaction(self):
            yield self

        def insert_missing(self, model, values):
            self.inserts.append((model, values))

    database = Database()
    with patch("models.manager.users.ORMClient", return_value=database):
        owners = ManagerUserService().ensure_collection_owners(["books", "archive"])

    assert owners == {"books": "alice", "archive": "bdaadm"}
    assert database.reads == 2
    assert [(values["collection_name"], values["owner_username"]) for _, values in database.inserts] == [
        ("archive", "bdaadm")
    ]
