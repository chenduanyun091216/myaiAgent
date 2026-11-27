from models.llm.templates import PromptTemplateService
from models.manager.users import ManagerUserService
from models.data_integration.service import DataIntegrationService
from models.scheduler.service import SchedulerService
from models.workflow.service import WorkflowService
from models.files.storage import FileStorageService
from models.files.favorites import PersonalFavoritesService
from common_tools.service import CommonToolsService
from models.wichat.service import WiChatService
from models.storage.database import get_database
from models.chat.embed_schema import ensure_embed_indexes
import logging

logger = logging.getLogger(__name__)

def init_database(first_admin=None):
    """Initialize an empty or interrupted MyAIAgent installation."""
    from runtime.install_configuration import validate_install_configuration
    from models.storage.database import schema_initialization_lock
    from models.storage.ownership import SCHEMA_VERSION
    from sqlalchemy import text

    validate_install_configuration()
    database = get_database()
    with schema_initialization_lock(database.engine, allow_initialize=True) as (connection, version):
        users = ManagerUserService()
        if version != SCHEMA_VERSION:
            database.init_tables()
            ensure_embed_indexes(database.engine)
            PromptTemplateService()._init_prompt_template_table()
            users.init_user_table()
            users.init_collection_owner_table()
            DataIntegrationService().init_strategy_table()
            WorkflowService().init_tables()
            FileStorageService().init_table()
            PersonalFavoritesService().init_table()
            WiChatService().init_tables()
            SchedulerService().init_tables()
            CommonToolsService().init_tables()
            if version == 1:
                connection.execute(text(
                    'UPDATE myai_data_integration_strategy SET enabled=0, next_run_at=NULL '
                    'WHERE source_data_source_id IS NULL OR target_data_source_id IS NULL'
                ))
                connection.execute(text(
                    "UPDATE myai_scheduler_task SET enabled=0, next_run_at=NULL WHERE task_type='sql' "
                    "AND JSON_EXTRACT(config_json, '$.data_source_id') IS NULL"
                ))
            if version in (1, 2):
                from models.workflow.definition import retired_ocr_issues
                import json

                rows = connection.execute(text(
                    'SELECT id, definition_json FROM myai_workflow WHERE api_enabled = 1'
                )).all()
                for workflow_id, raw in rows:
                    if retired_ocr_issues(json.loads(raw)):
                        connection.execute(text('UPDATE myai_workflow SET api_enabled = 0 WHERE id = :id'),
                                           {'id': workflow_id})
                connection.execute(text(
                    "UPDATE myai_strategy_job SET status='failed', finished_at=CURRENT_TIMESTAMP "
                    "WHERE kind IN ('distribution','manual_distribution') AND status IN ('queued','running')"
                ))
        if first_admin:
            users.create_first_admin(*first_admin)
        if version != SCHEMA_VERSION:
            connection.execute(
                text('UPDATE myai_installation SET schema_version = :version WHERE id = 1'),
                {'version': SCHEMA_VERSION},
            )
            connection.commit()
    logger.info('MyAIAgent 系统表初始化完成')
    return True


def require_installed_database():
    from runtime.install_configuration import validate_install_configuration
    from models.storage.database import schema_initialization_lock

    validate_install_configuration()
    database = get_database()
    with schema_initialization_lock(database.engine):
        return database
