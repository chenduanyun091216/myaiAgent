"""Generate SQL through native LLM/SQL/Redis and isolated file/model work."""
from sqlalchemy.util.concurrency import await_only

from client.llm_client import get_llm_client
from models.database_workbench.ai_sql import AiSqlService
from models.manager.async_config import get_app_config
from utils.async_boundary import call_service


class _LLMBridge:
    def __init__(self, client):
        self.client = client

    def chat(self, **kwargs):
        return await_only(self.client.achat(**kwargs))


class _NativeAiSqlService(AiSqlService):
    def _app_config(self):
        return await_only(get_app_config())

    def _examples(self, database, question):
        return []



class _LiveBusinessIndex:
    """Read current, authorized structure without sharing the legacy schema cache."""

    def __init__(self, workbench, source):
        self.workbench = workbench
        self.schema = source.ai_sql_schema

    def retrieve(self, database, question, context_table=None):
        connection = self.workbench.source
        names = connection.settings['tables']
        if context_table:
            self.workbench._table(context_table)
        if len(names) > 64:
            mentioned = [name for name in names if name.casefold() in question.casefold()]
            names = list(dict.fromkeys(([context_table] if context_table else []) + mentioned))[:64]
            if not names:
                raise ValueError('数据源授权表较多，请先选择表或在问题中指定表名')
        schema = self.schema(database, names)
        return {'schema': schema, 'index_version': f'{connection.id}:{connection.version}',
                'context_table': context_table, 'updated_at': None}

    def assert_current(self, database, version):
        return None


async def generate_business_sql(workbench, question, context_table=None):
    def execute(source):
        service = _NativeAiSqlService(
            source=source, index=_LiveBusinessIndex(workbench, source),
            llm_client_provider=lambda: _LLMBridge(await_only(call_service(get_llm_client))),
            value_sampler=_NoSharedSamples(),
        )
        return service.generate('mysql', question, context_table)

    return await workbench._operate('mysql', execute)


class _NoSharedSamples:
    def sample(self, database, question, objects):
        return {}
