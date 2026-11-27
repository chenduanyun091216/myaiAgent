"""Report the saved definitions that still reference a connection."""

import json

from sqlalchemy import or_, select


def connection_references(session, kind, connection_id):
    from models.agent_studio.entities import StudioAgent
    from models.chat.embed_applications import SETTING_KEY as EMBED_KEY
    from models.data_integration.entities import IntegrationStrategy
    from models.manager.connections import _DEFAULTS_KEY
    from models.manager.settings import RuntimeSetting
    from models.scheduler.entities import SchedulerTask
    from models.sql2api.repository import KEY as SQL2API_KEY
    from models.workflow.entities import Workflow

    def setting(key):
        row = session.get(RuntimeSetting, key)
        return json.loads(row.value_json) if row else {}

    references = []
    if kind == 'model':
        references.extend({'type': '模型默认配置', 'id': role} for role, ident in setting(_DEFAULTS_KEY).items()
                          if ident == connection_id)
        agents = session.scalars(select(StudioAgent.id).where(StudioAgent.model == connection_id))
        references.extend({'type': '智能体', 'id': identifier} for identifier in agents)
        node_type, reference_key = 'llm', 'model_config_id'
    else:
        kind_query = select(SchedulerTask.id, SchedulerTask.config_json).where(SchedulerTask.task_type == 'sql')
        for row in session.execute(kind_query):
            if json.loads(row.config_json).get('data_source_id') == connection_id:
                references.append({'type': '定时调度', 'id': row.id})
        strategies = session.scalars(select(IntegrationStrategy.id).where(or_(
            IntegrationStrategy.source_data_source_id == connection_id,
            IntegrationStrategy.target_data_source_id == connection_id,
        )))
        references.extend({'type': '数据集成', 'id': identifier} for identifier in strategies)
        for folder in setting(SQL2API_KEY).get('folders', []):
            for api in folder.get('apis', []):
                if any((draft or {}).get('data_source_id') == connection_id for draft in (api, api.get('published'))):
                    references.append({'type': 'SQL2API', 'id': api.get('id')})
        for app_id, app in setting(EMBED_KEY).get('apps', {}).items():
            if not app.get('deleted') and app.get('sql_data_source_id') == connection_id:
                references.append({'type': '嵌入应用', 'id': app_id})
        node_type, reference_key = 'database', 'data_source_id'
    for row in session.execute(select(Workflow.id, Workflow.definition_json)):
        for node in json.loads(row.definition_json).get('nodes', []):
            if node.get('type') == node_type and node.get('config', {}).get(reference_key) == connection_id:
                references.append({'type': '工作流', 'id': row.id, 'node': node.get('id')})
    return references
