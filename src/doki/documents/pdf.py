from io import BytesIO

from pypdf import PdfReader
from pypdf.errors import PdfReadError


def page_count(pdf: bytes) -> int:
    try:
        return len(PdfReader(BytesIO(pdf)).pages)
    except (PdfReadError, ValueError, KeyError, TypeError):
        return 0
