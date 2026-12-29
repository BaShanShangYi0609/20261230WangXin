"""健康检查与公开配置（不含任何密钥）。"""
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from .. import __version__
from ..config import settings
from ..db import get_db
from ..services import llm
from ..services.storage import EXT_TO_DOC_TYPE

router = APIRouter(prefix="/api", tags=["meta"])


@router.get("/health")
def health(db: Session = Depends(get_db)):
    return {
        "status": "ok",
        "version": __version__,
        "llm_configured": llm.is_configured(db),
        "ocr_engine": settings.ocr_engine,
    }


@router.get("/config")
def public_config(db: Session = Depends(get_db)):
    return {
        "max_upload_mb": settings.max_upload_mb,
        "allowed_ext": sorted(EXT_TO_DOC_TYPE),
        "llm_configured": llm.is_configured(db),
        "ocr_engine": settings.ocr_engine,
        "deepseek_model": settings.deepseek_model,
    }
