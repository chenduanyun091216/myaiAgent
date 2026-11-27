import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from models.chat import rag_index
from models.vector.version import bump_version, get_version
from test.storage.support import isolated_storage


class RagIndexMultiworkerTest(unittest.TestCase):
    def test_collection_version_is_persistent(self):
        with isolated_storage():
            self.assertEqual(get_version('one'), 0)
            bump_version('one')
            bump_version('one')
            self.assertEqual(get_version('one'), 2)
            self.assertEqual(get_version('other'), 0)

    def test_job_process_invalidates_warm_web_cache(self):
        class DB:
            calls = 0

            def get_all_documents(self):
                self.calls += 1
                return {'documents': [f'document {self.calls}'], 'metadatas': [{}], 'ids': ['1']}

        db = DB()
        self.addCleanup(rag_index.invalidate_rag_index)
        with tempfile.TemporaryDirectory(prefix='jxai-rag-revision-') as temp:
            path = Path(temp) / 'versions.sqlite'
            with isolated_storage(database_path=path), patch.dict(os.environ, {'JXAI_PROCESS_ROLE': 'web'}):
                self.assertEqual(rag_index._get_rag_index(db, 'fixture').documents, ['document 1'])
                subprocess.run(
                    [sys.executable, '-c', (
                        'import sys; from test.storage.support import isolated_storage; '
                        'from models.chat.rag_index import invalidate_rag_index; '
                        '\nwith isolated_storage(database_path=sys.argv[1]):\n'
                        '    invalidate_rag_index("fixture")'
                    ), str(path)],
                    env={**os.environ, 'JXAI_PROCESS_ROLE': 'job'},
                    check=True,
                    timeout=15,
                )
                self.assertEqual(get_version('fixture'), 1)
                self.assertEqual(rag_index._get_rag_index(db, 'fixture').documents, ['document 2'])

    def test_other_worker_rebuilds_after_shared_version_changes(self):
        versions = {}

        def get_version(name):
            return versions.get(name, 0)

        def bump_version(name):
            versions[name] = versions.get(name, 0) + 1

        class DB:
            calls = 0

            def get_all_documents(self):
                self.calls += 1
                return {'documents': [f'document {self.calls}'], 'metadatas': [{}], 'ids': ['1']}

        db = DB()
        with patch.dict(os.environ, {'JXAI_PROCESS_ROLE': 'web'}), \
                patch('models.vector.version.get_version', side_effect=get_version), \
                patch('models.vector.version.bump_version', side_effect=bump_version):
            rag_index.invalidate_rag_index()
            rag_index._get_rag_index(db, 'shared')
            rag_index._get_rag_index(db, 'shared')
            self.assertEqual(db.calls, 1)
            old_cache = rag_index._RAG_INDEX_CACHE['shared']
            old_version = rag_index._RAG_INDEX_VERSIONS['shared']
            rag_index.invalidate_rag_index('shared')
            rag_index._RAG_INDEX_CACHE['shared'] = old_cache
            rag_index._RAG_INDEX_VERSIONS['shared'] = old_version
            rag_index._get_rag_index(db, 'shared')
            self.assertEqual(db.calls, 2)
            rag_index.invalidate_rag_index()


if __name__ == '__main__':
    unittest.main()
