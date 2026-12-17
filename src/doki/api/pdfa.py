from typing import Literal

from fastapi import APIRouter, Depends, Form, HTTPException, UploadFile, status
from fastapi.responses import Response

from doki.api.auth import Principal, record_usage, require_product
from doki.api.uploads import read_pdf
from doki.documents import pdfa, watermark
from doki.documents.pdf import page_count
from doki.documents.tools import ToolError

router = APIRouter(prefix="/v1/pdfa", tags=["pdfa"])
guard = require_product("pdfa")


@router.post("/convert", response_class=Response, responses={200: {"content": {"application/pdf": {}}}})
def convert(file: UploadFile, level: Literal["2b", "3b"] = Form("2b"), principal: Principal = Depends(guard)):
    pdf, _ = read_pdf(file)
    try:
        out = pdfa.convert(pdf, level)
        out = watermark.stamp(out)
    except ToolError:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "could not convert this PDF")
    record_usage(principal, "pdfa", "convert", page_count(out))
    return Response(out, media_type="application/pdf", headers={"Content-Disposition": 'attachment; filename="pdfa.pdf"'})


@router.post("/validate")
def validate(file: UploadFile, flavour: Literal["auto", "1b", "2b", "3b"] = Form("auto"), principal: Principal = Depends(guard)):
    pdf, pages = read_pdf(file)
    try:
        report = pdfa.validate(pdf, None if flavour == "auto" else flavour)
    except ToolError:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "could not validate this PDF")
    record_usage(principal, "pdfa", "validate", pages)
    return report
