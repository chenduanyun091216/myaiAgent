"""Shared metadata snapshots; business data and write validation remain live."""
import hashlib
import json
import logging
import threading
import time
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone

from redis.exceptions import RedisError

from client.redis_client import get_redis
from config import config
from models.database_workbench.service import DatabaseWorkbenchError, DatabaseWorkbenchService

logger = logging.getLogger(__name__)
# A fenced lease bounds refresh work. Expired owners can never publish over a newer refresh.
_LEASE_SECONDS = 300
_PUBLISH = """
if redis.call('get', KEYS[1]) ~= ARGV[1] then return 0 end
redis.call('set', KEYS[2], ARGV[2])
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


class MetadataRefreshBusy(DatabaseWorkbenchError):
    pass


class MetadataCache:
    def __init__(self, source=None, redis_client=None, stop_event=None):
        self.source = source if source is not None else DatabaseWorkbenchService()
        self.redis = redis_client
        self.stop_event = stop_event

    def _client(self):
        return self.redis if self.redis is not None else get_redis()

    @staticmethod
    def _key(database):
        identity = [config.MYSQL_HOST, config.MYSQL_PORT, config.MYSQL_DATABASE, config.MYSQL_USER]
        digest = hashlib.sha256(json.dumps(identity).encode()).hexdigest()[:24]
        return f'myai:database-workbench:metadata:v1:{database}:{digest}'

    @staticmethod
    def _object_key(name, kind):
        kind = 'TABLE' if kind in ('TABLE', 'BASE TABLE') else kind
        return f'{kind}:{name}'

    def _read(self, database):
        try:
            raw = self._client().get(self._key(database))
            snapshot = json.loads(raw) if raw else None
            if snapshot and isinstance(snapshot.get('objects'), dict) and isinstance(snapshot.get('details'), dict):
                return snapshot
        except (RedisError, ValueError, TypeError, AttributeError):
            logger.warning('数据库工作台元数据缓存不可读: %s', database)
        return None

    def _claim(self, database):
        key, token = self._key(database) + ':lock', uuid.uuid4().hex
        try:
            if self._client().set(key, token, nx=True, ex=_LEASE_SECONDS):
                return key, token
        except RedisError:
            return None
        raise MetadataRefreshBusy('数据库元数据正在刷新，请稍后重试；原缓存仍可读取')

    def _publish(self, database, snapshot, claim):
        if not claim:
            return False
        if self.stop_event and self.stop_event.is_set():
            raise DatabaseWorkbenchError('元数据预加载已停止')
        try:
            published = self._client().eval(
                _PUBLISH, 2, claim[0], self._key(database), claim[1],
                json.dumps(snapshot, ensure_ascii=False, default=str),
            )
        except RedisError:
            return False
        if not published:
            raise DatabaseWorkbenchError('元数据刷新租约已过期，未覆盖缓存，请重新刷新')
        return True

    def _release(self, claim):
        if claim:
            try:
                self._client().eval(_RELEASE, 1, claim[0], claim[1])
            except RedisError:
                logger.warning('数据库工作台刷新锁释放失败，将按租约自动过期')

    @staticmethod
    def _result(value, source, updated_at=None, warning=None):
        result = dict(value)
        result['_metadata_cache'] = {'source': source, 'updated_at': updated_at}
        if warning:
            result['_metadata_cache']['warning'] = warning
        return result

    def _merge_detail(self, database, key, expected_updated_at, updates):
        if not expected_updated_at:
            return False, None, None
        claim = None
        warning = None
        updated_at = expected_updated_at
        stored = False
        try:
            claim = self._claim(database)
            if not claim:
                warning = 'Redis 不可用，已直连数据库；共享缓存未更新'
            else:
                latest = self._read(database)
                latest_detail = latest and latest['details'].get(key)
                if latest_detail and latest_detail.get('updated_at') == expected_updated_at:
                    details = dict(latest['details'])
                    detail_value = dict(latest_detail['value'])
                    detail_value.update(updates)
                    details[key] = {**latest_detail, 'value': detail_value}
                    stored = self._publish(database, {**latest, 'details': details}, claim)
                    if stored:
                        updated_at = latest_detail['updated_at']
                    else:
                        warning = 'Redis 不可用，已直连数据库；共享缓存未更新'
        except MetadataRefreshBusy as exc:
            warning = str(exc)
        except Exception:
            logger.exception('数据库工作台对象详情缓存更新失败: %s', database)
            warning = '元数据已读取，但共享缓存未更新'
        finally:
            self._release(claim)
        return stored, updated_at, warning

    @contextmanager
    def _renew_lease(self, claim):
        renew_stop = threading.Event()

        def renew():
            while not renew_stop.wait(30):
                if self.stop_event and self.stop_event.is_set():
                    return
                try:
                    if not self._client().eval(_RENEW, 1, claim[0], claim[1], _LEASE_SECONDS):
                        return
                except RedisError:
                    return

        renew_thread = threading.Thread(target=renew, name='metadata-lock-renew', daemon=True) if claim else None
        if renew_thread:
            renew_thread.start()
        try:
            yield
        finally:
            renew_stop.set()
            if renew_thread:
                renew_thread.join(timeout=2)

    def _refresh(self, database, target=None, startup_since=None, force=False, include_properties=True):
        claim = self._claim(database)
        try:
            with self._renew_lease(claim):
                return self._refresh_snapshot(database, claim, target, startup_since, force, include_properties)
        finally:
            self._release(claim)

    def _refresh_snapshot(self, database, claim, target, startup_since, force, include_properties):
        previous = self._read(database)
        # Workers that started together share the first completed startup snapshot.
        if startup_since and previous and previous.get('refreshed_at', 0) >= startup_since:
            return previous, True
        if target == '' and previous and not force:
            return previous, True
        updated_at = datetime.now(timezone.utc).isoformat()
        if target:
            kind, name = target.split(':', 1)
            detail = self.source.get_object(database, name, kind)
            objects = previous['objects'] if previous else self.source.list_objects(database)
            details = dict(previous['details']) if previous else {}
            details.pop(target, None)
            details[target] = {'value': detail, 'updated_at': updated_at}
        else:
            objects = self.source.list_objects(database)
            details = {}
        snapshot = {
            'objects': objects, 'details': details,
            'updated_at': previous['updated_at'] if target and previous else datetime.now(timezone.utc).isoformat(),
            'refreshed_at': time.time() if not target else (previous or {}).get('refreshed_at', 0),
        }
        return snapshot, self._publish(database, snapshot, claim)

    def list_objects(self, database, refresh=False):
        database = DatabaseWorkbenchService._database(database)
        snapshot = None if refresh else self._read(database)
        if snapshot:
            return self._result(snapshot['objects'], 'redis', snapshot['updated_at'])
        # Refresh only the object list; details are loaded for the object the user opens.
        if not refresh:
            try:
                snapshot, stored = self._refresh(database, target='')
            except MetadataRefreshBusy as exc:
                return self._result(self.source.list_objects(database), 'database', warning=str(exc))
        else:
            snapshot, stored = self._refresh(database, target='', force=True)
        return self._result(snapshot['objects'], 'redis' if stored else 'database', snapshot['updated_at'],
                            None if stored else 'Redis 不可用，已直连数据库；共享缓存未更新')

    def get_object(self, database, name, object_type, refresh=False, include_properties=True, refresh_index=True):
        database = DatabaseWorkbenchService._database(database)
        name, kind = str(name or '').strip(), str(object_type or '').upper()
        if kind == 'BASE TABLE':
            kind = 'TABLE'
        key = self._object_key(name, kind)
        snapshot = None if refresh else self._read(database)
        cached = snapshot and snapshot['details'].get(key)
        cached_properties = cached and (
            cached.get('value', {}).get('properties_loaded') is True
            or 'properties_loaded' not in cached.get('value', {}) and 'indexes' in cached.get('value', {})
        )
        if cached:
            return self._result(cached['value'], 'redis', cached['updated_at'])
        try:
            snapshot, stored = self._refresh(database, target=key, include_properties=include_properties)
        except MetadataRefreshBusy as exc:
            if refresh:
                raise
            return self._result(self.source.get_object(database, name, kind), 'database', warning=str(exc))
        cached = snapshot['details'][key]
        result = self._result(cached['value'], 'redis' if stored else 'database', cached['updated_at'],
                              None if stored else 'Redis 不可用，已直连数据库；共享缓存未更新')
        if refresh and refresh_index and kind in {'TABLE', 'VIEW'}:
            try:
                from models.database_workbench.ai_sql_index import AiSqlSchemaIndex
                if not AiSqlSchemaIndex(self.source.ai_sql_schema).refresh_object(database, name):
                    result['_metadata_cache']['warning'] = '对象详情已刷新；SQL AI 索引未就绪或正在刷新'
            except Exception:
                logger.exception('数据库工作台刷新 SQL AI 对象索引失败: %s.%s', database, name)
                result['_metadata_cache']['warning'] = '对象详情已刷新；SQL AI 索引更新失败'
        return result

    def get_object_ddl(self, database, name, object_type, refresh=False):
        database = DatabaseWorkbenchService._database(database)
        name, kind = str(name or '').strip(), str(object_type or '').upper()
        if kind == 'BASE TABLE':
            kind = 'TABLE'
        key = self._object_key(name, kind)
        snapshot = self._read(database)
        cached = snapshot and snapshot['details'].get(key)
        cached_value = cached.get('value', {}) if cached else {}
        if not refresh and cached and cached_value.get('ddl_loaded') is True and cached_value.get('ddl'):
            return self._result({
                'database': database, 'name': name, 'object_type': kind,
                'ddl': cached_value['ddl'], 'ddl_loaded': True,
            }, 'redis', cached['updated_at'])

        table_detail = None
        if table_detail is not None:
            result = self.source.get_object_ddl(database, name, kind, table_detail=table_detail)
        else:
            result = self.source.get_object_ddl(database, name, kind)
        result = dict(result)
        if result.get('ddl'):
            result['ddl_loaded'] = True
        updated_at = cached.get('updated_at') if cached else None
        warning = None
        stored = False
        if result.get('ddl') and cached:
            stored, updated_at, warning = self._merge_detail(
                database, key, updated_at, {'ddl': result['ddl'], 'ddl_loaded': True},
            )
            if stored:
                result.pop('ddl_error', None)
        source = 'redis' if stored else 'database'
        return self._result(result, source, updated_at, warning)


def _ddl_target(database, name, object_type, sql, deleted):
    if not name and sql:
        try:
            from sqlglot import exp, parse_one
            statement = parse_one(sql, read=database)
            target = statement.this if isinstance(statement, (exp.Create, exp.Drop, exp.Alter)) else None
            if isinstance(target, exp.Schema):
                target = target.this
            if isinstance(target, exp.Table):
                name = target.name
                object_type = str(statement.args.get('kind') or 'TABLE').upper()
                deleted = isinstance(statement, exp.Drop)
        except Exception:
            logger.info('无法从 DDL 解析数据工坊对象: %s', database)
    return name, object_type, deleted


def refresh_after_ddl(database, name=None, object_type='TABLE', old_name=None, sql=None, deleted=False):
    """A successful write stays successful even when the metadata refresh fails."""
    warnings = []
    name, object_type, deleted = _ddl_target(database, name, object_type, sql, deleted)
    try:
        result = MetadataCache().list_objects(database, refresh=True)
        warning = result['_metadata_cache'].get('warning')
        if warning:
            warnings.append(warning)
    except Exception:
        logger.exception('DDL 已执行，但数据库工作台缓存刷新失败: %s', database)
        warnings.append('DDL 已执行，但共享元数据刷新失败；请点击刷新重试')
    try:
        if name and str(object_type or '').upper() in {'TABLE', 'BASE TABLE', 'VIEW'}:
            from models.database_workbench.ai_sql_index import AiSqlSchemaIndex
            source = DatabaseWorkbenchService()
            if not AiSqlSchemaIndex(source.ai_sql_schema).refresh_object(database, name, old_name):
                warnings.append('SQL AI 索引未就绪或正在刷新；请刷新 AI SQL 元数据')
            if not deleted:
                refreshed = MetadataCache(source).get_object(
                    database, name, object_type, True, refresh_index=False,
                )
                warning = refreshed.get('_metadata_cache', {}).get('warning')
                if warning:
                    warnings.append(warning)
        elif name and str(object_type or '').upper() in {'PROCEDURE', 'FUNCTION'} and not deleted:
            refreshed = MetadataCache().get_object(database, name, object_type, True)
            warning = refreshed.get('_metadata_cache', {}).get('warning')
            if warning:
                warnings.append(warning)
        elif not name:
            # Unknown DDL targets cannot safely update a table-level index.
            warnings.append('未能识别 DDL 对象；SQL AI 索引未更新')
    except Exception:
        logger.exception('DDL 已执行，但 AI SQL schema 索引更新失败: %s', database)
        warnings.append('AI SQL 索引失效标记失败；请手动刷新 AI SQL 元数据')
    return '；'.join(warnings) or None


_warmup_thread = None
_warmup_stop = threading.Event()


def start_metadata_warmup():
    global _warmup_thread
    if _warmup_thread and _warmup_thread.is_alive():
        return
    _warmup_stop.clear()
    started = time.time()

    def warmup():
        for database in ('mysql',):
            if _warmup_stop.is_set():
                break
            try:
                cache = MetadataCache(stop_event=_warmup_stop)
                _, stored = cache._refresh(database, startup_since=started)
                if not stored:
                    logger.warning('数据库工作台元数据未写入 Redis: %s', database)
                    continue
                logger.info('数据库工作台元数据预加载完成: %s', database)
            except Exception:
                logger.exception('数据库工作台元数据预加载未完成: %s；保留原缓存', database)

    _warmup_thread = threading.Thread(target=warmup, name='database-metadata-warmup', daemon=True)
    _warmup_thread.start()


def stop_metadata_warmup():
    _warmup_stop.set()
    if _warmup_thread:
        _warmup_thread.join(timeout=2)
