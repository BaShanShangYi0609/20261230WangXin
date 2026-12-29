"""AI 提供商配置接口 /api/ai/providers：用户可以自己添加多个 AI（OpenAI 兼容），各填各的 Key，并选一个默认。

安全约定：api_key 明文只存在后端 SQLite；所有接口只返回打码串（sk-…cdef）和 has_key 布尔值。
"""
from fastapi import APIRouter, Depends, Response
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from ..config import settings
from ..db import get_db
from ..errors import ApiError
from ..models import AiProvider
from ..schemas import ProviderCreate, ProviderList, ProviderOut, ProviderTestOut, ProviderUpdate
from ..services import llm
from ..utils import now_iso

router = APIRouter(prefix="/api/ai", tags=["ai"])


def _out(p: AiProvider) -> dict:
    return {
        "id": p.id,
        "name": p.name,
        "base_url": p.base_url,
        "model": p.model,
        "is_default": bool(p.is_default),
        "has_key": bool((p.api_key or "").strip()),
        "api_key_hint": llm.mask_key(p.api_key),
        "created_at": p.created_at,
        "updated_at": p.updated_at,
    }


def _get_or_404(db: Session, provider_id: int) -> AiProvider:
    p = db.get(AiProvider, provider_id)
    if p is None:
        raise ApiError("PROVIDER_NOT_FOUND", f"AI 提供商 {provider_id} 不存在", 404)
    return p


def _clean(name: str, base_url: str, model: str) -> tuple[str, str, str]:
    name = (name or "").strip()
    model = (model or "").strip()
    base_url = (base_url or "").strip().rstrip("/")
    if not name:
        raise ApiError("VALIDATION_ERROR", "名称不能为空", 400)
    if not model:
        raise ApiError("VALIDATION_ERROR", "模型名不能为空，例如 deepseek-v4-pro", 400)
    if not (base_url.startswith("http://") or base_url.startswith("https://")):
        raise ApiError("VALIDATION_ERROR", "Base URL 需要以 http:// 或 https:// 开头，例如 https://api.deepseek.com", 400)
    return name[:60], base_url[:300], model[:128]


def _clear_defaults(db: Session, except_id: int | None = None) -> None:
    stmt = update(AiProvider).values(is_default=0)
    if except_id is not None:
        stmt = stmt.where(AiProvider.id != except_id)
    db.execute(stmt)


@router.get("/providers", response_model=ProviderList)
def list_providers(db: Session = Depends(get_db)):
    rows = db.execute(select(AiProvider).order_by(AiProvider.id)).scalars().all()
    default = next((p for p in rows if p.is_default), None) or (rows[0] if rows else None)
    return {
        "items": [_out(p) for p in rows],
        "default_id": default.id if default is not None else None,
        "env_fallback": bool(not rows and settings.deepseek_api_key.strip()),
    }


@router.post("/providers", response_model=ProviderOut, status_code=201)
def create_provider(payload: ProviderCreate, db: Session = Depends(get_db)):
    name, base_url, model = _clean(payload.name, payload.base_url, payload.model)
    now = now_iso()
    count = db.scalar(select(AiProvider.id).limit(1))  # 第一个提供商自动设为默认
    make_default = bool(payload.is_default) or count is None
    if make_default:
        _clear_defaults(db)
    row = AiProvider(
        name=name,
        base_url=base_url,
        model=model,
        api_key=(payload.api_key or "").strip(),
        is_default=1 if make_default else 0,
        created_at=now,
        updated_at=now,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return _out(row)


@router.put("/providers/{provider_id}", response_model=ProviderOut)
def update_provider(provider_id: int, payload: ProviderUpdate, db: Session = Depends(get_db)):
    row = _get_or_404(db, provider_id)
    fields = payload.model_fields_set

    name, base_url, model = _clean(
        payload.name if "name" in fields else row.name,
        payload.base_url if "base_url" in fields else row.base_url,
        payload.model if "model" in fields else row.model,
    )
    row.name, row.base_url, row.model = name, base_url, model

    if payload.clear_key:
        row.api_key = ""
    elif "api_key" in fields and (payload.api_key or "").strip():
        # 空串/空白 = 保持原 Key 不变（编辑其他字段时不用重新粘一遍 Key）
        row.api_key = (payload.api_key or "").strip()

    if "is_default" in fields and payload.is_default is not None:
        if payload.is_default:
            _clear_defaults(db, except_id=row.id)
            row.is_default = 1
        else:
            row.is_default = 0

    row.updated_at = now_iso()
    db.commit()
    db.refresh(row)
    return _out(row)


@router.delete("/providers/{provider_id}", status_code=204)
def delete_provider(provider_id: int, db: Session = Depends(get_db)):
    row = _get_or_404(db, provider_id)
    was_default = bool(row.is_default)
    db.delete(row)
    db.flush()
    if was_default:
        # 删掉默认提供商后，把剩下最早加入的那个提为默认
        nxt = db.execute(select(AiProvider).order_by(AiProvider.id)).scalars().first()
        if nxt is not None:
            nxt.is_default = 1
    db.commit()
    return Response(status_code=204)


@router.post("/providers/{provider_id}/test", response_model=ProviderTestOut)
def test_provider(provider_id: int, db: Session = Depends(get_db)):
    row = _get_or_404(db, provider_id)
    cfg = llm.ProviderCfg(id=row.id, name=row.name, base_url=row.base_url, model=row.model, api_key=row.api_key or "")
    return llm.ping(cfg)
