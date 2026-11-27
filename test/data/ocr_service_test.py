from io import BytesIO
import sys
from types import SimpleNamespace
from unittest.mock import patch

from PIL import Image

import models.ocr as ocr_service


def test_recognize_image_returns_lines_and_text():
    captured = {}

    def fake_engine(image):
        captured["image_size"] = image.size
        return SimpleNamespace(txts=("合同编号", "JX-001"), scores=(0.98, 0.95))

    image_bytes = BytesIO()
    Image.new("RGB", (80, 40), "white").save(image_bytes, format="PNG")
    original = ocr_service._get_engine
    ocr_service._get_engine = lambda: fake_engine
    try:
        result = ocr_service.recognize_image("contract.png", image_bytes.getvalue())
    finally:
        ocr_service._get_engine = original

    assert result == {
        "text": "合同编号\nJX-001",
        "lines": [
            {"text": "合同编号", "score": 0.98},
            {"text": "JX-001", "score": 0.95},
        ],
        "count": 2,
    }
    assert captured["image_size"] == (80, 40)


def test_recognize_image_downsamples_before_creating_rgb_copy():
    captured = {}

    def fake_engine(image):
        captured["image_size"] = image.size
        captured["image"] = image
        return SimpleNamespace(txts=("large-image",), scores=(0.9,))

    image_bytes = BytesIO()
    Image.new("RGB", (4000, 1000), "white").save(image_bytes, format="PNG")
    ocr_service._CACHE.clear()
    ocr_service._CACHE_ALIASES.clear()
    with patch.object(ocr_service, "_get_engine", return_value=fake_engine):
        result = ocr_service.recognize_image("large.png", image_bytes.getvalue())

    assert result["text"] == "large-image"
    assert captured["image_size"] == (2000, 500)
    try:
        captured["image"].getpixel((0, 0))
    except (AttributeError, ValueError):
        pass
    else:
        raise AssertionError("decoded OCR image must be closed after inference")
    ocr_service._CACHE.clear()
    ocr_service._CACHE_ALIASES.clear()


def test_recognize_pdf_pages_renders_selected_pages_and_releases_resources():
    events = []

    class Bitmap:
        def __init__(self, page_number):
            self.page_number = page_number

        def to_pil(self):
            return Image.new("RGB", (20, 10), (self.page_number, 0, 0))

        def close(self):
            events.append(("bitmap-close", self.page_number))

    class Page:
        def __init__(self, page_number):
            self.page_number = page_number

        def render(self, scale):
            assert scale == 2
            events.append(("render", self.page_number))
            return Bitmap(self.page_number)

        def get_size(self):
            return 20, 10

        def close(self):
            events.append(("page-close", self.page_number))

    class Document:
        pages = [Page(1), Page(2), Page(3)]

        def __len__(self):
            return len(self.pages)

        def __getitem__(self, index):
            return self.pages[index]

        def close(self):
            events.append(("document-close",))

    document = Document()
    fake_pdfium = SimpleNamespace(PdfDocument=lambda _data: document)
    original_engine = ocr_service._get_engine

    def recognize(image):
        acquired = ocr_service._PDF_LOCK.acquire(blocking=False)
        try:
            assert acquired is True
            return SimpleNamespace(txts=(f"page-{image.getpixel((0, 0))[0]}",), scores=(0.9,))
        finally:
            if acquired:
                ocr_service._PDF_LOCK.release()

    ocr_service._get_engine = lambda: recognize
    try:
        with patch.dict(sys.modules, {"pypdfium2": fake_pdfium}):
            pages = ocr_service.recognize_pdf_pages(b"pdf", [2, 0])
    finally:
        ocr_service._get_engine = original_engine

    assert [page["page"] for page in pages] == [1, 3]
    assert [page["text"] for page in pages] == ["page-1", "page-3"]
    assert events == [
        ("render", 1), ("bitmap-close", 1), ("page-close", 1),
        ("render", 3), ("bitmap-close", 3), ("page-close", 3),
        ("document-close",),
    ]


def test_recognize_file_pdf_uses_shared_searchable_and_scanned_pdf_extraction():
    from models.ocr import recognize_file

    with patch("models.document_import.service.extract_chat_text", return_value="native\nscanned") as extract:
        result = recognize_file("attachment.pdf", b"pdf-bytes")

    assert result == {
        "text": "native\nscanned",
        "lines": [{"text": "native", "score": None}, {"text": "scanned", "score": None}],
        "count": 2,
    }
    extract.assert_called_once_with("attachment.pdf", b"pdf-bytes")


def test_ocr_cache_reuses_pixels_and_does_not_share_mutable_results():
    engine_calls = []

    def engine(image):
        engine_calls.append(image.size)
        return SimpleNamespace(txts=("original",), scores=(0.9,), elapse_list=[0.1, 0.02, 0.3])

    png, bmp = BytesIO(), BytesIO()
    image = Image.new("RGB", (80, 40), "white")
    image.save(png, format="PNG")
    image.save(bmp, format="BMP")
    ocr_service._CACHE.clear()
    ocr_service._CACHE_ALIASES.clear()
    with patch.object(ocr_service, "_get_engine", return_value=engine):
        first_stats, second_stats = {}, {}
        first = ocr_service.recognize_image("first.png", png.getvalue(), first_stats)
        first["lines"][0]["text"] = "changed"
        second = ocr_service.recognize_image("new-upload.bmp", bmp.getvalue(), second_stats)
    assert engine_calls == [(80, 40)]
    assert second["lines"][0]["text"] == "original"
    assert first_stats["rec_ms"] == 300.0
    assert first_stats["cache_hit"] is False
    assert second_stats["cache_hit"] is True
    assert second_stats["inference_ms"] == 0
    assert second_stats["total_ms"] >= 0
    ocr_service._CACHE.clear()
    ocr_service._CACHE_ALIASES.clear()


def test_ocr_cache_expires_is_bounded_and_can_be_disabled():
    calls = []
    engine = lambda image: calls.append(image.size) or SimpleNamespace(txts=("text",), scores=(0.9,))
    clock = [10.0]
    ocr_service._CACHE.clear()
    ocr_service._CACHE_ALIASES.clear()
    with patch.object(ocr_service, "_get_engine", return_value=engine), patch.object(
        ocr_service.config, "OCR_CACHE_MAX_ENTRIES", 1
    ), patch.object(ocr_service.config, "OCR_CACHE_TTL_SECONDS", 5), patch.object(
        ocr_service.time, "monotonic", side_effect=lambda: clock[0]
    ):
        first = Image.new("RGB", (80, 40), "white")
        second = Image.new("RGB", (40, 80), "white")
        ocr_service._recognize_image(first)
        ocr_service._recognize_image(first)
        assert len(calls) == 1
        clock[0] = 16
        ocr_service._recognize_image(first)
        assert len(calls) == 2
        ocr_service._recognize_image(second)
        ocr_service._recognize_image(first)
        assert len(calls) == 4
        assert len(ocr_service._CACHE) == 1
        with patch.object(ocr_service.config, "OCR_CACHE_MAX_ENTRIES", 0):
            ocr_service._recognize_image(first)
            ocr_service._recognize_image(first)
        assert len(calls) == 6
    ocr_service._CACHE.clear()
    ocr_service._CACHE_ALIASES.clear()


def test_ocr_cache_hits_identical_upload_before_decoding():
    calls = []
    engine = lambda image: calls.append(image.size) or SimpleNamespace(
        txts=("cached",), scores=(0.99,),
    )
    image_bytes = BytesIO()
    with Image.new("RGB", (120, 60), "white") as image:
        image.save(image_bytes, format="PNG")

    ocr_service._CACHE.clear()
    ocr_service._CACHE_ALIASES.clear()
    clock = [10.0]
    stats = {}
    original_open = Image.open
    with patch.object(ocr_service, "_get_engine", return_value=engine), patch.object(
        ocr_service.Image, "open", wraps=original_open,
    ) as image_open, patch.object(
        ocr_service.config, "OCR_CACHE_TTL_SECONDS", 5,
    ), patch.object(ocr_service.time, "monotonic", side_effect=lambda: clock[0]):
        first = ocr_service.recognize_image("same.png", image_bytes.getvalue())
        second = ocr_service.recognize_image("same.png", image_bytes.getvalue(), stats)
        clock[0] = 16.0
        expired = ocr_service.recognize_image("same.png", image_bytes.getvalue())

    assert first == second
    assert expired == first
    assert calls == [(120, 60), (120, 60)]
    assert image_open.call_count == 2
    assert stats["cache_hit"] is True
    assert stats["decode_ms"] == 0
    ocr_service._CACHE.clear()
    ocr_service._CACHE_ALIASES.clear()


def test_ocr_errors_are_not_cached_and_engine_settings_are_applied():
    from unittest.mock import Mock

    engine = Mock(side_effect=[RuntimeError("failed"), SimpleNamespace(txts=("recovered",), scores=(0.9,))])
    image = Image.new("RGB", (60, 20), "white")
    ocr_service._CACHE.clear()
    with patch.object(ocr_service, "_get_engine", return_value=engine):
        try:
            ocr_service._recognize_image(image)
        except RuntimeError:
            pass
        else:
            raise AssertionError("failed inference must raise")
        assert ocr_service._recognize_image(image)["text"] == "recovered"
        assert engine.call_count == 2
    ocr_service._CACHE.clear()
    factory = Mock(return_value=engine)
    with patch.object(ocr_service, "_ENGINE", None), patch.dict(
        sys.modules, {"rapidocr": SimpleNamespace(RapidOCR=factory)}
    ), patch.object(ocr_service.Path, "is_file", return_value=True), patch.object(
        ocr_service.config, "OCR_REC_BATCH_NUM", 12
    ), patch.object(ocr_service.config, "OCR_INTRA_OP_NUM_THREADS", 2):
        assert ocr_service._get_engine() is engine
        assert ocr_service._get_engine() is engine
    assert factory.call_count == 1
    assert factory.call_args.kwargs["params"]["Rec.rec_batch_num"] == 12
    assert factory.call_args.kwargs["params"]["EngineConfig.onnxruntime.intra_op_num_threads"] == 2
    assert factory.call_args.kwargs["params"]["Global.max_side_len"] == 2000


def test_warmup_loads_all_models_and_failure_is_nonfatal():
    from unittest.mock import Mock
    engine = Mock()
    with patch.object(ocr_service, '_get_engine', return_value=engine):
        assert ocr_service.warmup() is True
    engine._load_det_model.assert_called_once()
    engine._load_cls_model.assert_called_once()
    engine._load_rec_model.assert_called_once()
    with patch.object(ocr_service, '_get_engine', side_effect=RuntimeError('missing')):
        assert ocr_service.warmup() is False


def test_pdf_ocr_runs_concurrently_and_preserves_order():
    import threading
    barrier = threading.Barrier(2)
    class Page:
        def __init__(self, index): self.index = index
        def render(self, scale): return self
        def to_pil(self): return Image.new('RGB', (20, 20), (self.index, 0, 0))
        def get_size(self): return 20, 20
        def close(self): pass
    class Document:
        def __len__(self): return 2
        def __getitem__(self, index): return Page(index)
        def close(self): pass
    def recognize(image):
        barrier.wait(timeout=5)
        return {'text': str(image.getpixel((0, 0))[0]), 'lines': [], 'count': 0}
    with patch.dict(sys.modules, {'pypdfium2': SimpleNamespace(PdfDocument=lambda data: Document())}), patch.object(ocr_service, '_recognize_image', side_effect=recognize):
        result = ocr_service.recognize_pdf_pages(b'pdf')
    assert [page['text'] for page in result] == ['0', '1']


def test_workflow_multiple_images_parallel_and_ordered():
    import asyncio
    import threading
    from models.workflow.nodes import WorkflowNodeMixin
    barrier = threading.Barrier(2)
    def recognize(filename, data, stats=None):
        barrier.wait(timeout=5)
        return {'text': filename, 'lines': [{'text': filename, 'score': 1}], 'count': 1}
    files = [{'file_id': str(i), 'filename': f'{i}.png'} for i in range(2)]
    context = {'runtime_files': {'0': b'image0', '1': b'image1'}}
    with patch('models.workflow.nodes.recognize_file', side_effect=recognize):
        result = asyncio.run(WorkflowNodeMixin()._ocr({'file': files}, context))
    assert result['text'] == '0.png\n\n1.png'
    assert [line['filename'] for line in result['lines']] == ['0.png', '1.png']
