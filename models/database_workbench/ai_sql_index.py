"""Rebuildable Chroma schema index with Redis coordination and freshness state."""
import hashlib
import json
import logging
import re
import threading
import time
import uuid

from redis.exceptions import RedisError

from client.redis_client import get_redis
from config import config

logger = logging.getLogger(__name__)
_LEASE_SECONDS = 300
_HEARTBEAT_SECONDS = 30
_DETAIL_TTL_SECONDS = 300
_MAX_DETAIL_BYTES = 262144
_MAX_CACHED_DETAILS = 64
_HNSW_RESULT_ERROR = 'Cannot return the results in a contigious 2D array'
_CACHE_DETAIL = """
redis.call('set', KEYS[1], ARGV[1], 'EX', ARGV[2])
redis.call('zadd', KEYS[2], ARGV[3], KEYS[1])
local stale = redis.call('zrange', KEYS[2], 0, -tonumber(ARGV[4]) - 1)
for _, key in ipairs(stale) do
    redis.call('del', key)
    redis.call('zrem', KEYS[2], key)
end
redis.call('expire', KEYS[2], ARGV[2])
return 1
"""
_PUBLISH = """
if redis.call('get', KEYS[1]) ~= ARGV[1] then return 0 end
if redis.call('get', KEYS[2]) ~= ARGV[2] then return 0 end
redis.call('set', KEYS[3], ARGV[3])
return 1
"""
_RENEW = """
if redis.call('get', KEYS[1]) == ARGV[1] then return redis.call('expire', KEYS[1], ARGV[2]) end
return 0
"""
_RELEASE = """
if redis.call('get', KEYS[1]) == ARGV[1] then return redis.call('del', KEYS[1]) end
return 0
"""
_INVALIDATE = """
local epoch = redis.call('incr', KEYS[1])
redis.call('set', KEYS[2], ARGV[1])
return epoch
"""
_BEGIN_REFRESH = """
if redis.call('exists', KEYS[4]) == 1 then return 0 end
if not redis.call('set', KEYS[1], ARGV[1], 'NX', 'EX', ARGV[3]) then return -1 end
local state = {}
local raw = redis.call('get', KEYS[2])
if raw then
    local ok, decoded = pcall(cjson.decode, raw)
    if ok and type(decoded) == 'table' then state = decoded end
end
state.database = ARGV[1]
state.status = 'stale'
state.error = ARGV[2]
state.fingerprint_checked_at = 0
redis.call('incr', KEYS[3])
redis.call('set', KEYS[2], cjson.encode(state))
return 1
"""
_INVALIDATE_IF_VERSION = """
local raw = redis.call('get', KEYS[2])
if not raw then return 0 end
local state = cjson.decode(raw)
if state.status ~= 'ready' or state.schema_fingerprint ~= ARGV[1] then return 0 end
redis.call('incr', KEYS[1])
redis.call('set', KEYS[2], ARGV[2])
return 1
"""
class AiSqlIndexError(ValueError):
    """AI SQL schema index is unavailable or cannot be trusted."""


def _schema_fingerprint(schema):
    encoded = json.dumps(
        {'document_format': 3, 'schema': schema},
        ensure_ascii=False, sort_keys=True, separators=(',', ':'), default=str,
    )
    return hashlib.sha256(encoded.encode('utf-8')).hexdigest()


def _table_document(item, related_tables):
    columns = item.get('columns') or []
    lines = [f"{item.get('type', 'TABLE')} {item['name']}"]
    if item.get('comment'):
        lines.append(f"表说明: {item['comment']}")
    lines.extend(
        f"字段 {column.get('name')} {column.get('type')} {'可空' if column.get('nullable') else '非空'}"
        + (f"；说明: {column['comment']}" if column.get('comment') else '')
        for column in columns
    )
    for key in item.get('unique_keys') or []:
        lines.append(f"{'主键' if key.get('primary') else '唯一键'} {', '.join(key.get('columns') or [])}")
    for foreign in item.get('foreign_keys') or []:
        lines.append(
            f"外键 {', '.join(foreign.get('columns') or [])} -> "
            f"{foreign.get('referenced_table')}.{', '.join(foreign.get('referenced_columns') or [])}"
        )
    if related_tables:
        lines.append('关联表: ' + ', '.join(sorted(related_tables, key=str.casefold)))
    return '\n'.join(lines)


class AiSqlSchemaIndex:
    def __init__(self, schema_loader, redis_client=None, vector_provider=None, clock=None):
        self.schema_loader = schema_loader
        self.redis = redis_client
        self.vector_provider = vector_provider
        self.clock = clock or time.time

    @staticmethod
    def _database(database):
        value = str(database or '').strip().lower()
        if value not in {'mysql'}:
            raise AiSqlIndexError('数据库仅支持 mysql')
        return value

    @staticmethod
    def _connection_identity(database):
        identity = [config.MYSQL_HOST, config.MYSQL_PORT, config.MYSQL_DATABASE, config.MYSQL_USER]
        return hashlib.sha256(json.dumps(identity, ensure_ascii=False).encode()).hexdigest()[:24]

    @classmethod
    def _prefix(cls, database):
        return f"myai:database-workbench:aisql:v1:{database}:{cls._connection_identity(database)}"

    @classmethod
    def _keys(cls, database):
        prefix = cls._prefix(database)
        return {
            'state': prefix + ':state',
            'lock': prefix + ':lock',
            'epoch': prefix + ':epoch',
            'refresh': prefix + ':refresh',
        }

    def _redis(self):
        return self.redis if self.redis is not None else get_redis(required=True)

    def _vector(self, database):
        if self.vector_provider is not None:
            return self.vector_provider(database)
        from client.chromadb_client import get_chroma_db
        return get_chroma_db(f'jxai_aisql_{database}').collection

    @staticmethod
    def _read_state(redis_client, key):
        raw = redis_client.get(key)
        if not raw:
            return {'status': 'missing', 'database': ''}
        try:
            value = json.loads(raw)
        except (TypeError, ValueError):
            return {'status': 'failed', 'error': 'AI SQL 索引状态无法读取，请刷新元数据'}
        return value if isinstance(value, dict) else {'status': 'failed', 'error': 'AI SQL 索引状态无效'}

    @staticmethod
    def _status_payload(state):
        return {
            'status': state.get('status', 'missing'),
            'database': state.get('database'),
            'updated_at': state.get('updated_at'),
            'object_count': int(state.get('object_count') or 0),
            'column_count': int(state.get('column_count') or 0),
            'document_count': int(state.get('document_count') or 0),
            'index_version': state.get('index_version'),
            'error': state.get('error'),
            'can_generate': state.get('status') == 'ready',
        }

    def get_status(self, database, check_freshness=True):
        database = self._database(database)
        keys = self._keys(database)
        try:
            redis_client = self._redis()
            state = self._read_state(redis_client, keys['state'])
            state['database'] = database
            if state.get('status') == 'ready' and not isinstance(state.get('table_manifest'), dict):
                self.invalidate_if_version(database, state.get('schema_fingerprint'), '索引文档格式已升级，正在刷新索引')
                return self._status_payload(self._read_state(redis_client, keys['state']))
            if state.get('status') in {'queued', 'building'} and not redis_client.get(keys['lock']):
                state = {**state, 'status': 'stale', 'error': '索引任务已中断，可重新构建'}
                redis_client.set(keys['state'], json.dumps(state, ensure_ascii=False))
            return self._status_payload(state)
        except Exception as exc:
            logger.warning('AI SQL 索引状态不可用: database=%s error=%s', database, type(exc).__name__)
            return {
                'status': 'failed', 'database': database, 'updated_at': None,
                'object_count': 0, 'column_count': 0, 'index_version': None,
                'error': 'AI SQL 元数据服务暂不可用，无法确认结构新鲜度', 'can_generate': False,
            }

    def invalidate(self, database, reason='数据库结构已变化，需要刷新 AI SQL 元数据'):
        database = self._database(database)
        keys = self._keys(database)
        try:
            redis_client = self._redis()
            previous = self._read_state(redis_client, keys['state'])
            state = {
                **previous,
                'database': database,
                'status': 'stale',
                'error': reason,
                'fingerprint_checked_at': 0,
            }
            redis_client.eval(
                _INVALIDATE, 2, keys['epoch'], keys['state'],
                json.dumps(state, ensure_ascii=False),
            )
            return True
        except Exception as exc:
            logger.warning('AI SQL 索引失效标记失败: database=%s error=%s', database, type(exc).__name__)
            return False

    def refresh_object(self, database, name, old_name=None):
        """Refresh one table/view document after a workbench read or DDL."""
        database = self._database(database)
        name = str(name or '').strip()
        old_name = str(old_name or name).strip()
        if not name:
            return False
        keys = self._keys(database)
        redis_client = self._redis()
        token = uuid.uuid4().hex
        if not redis_client.set(keys['lock'], token, nx=True, ex=_LEASE_SECONDS):
            return False
        try:
            state = self._read_state(redis_client, keys['state'])
            if state.get('status') != 'ready':
                return False
            loaded = self.schema_loader(database, [name]).get('objects') or []
            item = next((value for value in loaded if str(value.get('name', '')).casefold() == name.casefold()), None)
            collection = self._vector(database)
            connection_id = self._connection_identity(database)
            existing = collection.get(where={'$and': [
                {'database': {'$eq': database}}, {'table_name': {'$eq': old_name}},
                {'connection_id': {'$eq': connection_id}},
            ]}, include=['metadatas'])
            stale_ids = [identifier for identifier, metadata in zip(existing.get('ids') or [], existing.get('metadatas') or [])
                         if metadata and str(metadata.get('table_name') or '').casefold() == old_name.casefold()
                         and metadata.get('connection_id') == connection_id]
            manifest = dict(state.get('table_manifest') or {})
            previous_key = next((key for key in manifest if key.casefold() == old_name.casefold()), old_name)
            previous = manifest.pop(previous_key, None)
            if item is not None:
                related = sorted({str(row.get('referenced_table')) for row in item.get('foreign_keys') or []
                                  if row.get('referenced_table')}, key=str.casefold)
                document = _table_document(item, set(related))
                identity = hashlib.sha256(f'{connection_id}\x00{item["name"]}\x00{token}'.encode()).hexdigest()
                manifest[item['name']] = {
                    'id': identity, 'schema_fingerprint': _schema_fingerprint(item),
                    'document_fingerprint': _schema_fingerprint({'table': item, 'document': document}),
                    'column_count': len(item.get('columns') or []),
                }
                collection.upsert(documents=[document], ids=[identity], metadatas=[{
                    'database': database, 'connection_id': connection_id, 'document_version': identity,
                    'table_name': item['name'], 'object_type': str(item.get('type') or 'TABLE'),
                    'related_tables': json.dumps(related, ensure_ascii=False),
                }])
            fingerprint = _schema_fingerprint({key: value['schema_fingerprint'] for key, value in sorted(manifest.items())})
            state.update({
                'table_manifest': manifest, 'schema_fingerprint': fingerprint, 'index_version': fingerprint,
                'object_count': len(manifest), 'document_count': len(manifest),
                'column_count': sum(int(value.get('column_count') or 0) for value in manifest.values()),
                'updated_at': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime(self.clock())),
                'fingerprint_checked_at': self.clock(), 'status': 'ready', 'error': None,
            })
            redis_client.set(keys['state'], json.dumps(state, ensure_ascii=False))
            if stale_ids:
                collection.delete(ids=stale_ids)
            return True
        finally:
            redis_client.eval(_RELEASE, 1, keys['lock'], token)

    def begin_refresh(self, database, reason='用户请求刷新 AI SQL 元数据', cooldown_seconds=30):
        database = self._database(database)
        keys = self._keys(database)
        try:
            result = self._redis().eval(
                _BEGIN_REFRESH, 4, keys['refresh'], keys['state'], keys['epoch'], keys['lock'],
                database, reason, int(cooldown_seconds),
            )
            return {1: 'accepted', 0: 'building', -1: 'limited'}.get(int(result), 'unavailable')
        except Exception as exc:
            logger.warning('AI SQL 索引刷新请求不可用: database=%s error=%s', database, type(exc).__name__)
            return 'unavailable'

    def invalidate_if_version(self, database, expected_version, reason):
        database = self._database(database)
        keys = self._keys(database)
        try:
            redis_client = self._redis()
            previous = self._read_state(redis_client, keys['state'])
            state = {
                **previous,
                'database': database,
                'status': 'stale',
                'error': reason,
                'fingerprint_checked_at': 0,
            }
            invalidated = redis_client.eval(
                _INVALIDATE_IF_VERSION, 2, keys['epoch'], keys['state'], expected_version,
                json.dumps(state, ensure_ascii=False),
            )
            return bool(invalidated)
        except Exception as exc:
            logger.warning('AI SQL 索引版本失效标记失败: database=%s error=%s', database, type(exc).__name__)
            return False

    def claim_build(self, database, force=False):
        database = self._database(database)
        keys = self._keys(database)
        redis_client = self._redis()
        redis_client.setnx(keys['epoch'], 0)
        state = self._read_state(redis_client, keys['state'])
        if state.get('status') in {'queued', 'building'} and redis_client.get(keys['lock']):
            return state, None, None
        if state.get('status') == 'ready' and not force:
            return state, None, None
        token = uuid.uuid4().hex
        if not redis_client.set(keys['lock'], token, nx=True, ex=_LEASE_SECONDS):
            return self._read_state(redis_client, keys['state']), None, None
        epoch = int(redis_client.get(keys['epoch']) or 0)
        state = {
            **state,
            'database': database,
            'status': 'queued',
            'error': None,
            'queued_at': self.clock(),
        }
        redis_client.set(keys['state'], json.dumps(state, ensure_ascii=False))
        return state, token, epoch

    def abandon_claim(self, database, token):
        """Release a claim when durable submission fails before responding."""
        keys = self._keys(self._database(database))
        self.invalidate(database, '索引任务提交失败，请重试')
        self._redis().eval(_RELEASE, 1, keys['lock'], token)

    def build_claimed(self, database, token, epoch):
        database = self._database(database)
        keys = self._keys(database)
        redis_client = self._redis()
        renew_stop = threading.Event()

        def renew():
            while not renew_stop.wait(_HEARTBEAT_SECONDS):
                try:
                    if not redis_client.eval(_RENEW, 1, keys['lock'], token, _LEASE_SECONDS):
                        return
                except RedisError:
                    return

        heartbeat = threading.Thread(target=renew, name='aisql-index-lock-renew', daemon=True)
        heartbeat.start()
        state = {}
        try:
            state = self._read_state(redis_client, keys['state'])
            if redis_client.get(keys['lock']) != token or int(redis_client.get(keys['epoch']) or 0) != epoch:
                return
            state.update({'database': database, 'status': 'building', 'started_at': self.clock(), 'error': None})
            redis_client.set(keys['state'], json.dumps(state, ensure_ascii=False))

            schema = self.schema_loader(database)
            fingerprint = _schema_fingerprint(schema)
            objects = schema.get('objects') or []
            object_names = {str(item.get('name') or '').casefold(): str(item.get('name') or '') for item in objects}
            related = {key: set() for key in object_names}
            for item in objects:
                owner = str(item.get('name') or '')
                owner_key = owner.casefold()
                for foreign in item.get('foreign_keys') or []:
                    target = str(foreign.get('referenced_table') or '')
                    target_key = target.casefold()
                    if target_key in related and owner_key in related:
                        related[owner_key].add(object_names[target_key])
                        related[target_key].add(owner)

            collection = self._vector(database)
            connection_id = self._connection_identity(database)
            existing = collection.get(where={'database': database}, include=['metadatas'])
            existing_ids = set(existing.get('ids') or [])
            previous_manifest = state.get('table_manifest') or {}
            manifest = {}
            documents, identifiers, metadatas = [], [], []
            for item in objects:
                name = str(item.get('name') or '')
                if not name:
                    continue
                document = _table_document(item, related.get(name.casefold(), set()))
                table_version = _schema_fingerprint(item)
                document_version = _schema_fingerprint({'table': item, 'document': document})
                previous = previous_manifest.get(name) or {}
                if previous.get('document_fingerprint') == document_version and previous.get('id') in existing_ids:
                    manifest[name] = {**previous, 'column_count': len(item.get('columns') or [])}
                    continue
                # New versions get unique IDs so an expired builder cannot overwrite a published document.
                identity = hashlib.sha256(f'{connection_id}\x00{name}\x00{token}'.encode()).hexdigest()
                manifest[name] = {
                    'id': identity, 'schema_fingerprint': table_version,
                    'document_fingerprint': document_version, 'column_count': len(item.get('columns') or []),
                }
                documents.append(document)
                identifiers.append(identity)
                metadatas.append({
                    'database': database,
                    'connection_id': connection_id,
                    'document_version': identity,
                    'table_name': name,
                    'object_type': str(item.get('type') or 'TABLE'),
                    'related_tables': json.dumps(sorted(related.get(name.casefold(), set()), key=str.casefold), ensure_ascii=False),
                })

            for offset in range(0, len(documents), 200):
                if redis_client.get(keys['lock']) != token or int(redis_client.get(keys['epoch']) or 0) != epoch:
                    return
                collection.upsert(
                    documents=documents[offset:offset + 200],
                    ids=identifiers[offset:offset + 200],
                    metadatas=metadatas[offset:offset + 200],
                )

            ready = {
                'database': database,
                'status': 'ready',
                'index_version': fingerprint,
                'schema_fingerprint': fingerprint,
                'updated_at': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime(self.clock())),
                'fingerprint_checked_at': self.clock(),
                'object_count': len(objects),
                'column_count': sum(len(item.get('columns') or []) for item in objects),
                'document_count': len(manifest),
                'table_manifest': manifest,
                'error': None,
            }
            published = redis_client.eval(
                _PUBLISH, 3, keys['lock'], keys['epoch'], keys['state'], token, str(epoch),
                json.dumps(ready, ensure_ascii=False),
            )
            if not published:
                logger.info('AI SQL schema build fenced out: database=%s', database)
                return
            try:
                active_ids = {item['id'] for item in manifest.values()}
                stale_ids = [
                    doc_id for doc_id, metadata in zip(existing.get('ids') or [], existing.get('metadatas') or [])
                    if metadata and metadata.get('connection_id') in (None, connection_id) and doc_id not in active_ids
                ]
                if stale_ids:
                    collection.delete(ids=stale_ids)
            except Exception:
                logger.warning('AI SQL 旧索引文档清理失败: database=%s', database, exc_info=True)
        except Exception:
            logger.exception('AI SQL schema index build failed: database=%s', database)
            if redis_client.get(keys['lock']) == token and int(redis_client.get(keys['epoch']) or 0) == epoch:
                failed = {
                    **state,
                    'database': database,
                    'status': 'failed',
                    'error': '元数据索引构建失败，请刷新后重试',
                    'failed_at': self.clock(),
                }
                redis_client.set(keys['state'], json.dumps(failed, ensure_ascii=False))
        finally:
            renew_stop.set()
            heartbeat.join(timeout=2)
            try:
                redis_client.eval(_RELEASE, 1, keys['lock'], token)
            except RedisError:
                logger.warning('AI SQL 索引锁释放失败，将按租约自动过期')

    def _candidate_schema(self, database, names, manifest, index_version):
        redis_client = self._redis()
        objects, missing = {}, []
        for name in names:
            version = manifest[name]['schema_fingerprint']
            cache_key = f'{self._prefix(database)}:detail:{version}'
            try:
                raw = redis_client.get(cache_key)
                item = json.loads(raw) if raw else None
            except (RedisError, TypeError, ValueError):
                item = None
            if isinstance(item, dict) and _schema_fingerprint(item) == version:
                objects[name] = item
            else:
                missing.append(name)
        if missing:
            schema = self.schema_loader(database, missing)
            loaded = {item['name']: item for item in schema.get('objects') or []}
            for name in missing:
                item = loaded.get(name)
                version = manifest[name]['schema_fingerprint']
                if item is None or _schema_fingerprint(item) != version:
                    self.invalidate_if_version(database, index_version, '候选表结构已变化，请等待索引刷新后重试')
                    raise AiSqlIndexError('候选表结构已变化，请等待索引刷新后重试')
                objects[name] = item
                encoded = json.dumps(item, ensure_ascii=False, default=str)
                if len(encoded.encode('utf-8')) <= _MAX_DETAIL_BYTES:
                    try:
                        redis_client.eval(
                            _CACHE_DETAIL, 2, f'{self._prefix(database)}:detail:{version}',
                            f'{self._prefix(database)}:details:recent', encoded, _DETAIL_TTL_SECONDS,
                            self.clock(), _MAX_CACHED_DETAILS,
                        )
                    except RedisError:
                        logger.warning('AI SQL 候选表缓存写入失败: %s', database)
        return {'database': database, 'objects': [objects[name] for name in names]}

    def retrieve(self, database, question, top_k=6, neighbor_limit=4, context_table=None):
        database = self._database(database)
        status = self.get_status(database)
        if not status.get('can_generate'):
            raise AiSqlIndexError(status.get('error') or 'AI SQL 元数据索引未就绪')
        state = self._read_state(self._redis(), self._keys(database)['state'])
        manifest = state.get('table_manifest') or {}
        if state.get('status') != 'ready' or state.get('index_version') != status['index_version']:
            raise AiSqlIndexError('元数据索引正在变化，请重试')
        if not manifest:
            raise AiSqlIndexError('未检索到可用表结构，请补充表名或业务含义')
        # An explicit identifier is stronger evidence than similarity ranking or UI context.
        named = [name for name in manifest if re.search(
            r'(?<![A-Za-z0-9_$])' + re.escape(name) + r'(?![A-Za-z0-9_$])', str(question), re.I,
        )]
        selected_context = next((name for name in manifest if name.casefold() == str(context_table or '').casefold()), None)
        if context_table and not selected_context and not named:
            raise AiSqlIndexError('当前选中表不在本连接的有效索引中，请重新选择表')
        direct = (named or ([selected_context] if selected_context else [])) if context_table else []
        # Keep retrieval/FK expansion for requests that explicitly need related tables.
        if re.search(r'关联|连接|联表|\bjoin\b', str(question), re.I):
            direct = []
        if direct:
            refreshed = self._candidate_schema(database, direct, manifest, status['index_version'])
            self.assert_current(database, status['index_version'])
            return {
                'schema': refreshed, 'table_names': [item['name'] for item in refreshed['objects']],
                'index_version': status['index_version'], 'updated_at': status.get('updated_at'),
                'context_table': selected_context if not named else None,
            }
        collection = self._vector(database)
        query_filter = {'$and': [
            {'database': {'$eq': database}},
            {'connection_id': {'$eq': self._connection_identity(database)}},
            {'document_version': {'$in': [item['id'] for item in manifest.values()]}},
        ]}
        n_results = min(max(1, int(top_k)), max(1, status.get('document_count', 0)))
        result = None
        degraded = False
        # Chroma/HNSW can fail to return k results after repeated vector deletions.
        while True:
            try:
                result = collection.query(
                    query_texts=[str(question)],
                    n_results=n_results,
                    where=query_filter,
                    include=['metadatas', 'documents', 'distances'],
                )
                break
            except RuntimeError as exc:
                if _HNSW_RESULT_ERROR not in str(exc):
                    raise
                if n_results == 1:
                    logger.error('AI SQL HNSW 检索在 n_results=1 时仍失败: database=%s', database)
                    raise AiSqlIndexError('AI SQL 向量索引检索失败，请联系管理员重建索引') from exc
                next_n_results = max(1, n_results // 2)
                logger.warning(
                    'AI SQL HNSW 检索降级: database=%s n_results=%d next_n_results=%d',
                    database, n_results, next_n_results,
                )
                degraded = True
                n_results = next_n_results
        table_names, neighbor_names = [], []
        result_metas = ((result.get('metadatas') or [[]])[0] or [])
        for metadata in result_metas:
            if not metadata:
                continue
            name = str(metadata.get('table_name') or '')
            if name not in manifest or metadata.get('document_version') != manifest[name]['id']:
                continue
            if name and name.casefold() not in {value.casefold() for value in table_names}:
                table_names.append(name)
            try:
                related = json.loads(metadata.get('related_tables') or '[]')
            except (TypeError, ValueError):
                related = []
            for related_name in related:
                if len(neighbor_names) >= neighbor_limit:
                    break
                if related_name and related_name.casefold() not in {
                    value.casefold() for value in table_names + neighbor_names
                } and related_name in manifest:
                    neighbor_names.append(related_name)
        selected = list(dict.fromkeys(table_names + neighbor_names))
        if not selected:
            raise AiSqlIndexError('未检索到可用表结构，请补充表名或业务含义')
        refreshed = self._candidate_schema(database, selected, manifest, status['index_version'])
        self.assert_current(database, status['index_version'])
        retrieved = {
            'schema': refreshed,
            'table_names': [item['name'] for item in refreshed['objects']],
            'index_version': status['index_version'],
            'updated_at': status.get('updated_at'),
        }
        if degraded:
            retrieved['warnings'] = ['向量索引检索发生降级，候选表范围可能不完整，请核对生成 SQL']
        return retrieved

    def assert_current(self, database, index_version):
        latest = self.get_status(database)
        if latest.get('status') != 'ready' or latest.get('index_version') != index_version:
            raise AiSqlIndexError('元数据索引已变化，请重试')
