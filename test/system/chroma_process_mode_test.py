import unittest
from unittest.mock import patch

from client import chromadb_client


class ChromaProcessModeTest(unittest.TestCase):
    def test_http_mode_never_opens_the_shared_persistent_directory(self):
        with patch.object(chromadb_client.config, 'CHROMA_SERVER_HOST', '127.0.0.1', create=True), \
                patch.object(chromadb_client.config, 'CHROMA_SERVER_PORT', 8000, create=True), \
                patch.object(chromadb_client.chromadb, 'HttpClient') as http_client, \
                patch.object(chromadb_client.chromadb, 'PersistentClient') as persistent_client, \
                patch.object(chromadb_client, 'TextEmbedding') as load_weights:
            with patch.object(chromadb_client, '_shared_chroma_client', None), \
                    patch.object(chromadb_client, '_shared_embedding_model', None):
                chromadb_client.ChromaDBMain('test')
            http_client.assert_called_once_with(
                host='127.0.0.1', port=8000,
                headers={'Content-Type': 'application/json'},
            )
            persistent_client.assert_not_called()
            load_weights.assert_not_called()


if __name__ == '__main__':
    unittest.main()
