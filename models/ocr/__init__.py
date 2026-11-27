"""Local image text recognition using the project's mounted ONNX models."""

from io import BytesIO
from concurrent.futures import ThreadPoolExecutor
from collections import OrderedDict
from copy import deepcopy
import hashlib
import logging
import time
from pathlib import Path
from threading import Lock, BoundedSemaphore
from typing import Any

from PIL import Image, ImageOps

from config import config
from models.exceptions import InvalidRequestException


OCR_IMAGE_EXTENSIONS = {
    ".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".tif", ".tiff",
    ".heic", ".heif",
}
OCR_DOCUMENT_EXTENSIONS = OCR_IMAGE_EXTENSIONS | {
    ".pdf", ".docx", ".pptx", ".xlsx", ".xlsm", ".csv", ".txt", ".md",
    ".markdown", ".json", ".log", ".xml", ".html", ".htm", ".css", ".js",
    ".py", ".java", ".go", ".rs", ".bash", ".c", ".cc", ".conf", ".cpp",
    ".h", ".hpp", ".ini", ".sh", ".sql", ".toml", ".ts", ".tsx", ".vue",
    ".yaml", ".yml",
}
_MODEL_FILES = {
    "Det.model_path": "PP-OCRv6_det_small.onnx",
    "Cls.model_path": "ch_ppocr_mobile_v2.0_cls_mobile.onnx",
    "Rec.model_path": "PP-OCRv6_rec_small.onnx",
}
MAX_OCR_PDF_PAGES = 100
OCR_MAX_IMAGE_SIDE = 2000


class OCRUnavailableError(RuntimeError):
    """The OCR runtime or its externally mounted model files are unavailable."""


_ENGINE = None
_ENGINE_LOCK = Lock()
_CACHE = OrderedDict()
_CACHE_ALIASES = OrderedDict()
_CACHE_LOCK = Lock()
_INFERENCE_SLOTS = BoundedSemaphore(config.OCR_MAX_CONCURRENCY)
_PDF_LOCK = Lock()
logger = logging.getLogger(__name__)


def _get_engine():
    global _ENGINE
    if _ENGINE is not None:
        return _ENGINE
    with _ENGINE_LOCK:
        if _ENGINE is not None:
            return _ENGINE
        model_dir = Path(__file__).resolve().parents[2] / "OCRmodels"
        if not any((model_dir / name).exists() for name in _MODEL_FILES.values()):
            from importlib.resources import files
            model_dir = files("rapidocr") / "models"
        model_paths = {name: model_dir / filename for name, filename in _MODEL_FILES.items()}
        missing = [path.name for path in model_paths.values() if not path.is_file()]
        if missing:
            raise OCRUnavailableError(
                "OCR 模型缺失：" + "、".join(missing) + "；请挂载项目根目录 OCRmodels。"
            )
        try:
            from rapidocr import RapidOCR
        except ImportError as exc:
            raise OCRUnavailableError("RapidOCR 未安装，请安装项目 requirements.txt 中的依赖。") from exc
        params = {key: str(path) for key, path in model_paths.items()}
        params["Rec.rec_batch_num"] = max(1, int(config.OCR_REC_BATCH_NUM))
        params["EngineConfig.onnxruntime.intra_op_num_threads"] = int(config.OCR_INTRA_OP_NUM_THREADS)
        params["Global.max_side_len"] = OCR_MAX_IMAGE_SIDE
        _ENGINE = RapidOCR(params=params)
        return _ENGINE


def warmup():
    """Load all lazy OCR models before accepting requests; failure remains retryable."""
    started = time.perf_counter()
    try:
        engine = _get_engine()
        engine._load_det_model()
        engine._load_cls_model()
        engine._load_rec_model()
        logger.info("OCR warmup completed in %.2f ms", (time.perf_counter() - started) * 1000)
        return True
    except Exception:
        logger.exception("OCR warmup failed; OCR requests will retry initialization")
        return False


def _resize_for_ocr(image, max_side=OCR_MAX_IMAGE_SIDE):
    """Bound decoded OCR images while preserving their aspect ratio."""
    if max(image.size) > max_side:
        image.thumbnail((max_side, max_side), Image.Resampling.LANCZOS)
    return image


def _pdf_render_scale(page, max_side=OCR_MAX_IMAGE_SIDE):
    width, height = page.get_size()
    page_side = max(float(width), float(height))
    if page_side <= 0:
        raise ValueError("PDF page has invalid dimensions")
    return min(2.0, max_side / page_side)


def _recognize_image(image, stats=None, engine=None, raw_cache_key=None) -> dict[str, Any]:
    started = time.perf_counter()
    metrics = stats if stats is not None else {}
    if engine is None:
        engine = _get_engine()
        metrics["engine_ms"] = round((time.perf_counter() - started) * 1000, 2)
    limit = max(0, int(config.OCR_CACHE_MAX_ENTRIES))
    ttl = max(0, int(config.OCR_CACHE_TTL_SECONDS))
    key = None
    if limit and ttl:
        # Pixels plus shape identify the image; no uploaded file IDs or image bytes are retained.
        key = (id(engine), image.mode, image.size, hashlib.sha256(image.tobytes()).digest())
        with _CACHE_LOCK:
            cached = _CACHE.get(key)
            if cached and cached[0] > time.monotonic():
                _CACHE.move_to_end(key)
                if raw_cache_key is not None:
                    _CACHE_ALIASES[raw_cache_key] = (cached[0], key)
                    _CACHE_ALIASES.move_to_end(raw_cache_key)
                    while len(_CACHE_ALIASES) > limit:
                        _CACHE_ALIASES.popitem(last=False)
                metrics.update(cache_hit=True, det_ms=0.0, cls_ms=0.0, rec_ms=0.0, inference_ms=0.0)
                metrics["ocr_ms"] = round((time.perf_counter() - started) * 1000, 2)
                logger.info("OCR performance %s", metrics)
                return deepcopy(cached[1])
            _CACHE.pop(key, None)
    inference_started = time.perf_counter()
    with _INFERENCE_SLOTS:
        result = engine(image)
    metrics.update(cache_hit=False, inference_ms=round((time.perf_counter() - inference_started) * 1000, 2))
    elapsed = list(getattr(result, "elapse_list", None) or [])
    for index, name in enumerate(("det_ms", "cls_ms", "rec_ms")):
        metrics[name] = round(float(elapsed[index]) * 1000, 2) if index < len(elapsed) and elapsed[index] is not None else None
    raw_texts = getattr(result, "txts", None)
    raw_scores = getattr(result, "scores", None)
    texts = list(raw_texts) if raw_texts is not None else []
    scores = list(raw_scores) if raw_scores is not None else []
    lines = [
        {"text": text.strip(), "score": float(scores[index]) if index < len(scores) else 0.0}
        for index, text in enumerate(texts)
        if str(text).strip()
    ]
    recognized = {"text": "\n".join(line["text"] for line in lines), "lines": lines, "count": len(lines)}
    if key is not None:
        with _CACHE_LOCK:
            _CACHE[key] = (time.monotonic() + ttl, deepcopy(recognized))
            _CACHE.move_to_end(key)
            while len(_CACHE) > limit:
                _CACHE.popitem(last=False)
            if raw_cache_key is not None:
                _CACHE_ALIASES[raw_cache_key] = (_CACHE[key][0], key)
                _CACHE_ALIASES.move_to_end(raw_cache_key)
                while len(_CACHE_ALIASES) > limit:
                    _CACHE_ALIASES.popitem(last=False)
    metrics["ocr_ms"] = round((time.perf_counter() - started) * 1000, 2)
    logger.info("OCR performance %s", metrics)
    return recognized


def recognize_image(filename: str, data: bytes, stats=None) -> dict[str, Any]:
    suffix = Path(str(filename or "")).suffix.lower()
    if suffix not in OCR_IMAGE_EXTENSIONS:
        raise InvalidRequestException("OCR 节点仅支持 PNG、JPG、GIF、WebP、BMP、TIFF、HEIC 或 HEIF 图片")
    return recognize_image_data(data, filename, stats)


def recognize_image_data(data: bytes, filename="embedded.png", stats=None) -> dict[str, Any]:
    """Recognize decoded image bytes from an attachment or an embedded document image."""
    suffix = Path(str(filename or "")).suffix.lower()
    started = time.perf_counter()
    metrics = stats if stats is not None else {}
    engine = None
    raw_cache_key = None
    limit = max(0, int(config.OCR_CACHE_MAX_ENTRIES))
    ttl = max(0, int(config.OCR_CACHE_TTL_SECONDS))
    if limit and ttl:
        engine_started = time.perf_counter()
        engine = _get_engine()
        metrics["engine_ms"] = round((time.perf_counter() - engine_started) * 1000, 2)
        raw_cache_key = (id(engine), suffix, hashlib.sha256(data).digest())
        with _CACHE_LOCK:
            alias = _CACHE_ALIASES.get(raw_cache_key)
            if alias is not None:
                expires_at, pixel_key = alias
                cached = _CACHE.get(pixel_key)
                now = time.monotonic()
                if expires_at > now and cached is not None and cached[0] > now:
                    _CACHE_ALIASES.move_to_end(raw_cache_key)
                    _CACHE.move_to_end(pixel_key)
                    metrics.update(
                        cache_hit=True, decode_ms=0.0, det_ms=0.0, cls_ms=0.0,
                        rec_ms=0.0, inference_ms=0.0,
                    )
                    metrics["ocr_ms"] = round((time.perf_counter() - started) * 1000, 2)
                    metrics["total_ms"] = metrics["ocr_ms"]
                    logger.info("OCR performance %s", metrics)
                    return deepcopy(cached[1])
                _CACHE_ALIASES.pop(raw_cache_key, None)
    decode_started = time.perf_counter()
    try:
        if suffix in {".heic", ".heif"}:
            from pillow_heif import register_heif_opener

            register_heif_opener()
        with Image.open(BytesIO(data)) as source:
            source.draft("RGB", (OCR_MAX_IMAGE_SIDE, OCR_MAX_IMAGE_SIDE))
            _resize_for_ocr(source)
            oriented = ImageOps.exif_transpose(source)
            try:
                image = oriented.convert("RGB")
            finally:
                if oriented is not source:
                    oriented.close()
    except Exception as exc:
        raise InvalidRequestException("图片无法读取，请确认文件未损坏且格式受支持") from exc
    metrics["decode_ms"] = round((time.perf_counter() - decode_started) * 1000, 2)
    try:
        result = _recognize_image(image, metrics, engine=engine, raw_cache_key=raw_cache_key)
    finally:
        image.close()
    metrics["total_ms"] = round((time.perf_counter() - started) * 1000, 2)
    return result


def recognize_file(filename: str, data: bytes, stats=None) -> dict[str, Any]:
    """Recognize images or extract text, including OCR, from supported documents."""
    suffix = Path(str(filename or "")).suffix.lower()
    if suffix in OCR_IMAGE_EXTENSIONS:
        return recognize_image(filename, data, stats)
    if suffix in OCR_DOCUMENT_EXTENSIONS:
        from models.document_import.service import extract_chat_text

        started = time.perf_counter()
        text = extract_chat_text(filename, data)
        if stats is not None:
            stats["total_ms"] = round((time.perf_counter() - started) * 1000, 2)
        lines = [{"text": line, "score": None} for line in text.splitlines() if line.strip()]
        return {"text": text, "lines": lines, "count": len(lines)}
    raise InvalidRequestException("OCR 节点不支持此文件格式")


def recognize_pdf_pages(data: bytes, page_indexes=None) -> list[dict[str, Any]]:
    """Render serially and recognize bounded page batches in page order."""
    return _recognize_pdf_pages(data, page_indexes)


def _recognize_pdf_pages(data, page_indexes):
    try:
        import pypdfium2 as pdfium
    except ImportError as exc:
        raise OCRUnavailableError("扫描 PDF 识别需要安装 pypdfium2，请安装项目 requirements.txt 中的依赖。") from exc

    try:
        with _PDF_LOCK:
            document = pdfium.PdfDocument(data)
    except Exception as exc:
        raise InvalidRequestException("PDF 无法转换为图片，请确认文件未损坏或未加密") from exc
    try:
        with _PDF_LOCK:
            page_count = len(document)
        indexes = list(range(page_count)) if page_indexes is None else sorted(set(int(index) for index in page_indexes))
        if any(index < 0 or index >= page_count for index in indexes):
            raise InvalidRequestException("PDF 页码超出文件范围")
        if len(indexes) > MAX_OCR_PDF_PAGES:
            raise InvalidRequestException(f"单个 PDF 最多 OCR {MAX_OCR_PDF_PAGES} 个扫描页")
        pages = []
        def recognize_page(page_index, image):
            try:
                return {"page": page_index + 1, **_recognize_image(image)}
            except (OCRUnavailableError, InvalidRequestException):
                raise
            except Exception as exc:
                raise InvalidRequestException(f"PDF 第 {page_index + 1} 页无法转换或识别") from exc
            finally:
                image.close()

        with ThreadPoolExecutor(max_workers=config.OCR_MAX_CONCURRENCY) as pool:
            for offset in range(0, len(indexes), config.OCR_MAX_CONCURRENCY):
                futures = []
                for page_index in indexes[offset:offset + config.OCR_MAX_CONCURRENCY]:
                    image = None
                    try:
                        with _PDF_LOCK:
                            page = document[page_index]
                            bitmap = None
                            raster = None
                            try:
                                bitmap = page.render(scale=_pdf_render_scale(page))
                                raster = bitmap.to_pil()
                                image = raster.convert("RGB")
                            finally:
                                try:
                                    if raster is not None:
                                        raster.close()
                                finally:
                                    try:
                                        if bitmap is not None:
                                            bitmap.close()
                                    finally:
                                        page.close()
                        _resize_for_ocr(image)
                        futures.append(pool.submit(recognize_page, page_index, image))
                        image = None
                    except Exception as exc:
                        if image is not None:
                            image.close()
                        raise InvalidRequestException(f"PDF 第 {page_index + 1} 页无法转换或识别") from exc
                pages.extend(future.result() for future in futures)
        return pages
    finally:
        with _PDF_LOCK:
            document.close()
