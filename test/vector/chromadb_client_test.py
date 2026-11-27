import os
import sys

from tokenizers import Tokenizer
from tokenizers.models import WordLevel

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from client.chromadb_client import FastEmbedEmbeddingFunction, order_collections


def test_token_count_reuses_initialized_onnx_model():
    class FakeOnnxModel:
        def __init__(self):
            self.tokenizer = Tokenizer(WordLevel({'[UNK]': 0}, unk_token='[UNK]'))
            self.tokenizer.enable_truncation(max_length=512)
            self.load_calls = 0

        def load_onnx_model(self):
            self.load_calls += 1

    embedding_model = type('EmbeddingModel', (), {'model': FakeOnnxModel()})()
    embed_fn = FastEmbedEmbeddingFunction(embedding_model)

    assert embed_fn.token_limit == 480
    assert embed_fn.token_count('长沙') >= 1
    assert embedding_model.model.load_calls == 0


def test_collection_list_places_default_collection_first():
    collections = [
        {'name': 'zeta', 'document_count': 1},
        {'name': 'default', 'document_count': 3},
        {'name': 'books', 'document_count': 2},
    ]

    ordered = order_collections(collections)

    assert [item['name'] for item in ordered] == ['default', 'books', 'zeta']
    assert ordered[0]['document_count'] == 3


if __name__ == '__main__':
    tests = [value for name, value in sorted(globals().items()) if name.startswith('test_')]
    for test in tests:
        test()
    print(f'chromadb client tests passed: {len(tests)}')
