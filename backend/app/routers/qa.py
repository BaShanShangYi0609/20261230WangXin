"""上下文 AI 问答接口 /api/qa/ask：教材 / 原文里选中一段文字向 AI 提问，答案可一键插入为笔记。"""
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from ..config import settings
from ..db import get_db
from ..errors import ApiError
from ..models import GenerationLog
from ..schemas import AskOut, AskReq
from ..services import llm
from ..services.prompts import QA_SYSTEM
from ..utils import now_iso

router = APIRouter(prefix="/api/qa", tags=["qa"])

MAX_CONTEXT = 4000
MAX_QUESTION = 1000


@router.post("/ask", response_model=AskOut)
def ask(payload: AskReq, db: Session = Depends(get_db)):
    context = (payload.context or "").strip()[:MAX_CONTEXT]
    question = (payload.question or "").strip()[:MAX_QUESTION]
    if not context and not question:
        raise ApiError("VALIDATION_ERROR", "请先选中一段内容，或者填一个问题", 400)

    parts = []
    if context:
        parts.append(f"【选中的内容 / 上下文】\n{context}")
    parts.append(f"【问题】\n{question or '请解释这段内容的含义、作用和关键点。'}")
    messages = [
        {"role": "system", "content": QA_SYSTEM},
        {"role": "user", "content": "\n\n".join(parts)},
    ]
    prompt_text = llm.prompt_to_text(messages)
    model = settings.deepseek_model

    try:
        provider = llm.resolve_provider(db, payload.provider_id)
        model = provider.model
        answer, meta = llm.chat_completion(messages, provider=provider, temperature=0.3, max_tokens=1200)
    except ApiError as exc:
        db.add(
            GenerationLog(
                kind="qa",
                prompt=prompt_text[:8000],
                result="",
                model=model,
                status="error",
                error=f"{exc.code}: {exc.message}"[:500],
                created_at=now_iso(),
            )
        )
        db.commit()
        raise

    if not answer.strip():
        raise ApiError("LLM_ERROR", "模型返回了空回复，请重试", 502)

    final_model = str(meta.get("model") or model)
    db.add(
        GenerationLog(
            kind="qa",
            prompt=prompt_text[:8000],
            result=answer,
            model=final_model,
            status="ok",
            error=None,
            created_at=now_iso(),
        )
    )
    db.commit()
    return {"answer": answer, "model": final_model}
