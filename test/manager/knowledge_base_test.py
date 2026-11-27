import hashlib
import io
import unittest
from datetime import date, datetime, time, timedelta
from unittest.mock import ANY, patch
from zipfile import ZipFile

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select

from models.files.entities import StoredFile
from models.chat.rag_index import invalidate_rag_index
from models.knowledge_base.entities import KnowledgeItem, KnowledgeQuery, KnowledgeSearchDaily, KnowledgeAttachment, KnowledgeSearchHistory
from models.knowledge_base.service import KnowledgeBaseService
from models.manager.entities import User
from models.wichat.abao import ABAO_USERNAME
from models.wichat.entities import ChatMember, ChatMessage
from test.storage.support import isolated_storage
from views.knowledge_base_view import router


class FakeChroma:
    def __init__(self):
        self.documents = {}
        self.query_limits = []
        self.vector_results = None

    def add_documents(self, documents, ids, metadatas):
        self.documents.update(zip(ids, zip(documents, metadatas)))

    def get_documents_by_metadata(self, where):
        return {'ids': [key for key, (_, metadata) in self.documents.items() if all(metadata.get(k) == v for k, v in where.items())]}

    def get_documents_by_ids(self, ids):
        return {'ids': [chunk_id for chunk_id in ids if chunk_id in self.documents]}

    def delete_documents_by_ids(self, ids):
        for key in ids:
            self.documents.pop(key, None)

    def get_document_count(self):
        return len(self.documents)

    def get_all_documents(self):
        rows = list(self.documents.items())
        return {'ids': [key for key, _ in rows],
                'documents': [document for _, (document, _) in rows],
                'metadatas': [metadata for _, (_, metadata) in rows]}

    embedding_token_limit = 480

    def count_embedding_tokens(self, text):
        return len(text)

    def query_documents(self, queries, count):
        self.query_limits.append(count)
        rows = list(self.documents.items())
        if self.vector_results is not None:
            rows = [row for row in rows if row[0] in self.vector_results]
        rows = rows[:count]
        return {'ids': [[key for key, _ in rows]],
                'documents': [[document for _, (document, _) in rows]],
                'metadatas': [[metadata for _, (_, metadata) in rows]],
                'distances': [[float(index) for index, _ in enumerate(rows)]]}


class FakeFiles:
    def __init__(self):
        self.saved = {}

    def save_bytes(self, data, name, media, **kwargs):
        file_id = f'{len(self.saved)+1:032x}'
        self.saved[file_id] = (bytes(data), name, media)
        return {'file_id': file_id}

    def get_file(self, file_id):
        row = self.saved.get(file_id)
        return {'original_name': row[1], 'media_type': row[2]} if row else None

    def read_bytes(self, file_id):
        return self.saved[file_id][0]

    def delete_file(self, file_id, username=None, is_admin=False, expected_source=None):
        return self.saved.pop(file_id, None) is not None


class KnowledgeBaseTest(unittest.TestCase):
    def setUp(self):
        self.database, _ = self.enterContext(isolated_storage())
        invalidate_rag_index()
        self.files = FakeFiles()
        self.chromas = {}
        self.service = KnowledgeBaseService(self.database, self.files,
            lambda name: self.chromas.setdefault(name, FakeChroma()))

    def test_oversized_excel_returns_upload_error_without_saving(self):
        output = io.BytesIO()
        with ZipFile(output, 'w') as archive:
            archive.writestr('xl/worksheets/sheet1.xml',
                '<worksheet><dimension ref="A1:A20001"/></worksheet>')
        app = FastAPI()
        app.include_router(router)
        user = {'username': 'alice', 'status': 'approved', 'allowed_menus': []}
        with patch('views.knowledge_base_view.approved_manager_user', return_value=user), \
             patch('views.knowledge_base_view.KnowledgeBaseService', return_value=self.service), \
             patch('models.knowledge_base.service.wake_worker') as wake:
            response = TestClient(app).post('/jxai/apijson/manager/knowledge/file',
                data={'title': '台账', 'category': 'other'},
                files={'file': ('台账.xlsx', output.getvalue(), 'application/octet-stream')})
        self.assertEqual(response.status_code, 400)
        self.assertIn('2000', response.json()['error'])
        self.assertFalse(response.json()['success'])
        self.assertEqual(self.files.saved, {})
        self.assertEqual(self.service.lists('alice', 'mine'), [])
        wake.assert_not_called()

    def test_legacy_word_upload_is_rejected_before_saving_or_queueing(self):
        app = FastAPI()
        app.include_router(router)
        with patch('views.knowledge_base_view.approved_manager_user', return_value={'username': 'alice'}), \
                patch('views.knowledge_base_view.KnowledgeBaseService', return_value=self.service), \
                patch('models.knowledge_base.service.wake_worker') as wake:
            response = TestClient(app).post('/jxai/apijson/manager/knowledge/file',
                data={'title': '旧文档'}, files={'file': ('手册.DOC', b'legacy', 'application/msword')})
        self.assertEqual(response.status_code, 400)
        self.assertIn('另存为 .docx', response.json()['error'])
        self.assertEqual(self.files.saved, {})
        self.assertEqual(self.service.lists('alice', 'mine'), [])
        wake.assert_not_called()

    def test_archive_upload_endpoint_accepts_and_saves_compressed_attachment(self):
        app = FastAPI()
        app.include_router(router)
        user = {'username': 'alice', 'status': 'approved', 'allowed_menus': []}
        with patch('views.knowledge_base_view.approved_manager_user', return_value=user), \
             patch('views.knowledge_base_view.KnowledgeBaseService', return_value=self.service), \
             patch('models.knowledge_base.service.wake_worker'):
            response = TestClient(app).post('/jxai/apijson/manager/knowledge/file',
                data={'title': '压缩包', 'category': 'other'},
                files={'files': ('bundle.zip', b'PK\x03\x04archive-content', 'application/zip')})

        self.assertEqual(response.status_code, 201)
        self.assertTrue(response.json()['success'])
        self.assertEqual(len(self.files.saved), 1)

    def test_manual_body_accepts_fifty_thousand_and_rejects_one_more(self):
        with patch('models.knowledge_base.service.wake_worker'):
            self.service.create_text('alice', '正文边界', '文' * 50000)
            with self.assertRaises(ValueError):
                self.service.create_text('alice', '正文超限', '文' * 50001)
            with self.assertRaises(ValueError):
                self.service.create_entry('alice', '正文超限', '文' * 50001, [])

    def test_archive_attachment_is_saved_without_indexing_its_contents(self):
        archive = b'PK\x03\x04archive-inner-text'
        with patch('models.knowledge_base.service.wake_worker'):
            item = self.service.create_entry('alice', '压缩包知识', '', [
                ('data.zip', 'application/zip', archive)])
        self.assertEqual(len(self.files.saved), 1)

        self.service.process_next()

        detail = self.service.detail('alice', item['id'])
        self.assertEqual(detail['status'], 'saved')
        self.assertIn('向量索引', detail['error'])
        self.assertEqual(detail['content'], '')
        self.assertFalse(any(db.documents for db in self.chromas.values()))

    def test_archive_is_skipped_while_body_is_indexed(self):
        archive = b'PK\x03\x04archive-inner-text'
        with patch('models.knowledge_base.service.wake_worker'):
            item = self.service.create_entry('alice', '正文和压缩包', '可检索正文', [
                ('data.zip', 'application/zip', archive)])

        with patch('models.knowledge_base.service.extract_chat_text', side_effect=AssertionError('archive was parsed')):
            self.service.process_next()

        db = self.chromas[item['collection_name']]
        indexed = [document for document, _ in db.documents.values()]
        self.assertEqual(self.service.detail('alice', item['id'])['status'], 'ready')
        self.assertTrue(any('可检索正文' in document for document in indexed))
        self.assertFalse(any('archive-inner-text' in document for document in indexed))

    def test_attachment_total_accepts_one_hundred_mib_and_rejects_one_more(self):
        data = b'x' * (50 * 1024 * 1024)
        attachments = [('a.bin', 'application/octet-stream', data),
                       ('b.bin', 'application/octet-stream', data)]
        with patch('models.knowledge_base.service.wake_worker'):
            self.service.create_entry('alice', '附件边界', '', attachments)
        self.assertEqual(len(self.files.saved), 2)
        with self.assertRaisesRegex(ValueError, '100 MiB'):
            self.service.create_entry('alice', '附件超限', '',
                attachments + [('c.bin', 'application/octet-stream', b'x')])
        self.assertEqual(len(self.files.saved), 2)

    def test_worker_limit_rejects_entire_item_even_with_valid_body(self):
        with patch('models.knowledge_base.service.wake_worker'):
            item = self.service.create_entry('alice', '知识', '正文',
                [('a.txt', 'text/plain', b'hello')], 'other')
        with patch.dict('os.environ', {'VECTOR_IMPORT_MAX_TEXT_CHARS': '10'}), \
             patch('models.knowledge_base.service.extract_chat_text', return_value='x' * 11):
            self.service.process_next()
        detail = self.service.detail('alice', item['id'])
        self.assertEqual(detail['status'], 'failed')
        self.assertIn('上限', detail['error'])
        self.assertFalse(any(db.documents for db in self.chromas.values()))

    def test_worker_rejects_final_chunks_without_writing(self):
        with patch('models.knowledge_base.service.wake_worker'):
            item = self.service.create_text('alice', '知识', '正文' * 1000, 'other')
        with patch.dict('os.environ', {'VECTOR_IMPORT_MAX_CHUNKS': '1'}):
            self.service.process_next()
        detail = self.service.detail('alice', item['id'])
        self.assertEqual(detail['status'], 'failed')
        self.assertIn('分块', detail['error'])
        self.assertFalse(any(db.documents for db in self.chromas.values()))

    def test_author_edit_and_delete_keep_index_and_attachments_consistent(self):
        with patch('models.knowledge_base.service.wake_worker'):
            item = self.service.create_entry('alice', '旧标题', '旧正文', [('a.txt', 'text/plain', b'attachment')], 'code')
            self.service.process_next()
            file_id = item['file_id']
            with self.assertRaises(PermissionError):
                self.service.edit('bob', item['id'], '新标题', '新正文', 'business')
            with self.assertRaises(PermissionError):
                self.service.remove('bob', item['id'])
            self.service.edit('alice', item['id'], '新标题', '新正文', 'business')
            self.assertEqual(self.service.detail('alice', item['id'])['content'], '新正文')
            self.assertIn(file_id, self.files.saved)
            self.assertEqual(self.chromas[item['collection_name']].get_document_count(), 0)
            self.assertFalse(self.service.search('旧正文', category='code'))
            self.assertEqual(self.service.search('新正文', category='business')[0]['id'], item['id'])
            self.service.remove('alice', item['id'])
            self.assertNotIn(file_id, self.files.saved)
            self.assertEqual(self.service.lists('alice', 'mine'), [])
            self.assertFalse(self.service.search('新正文'))

    def test_replace_failure_hides_old_chunks_and_revoke_precedes_cleanup(self):
        from models.rag.publication import process_knowledge_cleanup
        from models.rag.scope import is_published_knowledge_chunk, published_knowledge_ids

        with patch('models.knowledge_base.service.wake_worker'):
            item = self.service.create_text('alice', '旧标题', '旧正文', 'code')
            self.assertTrue(self.service.process_next())
            name, item_id = item['collection_name'], item['id']
            chroma = self.chromas[name]

            def visible():
                published = published_knowledge_ids(self.database, [name])[name]
                return [doc for key, (doc, metadata) in chroma.documents.items()
                        if is_published_knowledge_chunk(key, metadata, published)]

            self.assertEqual(visible(), ['旧正文'])
            with patch.object(chroma, 'get_documents_by_ids', return_value={'ids': []}):
                with self.assertRaisesRegex(RuntimeError, '批次校验失败'):
                    self.service.edit('alice', item_id, '新标题', '失败的新正文', 'code')
            self.assertEqual(visible(), [])
            self.service.edit('alice', item_id, '新标题', '新正文', 'code')
            self.assertEqual(visible(), ['新正文'])
            self.assertEqual(len(chroma.documents), 1)
            self.service.remove('alice', item_id)
            self.assertEqual(visible(), [])
            self.assertEqual(len(chroma.documents), 1)
            self.assertTrue(process_knowledge_cleanup(self.database, self.service.chroma_getter))
            self.assertEqual(len(chroma.documents), 0)

    def test_stale_worker_cannot_restore_edited_or_deleted_index(self):
        with patch('models.knowledge_base.service.wake_worker'):
            edited = self.service.create_text('alice', '旧', '旧正文', 'code')
            old_claim = self.service.claim_next()
            self.service.edit('alice', edited['id'], '新', '新正文', 'business')
            with patch.object(self.service, 'claim_next', return_value=old_claim):
                self.service.process_next()
            self.assertEqual(self.chromas[edited['collection_name']].get_document_count(), 0)
            deleted = self.service.create_text('alice', '待删除', '旧数据', 'code')
            old_claim = self.service.claim_next()
            self.service.remove('alice', deleted['id'])
            with patch.object(self.service, 'claim_next', return_value=old_claim):
                self.service.process_next()
            self.assertEqual(self.chromas[deleted['collection_name']].get_document_count(), 0)

    def test_edit_and_delete_http_require_author(self):
        with patch('models.knowledge_base.service.wake_worker'):
            item = self.service.create_text('alice', '标题', '正文', 'code')
        app = FastAPI()
        app.include_router(router)
        with patch('views.knowledge_base_view.approved_manager_user', return_value={'username': 'bob'}), \
             patch('views.knowledge_base_view.KnowledgeBaseService', return_value=self.service):
            client = TestClient(app)
            url = f"/jxai/apijson/manager/knowledge/{item['id']}"
            self.assertEqual(client.post(url + '/edit', json={'title': '新', 'content': '新', 'category': 'code'}).status_code, 403)
            self.assertEqual(client.post(url + '/delete', json={}).status_code, 403)

    def test_categories_use_separate_collections_and_search_scope(self):
        with patch('models.knowledge_base.service.wake_worker'):
            code = self.service.create_text('alice', '接口约定', '接口返回规范', category='code')
            business = self.service.create_text('bob', '业务方案', '方案验收规范', category='business')
        self.service.process_next()
        self.service.process_next()
        self.assertNotEqual(code['collection_name'], business['collection_name'])
        self.assertEqual(self.chromas[code['collection_name']].get_document_count(), 1)
        self.assertEqual(self.chromas[business['collection_name']].get_document_count(), 1)
        self.assertEqual([item['id'] for item in self.service.search('规范', category='code')], [code['id']])
        self.assertEqual({item['id'] for item in self.service.search('规范')}, {code['id'], business['id']})
        with self.assertRaises(ValueError):
            self.service.create_text('alice', '未分类', '内容', category='unknown')
        with self.assertRaises(ValueError):
            self.service.search('规范', category='unknown')

    def test_search_paginates_ten_results_without_recounting_the_query(self):
        with patch('models.knowledge_base.service.wake_worker'):
            for index in range(25):
                self.service.create_text('alice', f'团队检索 {index}', '共同检索词与内容', 'code')
        while self.service.process_next():
            pass

        first, first_more = self.service.search_page('共同检索词', username='bob')
        second, second_more = self.service.search_page('共同检索词', username='bob', offset=10)
        third, third_more = self.service.search_page('共同检索词', username='bob', offset=20)

        self.assertEqual((len(first), len(second), len(third)), (10, 10, 5))
        self.assertEqual((first_more, second_more, third_more), (True, True, False))
        self.assertEqual(len({item['id'] for item in first + second + third}), 25)
        self.assertEqual(self.chromas['jxai_kb_code'].query_limits[-3:], [11, 21, 25])
        with self.database.transaction() as session:
            self.assertEqual(session.get(KnowledgeQuery, '共同检索词').count, 1)
            self.assertEqual(session.get(KnowledgeSearchDaily, date.today()).count, 1)

    def test_search_prefers_bm25_title_hits_over_semantic_only_hits(self):
        title_match = self.service.create_text('alice', '故障处理规范', '标题外的正文')
        semantic_match = self.service.create_text('alice', '其他资料', '相关正文')
        chroma = self.service.chroma_getter('jxai_kb_other')
        self.assertTrue(self.service.process_next())
        self.assertTrue(self.service.process_next())
        chroma.vector_results = [f"kb-{semantic_match['id']}-0"]

        results = self.service.search('故障处理', category='other')

        self.assertEqual([item['id'] for item in results[:2]], [title_match['id'], semantic_match['id']])

    def test_search_uses_bm25_content_when_vector_channel_misses(self):
        item = self.service.create_text('alice', '无关标题', '稀有词条用于精确召回')
        chroma = self.service.chroma_getter('jxai_kb_other')
        chroma.add_documents(['稀有词条用于精确召回'], ['keyword-hit'], [{'item_id': item['id']}])
        chroma.vector_results = []

        results = self.service.search('稀有词条', category='other')

        self.assertEqual([result['id'] for result in results], [item['id']])

    def test_knowledge_chroma_documents_include_title_metadata(self):
        with patch('models.knowledge_base.service.wake_worker'):
            item = self.service.create_text('alice', '标题元数据', '可检索正文', 'other')

        self.service.process_next()

        documents = self.chromas[item['collection_name']].get_all_documents()
        self.assertTrue(documents['metadatas'])
        self.assertTrue(all(metadata['title'] == '标题元数据' for metadata in documents['metadatas']))

    def test_search_breaks_equal_relevance_scores_by_heat(self):
        with patch('models.knowledge_base.service.wake_worker'):
            cooler = self.service.create_text('alice', '相同标题 故障处理', '同一正文')
            hotter = self.service.create_text('alice', '相同标题 故障处理', '同一正文')
        with self.database.transaction() as session:
            session.get(KnowledgeItem, cooler['id']).heat = 2
            session.get(KnowledgeItem, hotter['id']).heat = 8

        results = self.service.search('故障处理', category='other')

        self.assertEqual([item['id'] for item in results], [hotter['id'], cooler['id']])

    def test_knowledge_home_limits_hot_items_to_twelve(self):
        app = FastAPI()
        app.include_router(router)
        with patch('views.knowledge_base_view.approved_manager_user', return_value={'username': 'bob'}), \
             patch('views.knowledge_base_view.KnowledgeBaseService', return_value=self.service), \
             patch.object(self.service, 'lists', wraps=self.service.lists) as lists:
            response = TestClient(app).post('/jxai/apijson/manager/knowledge/home', json={})

        self.assertEqual(response.status_code, 200)
        lists.assert_called_once_with('bob', 'hot', 12)

    def test_hot_list_fills_remaining_slots_with_zero_heat_items_by_title(self):
        with patch('models.knowledge_base.service.wake_worker'):
            hottest = self.service.create_text('alice', '高热度', '内容', 'code')
            lower = self.service.create_text('alice', '次高热度', '内容', 'code')
            for title in ('零热度 C', '零热度 A', '零热度 B'):
                self.service.create_text('alice', title, '内容', 'code')
        with self.database.transaction() as session:
            session.get(KnowledgeItem, hottest['id']).heat = 9
            session.get(KnowledgeItem, lower['id']).heat = 3

        items = self.service.lists('bob', 'hot', 4)

        self.assertEqual([item['title'] for item in items], ['高热度', '次高热度', '零热度 A', '零热度 B'])

    def test_contributor_list_filters_author_and_keeps_viewer_likes(self):
        first = self.service.create_text('alice', 'Alice knowledge', 'Alice body', 'code')
        self.service.create_text('bob', 'Bob knowledge', 'Bob body', 'code')
        self.service.like('bob', first['id'])
        items = self.service.lists('bob', 'contributor', author='alice')
        self.assertEqual([item['id'] for item in items], [first['id']])
        self.assertTrue(items[0]['liked'])
        self.assertEqual(self.service.lists('bob', 'contributor', author='nobody'), [])
        for author in [None, '', '   ', 42]:
            with self.assertRaises(ValueError):
                self.service.lists('bob', 'contributor', author=author)

    def test_contributor_list_api_auth_and_complete_list(self):
        with patch('models.knowledge_base.service.wake_worker'):
            for index in range(31):
                self.service.create_text('alice', f'Knowledge {index}', f'Body {index}', 'code')
        app = FastAPI()
        app.include_router(router)
        client = TestClient(app)
        with patch('views.knowledge_base_view.approved_manager_user', return_value={'username': 'bob'}), \
             patch('views.knowledge_base_view.KnowledgeBaseService', return_value=self.service):
            response = client.post('/jxai/apijson/manager/knowledge/list',
                                   json={'scope': 'contributor', 'author': 'alice'})
            self.assertEqual(response.status_code, 200)
            self.assertEqual(len(response.json()['items']), 31)
            self.assertTrue(all(item['created_by'] == 'alice' for item in response.json()['items']))
            self.assertEqual(client.post('/jxai/apijson/manager/knowledge/list',
                json={'scope': 'contributor'}).status_code, 400)
            self.assertEqual(client.post('/jxai/apijson/manager/knowledge/list',
                json={'scope': 'mine', 'author': 'alice'}).json()['items'], [])
        with patch('views.knowledge_base_view.approved_manager_user', return_value=None):
            self.assertEqual(client.post('/jxai/apijson/manager/knowledge/list',
                json={'scope': 'contributor', 'author': 'alice'}).status_code, 403)

    def test_mine_list_api_accepts_multiple_items(self):
        with patch('models.knowledge_base.service.wake_worker'):
            for index in range(3):
                self.service.create_text('alice', f'My knowledge {index}', f'My body {index}', 'code')
        app = FastAPI()
        app.include_router(router)
        client = TestClient(app)
        with patch('views.knowledge_base_view.approved_manager_user', return_value={'username': 'alice'}), \
             patch('views.knowledge_base_view.KnowledgeBaseService', return_value=self.service):
            response = client.post('/jxai/apijson/manager/knowledge/list', json={'scope': 'mine'})

        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()['items']), 3)
        self.assertEqual(response.json()['total'], 3)

    def test_text_search_views_likes_and_leaderboard(self):
        with self.database.transaction() as session:
            session.add(User(username='alice', password_hash='unused', full_name='Alice Example',
                             status='approved', is_admin=0, avatar_mode='preset',
                             avatar_preset='portrait_01'))
        with patch('models.knowledge_base.service.wake_worker'):
            item = self.service.create_text('alice', '部署流程', '先备份，再检查版本。')
        self.assertEqual(item['status'], 'queued')
        self.assertTrue(self.service.process_next())
        self.assertEqual(self.service.lists('alice', 'mine')[0]['status'], 'ready')
        self.assertEqual(self.service.detail('alice', item['id'])['view_count'], 1)
        self.assertEqual(self.service.leaderboard()[0]['knowledge_count'], 1)
        self.assertEqual(self.service.leaderboard()[0]['retrieved_count'], 0)
        self.assertEqual(self.service.leaderboard()[0]['like_count'], 0)
        self.assertEqual(self.service.leaderboard()[0]['points'], 1.0)
        matches = self.service.search('部署')
        self.assertEqual(matches[0]['id'], item['id'])
        self.assertEqual(self.service.leaderboard()[0]['retrieved_count'], 1)
        self.assertEqual(self.service.leaderboard()[0]['points'], 1.0)
        self.assertEqual(self.service.detail('bob', item['id'])['view_count'], 2)
        self.assertEqual(self.service.leaderboard()[0]['points'], 2.0)
        self.assertTrue(self.service.like('bob', item['id']))
        leader = self.service.leaderboard()[0]
        self.assertEqual((leader['username'], leader['full_name'], leader['avatar_preset'], leader['points']),
                         ('alice', 'Alice Example', 'portrait_01', 4.0))
        self.assertEqual(leader['knowledge_count'], 1)
        self.assertEqual((leader['retrieved_count'], leader['like_count']), (1, 1))
        self.assertEqual(self.service.lists('bob', 'liked')[0]['id'], item['id'])
        self.assertFalse(self.service.like('bob', item['id']))
        leader = self.service.leaderboard()[0]
        self.assertEqual((leader['points'], leader['retrieved_count'], leader['like_count']), (2.0, 1, 0))
        self.assertEqual(self.service.popular_queries(), ['部署'])

    def test_leaderboard_excludes_abao_and_sorts_ties_by_account(self):
        with self.database.transaction() as session:
            session.add_all([User(username=f'user{i:02}', password_hash='unused', status='approved') for i in range(25)])
            session.add(User(username='pending', password_hash='unused', status='pending'))
            session.add(User(username=ABAO_USERNAME, password_hash='unused', status='approved'))
        with patch('models.knowledge_base.service.wake_worker'):
            self.service.create_text(ABAO_USERNAME, 'A宝的知识', '正文')
            self.service.create_text('user05', '知识', '正文')
            self.service.create_text('user03', '知识', '正文')
        leaders = self.service.leaderboard()
        self.assertNotIn(ABAO_USERNAME, [row['username'] for row in leaders])
        self.assertEqual(len(leaders), 26)
        self.assertEqual([row['username'] for row in leaders[:2]], ['user03', 'user05'])
        self.assertEqual([row['knowledge_count'] for row in leaders[:2]], [1, 1])
        self.assertEqual([row['retrieved_count'] for row in leaders[:2]], [0, 0])
        self.assertEqual([row['like_count'] for row in leaders[:2]], [0, 0])
        self.assertEqual(leaders[2]['username'], 'pending')
        self.assertTrue(all(row['knowledge_count'] == 0 for row in leaders[2:]))
        self.assertTrue(all(row['points'] == 0 for row in leaders[2:]))
        self.assertEqual([row['username'] for row in leaders[2:]], sorted(row['username'] for row in leaders[2:]))

    def test_author_cannot_like_own_knowledge(self):
        with patch('models.knowledge_base.service.wake_worker'):
            item = self.service.create_text('alice', '自己的知识', '正文')
        with self.assertRaisesRegex(ValueError, '不能给自己'):
            self.service.like('alice', item['id'])
        detail = self.service.detail('alice', item['id'])
        self.assertEqual((detail['like_count'], detail['heat']), (0, 0))
        self.assertTrue(self.service.like('bob', item['id']))
        app = FastAPI()
        app.include_router(router)
        with patch('views.knowledge_base_view.approved_manager_user', return_value={'username': 'alice'}), \
             patch('views.knowledge_base_view.KnowledgeBaseService', return_value=self.service):
            response = TestClient(app).post(f"/jxai/apijson/manager/knowledge/{item['id']}/like", json={})
        self.assertEqual(response.status_code, 400)
        self.assertIn('不能给自己', response.json()['error'])

    def test_inline_file_uses_shared_preview_after_membership_check(self):
        with patch('models.knowledge_base.service.wake_worker'):
            item = self.service.create_file('alice', '代码文件', 'sample.py', 'text/plain', b'print(1)')
        app = FastAPI()
        app.include_router(router)
        client = TestClient(app)
        from fastapi.responses import Response
        with patch('views.knowledge_base_view.approved_manager_user', return_value={'username': 'bob'}), \
             patch('views.knowledge_base_view.KnowledgeBaseService', return_value=self.service), \
             patch.object(self.files, 'file_path', create=True, return_value='resolved-path'), \
             patch('views.knowledge_base_view.file_preview_response', return_value=Response('preview')) as preview:
            url = f"/jxai/apijson/manager/knowledge/{item['id']}/file"
            self.assertEqual(client.get(url + '?inline=true').text, 'preview')
            self.assertEqual(preview.call_args.args[1:3], ('sample.py', 'resolved-path'))
            self.assertEqual(client.get(url + '?inline=true&file_id=unrelated').status_code, 400)
            self.assertEqual(preview.call_count, 1)
            self.assertEqual(client.get(url).content, b'print(1)')

    def test_list_and_search_include_account_like_state(self):
        with patch('models.knowledge_base.service.wake_worker'):
            item = self.service.create_text('alice', '点赞测试', '可检索正文', category='code')
        self.service.like('bob', item['id'])
        self.assertTrue(self.service.lists('bob', 'hot')[0]['liked'])
        self.assertFalse(self.service.lists('alice', 'hot')[0]['liked'])
        self.assertTrue(self.service.search('点赞测试', username='bob')[0]['liked'])
        self.assertFalse(self.service.search('点赞测试', username='alice')[0]['liked'])
        self.service.like('bob', item['id'])
        self.assertFalse(self.service.search('点赞测试', username='bob')[0]['liked'])

    def test_statistics_summarize_publishers_searches_categories_and_last_seven_days(self):
        with patch('models.knowledge_base.service.wake_worker'):
            self.service.create_text('alice', '代码规范', '代码内容', 'code')
            self.service.create_text('alice', '代码示例', '更多代码内容', 'code')
            self.service.create_text('bob', '业务流程', '业务内容', 'business')
        with self.database.transaction() as session:
            session.add_all([KnowledgeQuery(query='代码', count=4), KnowledgeQuery(query='流程', count=2)])

        statistics = self.service.statistics()

        self.assertEqual(statistics['published_count'], 3)
        self.assertEqual(statistics['contributor_count'], 2)
        self.assertEqual(statistics['category_count'], 2)
        self.assertEqual(statistics['search_count'], 6)
        self.assertEqual(len(statistics['daily']), 7)
        self.assertEqual(sum(day['count'] for day in statistics['daily']), 3)
        self.assertEqual({item['key']: item['count'] for item in statistics['categories'] if item['count']},
                         {'code': 2, 'business': 1})

    def test_daily_activity_and_search_counts_preserve_missing_days(self):
        today = date.today()
        with patch('models.knowledge_base.service.wake_worker'):
            self.service.create_text('alice', '旧知识', '正文', 'code')
            self.service.create_text('alice', '今日知识一', '正文', 'code')
            self.service.create_text('alice', '今日知识二', '正文', 'business')
        with self.database.transaction() as session:
            old = session.scalars(select(KnowledgeItem).where(KnowledgeItem.title == '旧知识')).one()
            old.created_at = datetime.combine(today - timedelta(days=1), time.min)
        daily = self.service.statistics()['daily']
        self.assertEqual((daily[-1]['contributor_count'], daily[-1]['category_count']), (1, 2))
        self.assertEqual((daily[-2]['contributor_count'], daily[-2]['category_count']), (1, 1))
        self.assertIsNone(daily[-1]['search_count'])
        self.service.search('不存在的内容', username='alice')
        self.service.search('不存在的内容', username='alice')
        self.service.clear_search_history('alice')
        daily = self.service.statistics()['daily']
        self.assertEqual(daily[-1]['search_count'], 2)
        self.assertIsNone(daily[-2]['search_count'])

    def test_file_returns_before_background_extraction(self):
        with patch('models.knowledge_base.service.wake_worker'):
            item = self.service.create_file('alice', '说明文件', 'readme.txt', 'text/plain', b'hello knowledge')
        self.assertEqual(item['status'], 'queued')
        self.assertIsNotNone(item['file_id'])
        with patch('models.knowledge_base.service.extract_chat_text', return_value='可检索的文字') as extract:
            self.service.process_next()
        extract.assert_called_once_with('readme.txt', b'hello knowledge', bounded=True, ocr_images=False, records_out=ANY)
        detail = self.service.detail('bob', item['id'])
        self.assertEqual(detail['status'], 'ready')
        self.assertIn('可检索的文字', detail['content'])

    def test_document_images_are_not_ocrd_during_knowledge_ingestion(self):
        import io
        from docx import Document
        from PIL import Image

        image = io.BytesIO()
        Image.new('RGB', (8, 8), 'white').save(image, format='PNG')
        document = Document()
        document.add_paragraph('可检索的正文')
        document.add_picture(io.BytesIO(image.getvalue()))
        payload = io.BytesIO()
        document.save(payload)
        with patch('models.knowledge_base.service.wake_worker'):
            item = self.service.create_file('alice', '混排文档', 'mixed.docx',
                                            'application/octet-stream', payload.getvalue())
        with patch('models.document_import.formats._ocr_image', side_effect=AssertionError('OCR called')):
            self.service.process_next()
        detail = self.service.detail('bob', item['id'])
        self.assertEqual(detail['status'], 'ready')
        self.assertIn('可检索的正文', detail['content'])
        self.assertNotIn('图片 OCR', detail['content'])

    def test_knowledge_image_ocr_option_is_saved_for_worker(self):
        with patch('models.knowledge_base.service.wake_worker'):
            item = self.service.create_entry('alice', '图片知识', '',
                [('image.png', 'image/png', b'image')], ocr_images=True)
        with patch('models.document_import.service.recognize_image', return_value={'text': '图片中的文字'}) as ocr:
            self.service.process_next()
        ocr.assert_called_once()
        detail = self.service.detail('alice', item['id'])
        self.assertEqual(detail['status'], 'ready')
        self.assertIn('图片中的文字', detail['content'])

    def test_text_and_multiple_attachments_share_one_item(self):
        with patch('models.knowledge_base.service.wake_worker'):
            item = self.service.create_entry('alice', '联合知识', '正文内容', [
                ('a.txt', 'text/plain', b'file-a'), ('b.png', 'image/png', b'file-b')], 'sharing')
        self.assertEqual(item['category'], 'sharing')
        self.assertEqual(item['status'], 'queued')
        with patch('models.knowledge_base.service.extract_chat_text', side_effect=['附件一', '附件二']):
            self.service.process_next()
        detail = self.service.detail('bob', item['id'])
        self.assertEqual(detail['content'], '正文内容\n\n附件一\n\n附件二')
        self.assertEqual([file['name'] for file in detail['attachments']], ['a.txt', 'b.png'])
        self.assertEqual(self.service.file(item['id'], detail['attachments'][1]['file_id']), detail['attachments'][1]['file_id'])
        with self.assertRaises(ValueError):
            self.service.file(item['id'], 'missing')

    def test_find_duplicates_matches_exact_content_and_attachment_hash(self):
        with patch('models.knowledge_base.service.wake_worker'):
            item = self.service.create_entry('alice', '已有知识', '完全相同的正文', [
                ('old.txt', 'text/plain', b'shared bytes')], 'sharing')
        digest = hashlib.sha256(b'shared bytes').hexdigest()
        with self.database.transaction() as session:
            session.add(StoredFile(file_id=item['file_id'], storage_key=digest, original_name='old.txt',
                media_type='text/plain', size_bytes=12, sha256=digest, created_by='alice', source='knowledge'))

        duplicates = self.service.find_duplicates('完全相同的正文', [('new.txt', 'text/plain', b'shared bytes')])
        different = self.service.find_duplicates('完全相同的正文！', [('new.txt', 'text/plain', b'different bytes')])

        self.assertEqual(duplicates, {'content': ['已有知识'], 'files': [
            {'filename': 'new.txt', 'titles': ['已有知识']} ]})
        self.assertEqual(different, {'content': [], 'files': []})

    def test_text_remains_searchable_when_attachment_cannot_be_parsed(self):
        with patch('models.knowledge_base.service.wake_worker'):
            item = self.service.create_entry('alice', '正文知识', '可检索正文',
                [('file.bin', 'application/octet-stream', b'binary')], 'other')
        with patch('models.knowledge_base.service.extract_chat_text', side_effect=ValueError('不支持解析')):
            self.service.process_next()
        detail = self.service.detail('bob', item['id'])
        self.assertEqual(detail['status'], 'ready')
        self.assertEqual(detail['content'], '可检索正文')
        self.assertEqual(self.service.search('可检索正文', category='other')[0]['id'], item['id'])

    def test_old_collection_remains_in_all_category_search(self):
        with self.database.transaction() as session:
            session.add(KnowledgeItem(id='old', title='旧规范', kind='text', content='旧规范正文',
                collection_name='jxai_kb_operations', created_by='alice', status='ready'))
        self.assertEqual(self.service.search('旧规范')[0]['id'], 'old')
        self.assertEqual(self.service.search('旧规范', category='other'), [])

    def test_failed_extraction_keeps_the_original_file(self):
        with patch('models.knowledge_base.service.wake_worker'):
            item = self.service.create_file('alice', '无法解析的文件', 'file.bin',
                'application/octet-stream', b'original bytes')
        with patch('models.knowledge_base.service.extract_chat_text', side_effect=ValueError('不支持解析')):
            self.service.process_next()
        saved = self.service.lists('alice', 'mine')[0]
        self.assertEqual(saved['status'], 'failed')
        self.assertEqual(saved['file_id'], item['file_id'])
        self.assertEqual(self.files.read_bytes(item['file_id']), b'original bytes')

    def test_only_sender_can_publish_wichat_message(self):
        with self.database.transaction() as session:
            session.add_all([
                ChatMember(conversation_id='room', username='alice', joined_after=0),
                ChatMember(conversation_id='room', username='bob', joined_after=0),
                ChatMessage(id=7, conversation_id='room', sender='alice', client_id='message-7',
                            body='经验记录', kind='normal'),
            ])
        with self.assertRaises(PermissionError):
            self.service.publish_message('bob', 'room', 7)
        with patch('models.knowledge_base.service.wake_worker'):
            item = self.service.publish_message('alice', 'room', 7)
            repeat = self.service.publish_message('alice', 'room', 7)
        self.assertEqual(item['id'], repeat['id'])
        self.assertEqual(item['created_by'], 'alice')
        self.assertEqual(item['category'], 'discussion')

    def test_publish_multiple_wichat_messages_records_sender_and_each_message(self):
        with self.database.transaction() as session:
            session.add_all([
                User(username='alice', password_hash='unused', full_name='Alice Example', status='approved'),
                ChatMember(conversation_id='room', username='alice', joined_after=0),
                ChatMessage(id=21, conversation_id='room', sender='alice', client_id='message-21',
                            body='第一条经验', kind='normal'),
                ChatMessage(id=22, conversation_id='room', sender='alice', client_id='message-22',
                            body='第二条经验', kind='normal'),
            ])
        with patch('models.knowledge_base.service.wake_worker'):
            items = self.service.publish_messages('alice', 'room', [21, 22])
            repeat = self.service.publish_messages('alice', 'room', [21, 22])
        self.assertEqual(len(items), 2)
        self.assertEqual([item['id'] for item in items], [item['id'] for item in repeat])
        self.assertIn('发送人：Alice Example（alice）\n\n第一条经验', items[0]['preview'])
        self.assertIn('发送人：Alice Example（alice）\n\n第二条经验', items[1]['preview'])
        with self.database.transaction() as session:
            saved = session.scalars(select(KnowledgeItem).where(
                KnowledgeItem.source_message_id.in_([21, 22])).order_by(KnowledgeItem.source_message_id)).all()
        self.assertEqual([item.source_message_id for item in saved], [21, 22])
        self.assertEqual([item.created_by for item in saved], ['alice', 'alice'])

    def test_wichat_publish_endpoint_accepts_multiple_messages(self):
        with self.database.transaction() as session:
            session.add_all([
                User(username='alice', password_hash='unused', full_name='Alice Example', status='approved'),
                ChatMember(conversation_id='room', username='alice', joined_after=0),
                ChatMessage(id=31, conversation_id='room', sender='alice', client_id='message-31',
                            body='批量经验一', kind='normal'),
                ChatMessage(id=32, conversation_id='room', sender='alice', client_id='message-32',
                            body='批量经验二', kind='normal'),
            ])
        app = FastAPI()
        app.include_router(router)
        user = {'username': 'alice', 'status': 'approved', 'allowed_menus': []}
        with patch('views.knowledge_base_view.approved_manager_user', return_value=user), \
             patch('views.knowledge_base_view.KnowledgeBaseService', return_value=self.service), \
             patch('models.knowledge_base.service.wake_worker'):
            response = TestClient(app).post('/jxai/apijson/manager/knowledge/wichat',
                json={'conversation_id': 'room', 'message_ids': [31, 32]})
        body = response.json()
        self.assertTrue(body['success'])
        self.assertEqual(len(body['items']), 2)
        self.assertIsNone(body['item'])
        self.assertIn('发送人：Alice Example（alice）', body['items'][0]['preview'])
        self.assertIn('批量经验一', body['items'][0]['preview'])
        self.assertIn('批量经验二', body['items'][1]['preview'])

    def test_wichat_publish_endpoint_accepts_legacy_array_message_id(self):
        with self.database.transaction() as session:
            session.add_all([
                User(username='alice', password_hash='unused', full_name='Alice Example', status='approved'),
                ChatMember(conversation_id='room', username='alice', joined_after=0),
                ChatMessage(id=41, conversation_id='room', sender='alice', client_id='message-41',
                            body='旧前端批量一', kind='normal'),
                ChatMessage(id=42, conversation_id='room', sender='alice', client_id='message-42',
                            body='旧前端批量二', kind='normal'),
            ])
        app = FastAPI()
        app.include_router(router)
        user = {'username': 'alice', 'status': 'approved', 'allowed_menus': []}
        with patch('views.knowledge_base_view.approved_manager_user', return_value=user), \
             patch('views.knowledge_base_view.KnowledgeBaseService', return_value=self.service), \
             patch('models.knowledge_base.service.wake_worker'):
            response = TestClient(app).post('/jxai/apijson/manager/knowledge/wichat',
                json={'conversation_id': 'room', 'message_id': [41, 42]})
        body = response.json()
        self.assertTrue(body['success'])
        self.assertEqual(len(body['items']), 2)

    def test_wichat_publish_warns_for_duplicate_text_until_confirmed(self):
        with patch('models.knowledge_base.service.wake_worker'):
            self.service.create_text('bob', '已有经验', '完全相同的消息内容')
        with self.database.transaction() as session:
            session.add_all([
                ChatMember(conversation_id='room', username='alice', joined_after=0),
                ChatMessage(id=8, conversation_id='room', sender='alice', client_id='message-8',
                            body='完全相同的消息内容', kind='normal'),
            ])
        app = FastAPI()
        app.include_router(router)
        user = {'username': 'alice', 'status': 'approved', 'allowed_menus': []}
        with patch('views.knowledge_base_view.approved_manager_user', return_value=user), \
             patch('views.knowledge_base_view.KnowledgeBaseService', return_value=self.service), \
             patch('models.knowledge_base.service.wake_worker'):
            client = TestClient(app)
            warning = client.post('/jxai/apijson/manager/knowledge/wichat',
                json={'conversation_id': 'room', 'message_id': 8})
            self.assertTrue(warning.json()['duplicate_warning'])
            self.assertEqual(warning.json()['duplicates']['content'], ['已有经验'])
            confirmed = client.post('/jxai/apijson/manager/knowledge/wichat',
                json={'conversation_id': 'room', 'message_id': 8, 'allow_duplicates': True})
            self.assertTrue(confirmed.json()['success'])

    def test_api_upload_is_immediate_and_requires_login(self):
        app = FastAPI()
        app.include_router(router)
        client = TestClient(app)
        user = {'username': 'alice', 'status': 'approved', 'allowed_menus': []}
        with patch('views.knowledge_base_view.approved_manager_user', return_value=user), \
             patch('views.knowledge_base_view.KnowledgeBaseService', return_value=self.service), \
             patch('models.knowledge_base.service.wake_worker'):
            response = client.post('/jxai/apijson/manager/knowledge/file',
                data={'title': '测试文件', 'category': 'sharing', 'content': '补充说明'},
                files=[('files', ('notes.txt', b'knowledge', 'text/plain')),
                       ('files', ('image.png', b'image', 'image/png'))])
            self.assertEqual(response.status_code, 201)
            self.assertEqual(response.json()['item']['status'], 'queued')
            self.assertEqual(response.json()['item']['category'], 'sharing')
            self.assertEqual(self.service.detail('alice', response.json()['item']['id'])['content'], '补充说明')
            with patch('views.knowledge_base_view.approved_manager_user', return_value=None):
                denied = client.post('/jxai/apijson/manager/knowledge/home', json={})
            self.assertEqual(denied.status_code, 403)

    def test_api_warns_before_duplicate_text_or_file_is_published(self):
        app = FastAPI()
        app.include_router(router)
        user = {'username': 'alice', 'status': 'approved', 'allowed_menus': []}
        with patch('views.knowledge_base_view.approved_manager_user', return_value=user), \
             patch('views.knowledge_base_view.KnowledgeBaseService', return_value=self.service), \
             patch('models.knowledge_base.service.wake_worker'):
            client = TestClient(app)
            first_text = client.post('/jxai/apijson/manager/knowledge/text', json={
                'title': '正文知识', 'category': 'sharing', 'content': '重复正文'})
            self.assertEqual(first_text.status_code, 201)
            warning = client.post('/jxai/apijson/manager/knowledge/text', json={
                'title': '另一条正文知识', 'category': 'sharing', 'content': '重复正文'})
            self.assertTrue(warning.json()['duplicate_warning'])
            self.assertEqual(warning.json()['duplicates']['content'], ['正文知识'])
            confirmed = client.post('/jxai/apijson/manager/knowledge/text', json={
                'title': '另一条正文知识', 'category': 'sharing', 'content': '重复正文', 'allow_duplicates': True})
            self.assertEqual(confirmed.status_code, 201)

            first_file = client.post('/jxai/apijson/manager/knowledge/file',
                data={'title': '附件知识', 'category': 'sharing', 'content': '文件正文一'},
                files=[('files', ('same.txt', b'same file bytes', 'text/plain'))])
            file_id = first_file.json()['item']['file_id']
            digest = hashlib.sha256(b'same file bytes').hexdigest()
            with self.database.transaction() as session:
                session.add(StoredFile(file_id=file_id, storage_key=digest, original_name='same.txt',
                    media_type='text/plain', size_bytes=15, sha256=digest, created_by='alice', source='knowledge'))
            file_warning = client.post('/jxai/apijson/manager/knowledge/file',
                data={'title': '附件知识副本', 'category': 'sharing', 'content': '文件正文二'},
                files=[('files', ('same.txt', b'same file bytes', 'text/plain'))])
            self.assertTrue(file_warning.json()['duplicate_warning'])
            self.assertEqual(file_warning.json()['duplicates']['files'], [
                {'filename': 'same.txt', 'titles': ['附件知识']}])
            file_confirmed = client.post('/jxai/apijson/manager/knowledge/file',
                data={'title': '附件知识副本', 'category': 'sharing', 'content': '文件正文二', 'allow_duplicates': 'true'},
                files=[('files', ('same.txt', b'same file bytes', 'text/plain'))])
            self.assertEqual(file_confirmed.status_code, 201)

    def test_search_history_is_per_user_and_can_be_cleared(self):
        self.service.search('部署流程', username='alice')
        self.service.search('报销制度', username='bob')
        self.service.search('接口规范', username='alice')
        self.service.search('部署流程', username='alice')
        self.assertEqual(self.service.search_history('alice'), ['部署流程', '接口规范'])
        self.assertEqual(self.service.search_history('bob'), ['报销制度'])
        self.service.clear_search_history('alice')
        self.assertEqual(self.service.search_history('alice'), [])
        self.assertEqual(self.service.search_history('bob'), ['报销制度'])
        for index in range(12):
            self.service.search(f'问题{index}', username='bob')
        self.assertEqual(self.service.search_history('bob'), [f'问题{index}' for index in range(11, 1, -1)])

    def test_search_history_api_uses_authenticated_account(self):
        app = FastAPI()
        app.include_router(router)
        client = TestClient(app)
        self.service.search('只属于 Alice', username='alice')
        with patch('views.knowledge_base_view.approved_manager_user', return_value={'username': 'bob'}), \
             patch('views.knowledge_base_view.KnowledgeBaseService', return_value=self.service), \
             patch('views.knowledge_base_view.capture_judged_memory') as capture:
            self.assertEqual(client.post('/jxai/apijson/manager/knowledge/home', json={}).json()['history'], [])
            self.assertTrue(client.post('/jxai/apijson/manager/knowledge/search',
                json={'q': 'Bob 的问题'}).json()['success'])
            self.assertEqual(capture.await_args.args[1:3], ('bob', 'knowledge'))
            self.assertEqual(client.post('/jxai/apijson/manager/knowledge/home', json={}).json()['history'], ['Bob 的问题'])
            self.assertTrue(client.post('/jxai/apijson/manager/knowledge/history/clear', json={}).json()['success'])
            self.assertEqual(client.post('/jxai/apijson/manager/knowledge/home', json={}).json()['history'], [])
        self.assertEqual(self.service.search_history('alice'), ['只属于 Alice'])


if __name__ == '__main__':
    unittest.main()
