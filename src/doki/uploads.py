from io import BytesIO

from fastapi import HTTPException, UploadFile, status
from pypdf import PdfReader
from pypdf.errors import PdfReadError

from doki.config import settings


def read_upload(upload: UploadFile, magic: bytes | None = None) -> bytes:
    data = upload.file.read(settings.max_upload_bytes + 1)
    if len(data) > settings.max_upload_bytes:
        raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, "file too large")
    if magic is not None and not data.lstrip()[: len(magic)] == magic:
        raise HTTPException(status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, "unexpected file type")
    return data


def read_pdf(upload: UploadFile) -> tuple[bytes, int]:
    """Read an upload that must be a parseable PDF with at least one page."""
    data = read_upload(upload, magic=b"%PDF-")
    return data, ensure_pdf(data)


def ensure_pdf(data: bytes) -> int:
    pages = page_count(data)
    if pages == 0:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "unreadable PDF")
    return pages


def page_count(pdf: bytes) -> int:
    try:
        return len(PdfReader(BytesIO(pdf)).pages)
    except (PdfReadError, ValueError, KeyError, TypeError):
        return 0
