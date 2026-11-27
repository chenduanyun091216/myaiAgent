"""Compatibility imports for callers of the former OCR submodule."""

from models.ocr import (
    MAX_OCR_PDF_PAGES,
    OCR_DOCUMENT_EXTENSIONS,
    OCR_IMAGE_EXTENSIONS,
    OCRUnavailableError,
    recognize_file,
    recognize_image,
    recognize_image_data,
    recognize_pdf_pages,
    warmup,
)

__all__ = [
    "MAX_OCR_PDF_PAGES",
    "OCR_DOCUMENT_EXTENSIONS",
    "OCR_IMAGE_EXTENSIONS",
    "OCRUnavailableError",
    "recognize_file",
    "recognize_image",
    "recognize_image_data",
    "recognize_pdf_pages",
    "warmup",
]
