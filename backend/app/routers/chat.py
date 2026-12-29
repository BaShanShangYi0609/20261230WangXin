"""AI 对话接口 /api/chat/*：「问题细化助手」的会话与消息。

用户先用一句话描述需求，AI 反问澄清，信息够了以后输出一段「细化后的描述」，
前端可以把那段描述一键带入教材主题 / 流程图输入框。
"""
from fastapi import APIRouter, Depends, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import settings
from ..db import get_db
from ..errors import ApiError
from ..models import ChatMessage, ChatSession, GenerationLog
from ..schemas import ChatMessageOut, ChatMessagesOut, ChatSendOut, ChatSendReq, ChatSessionList, ChatSessionOut
from ..ser import chat_message_out, chat_session_out
from ..services import llm
from ..services.prompts import CHAT_SYSTEM
from ..utils import clip, now_iso

router = APIRouter(prefix="/api/chat", tags=["chat"])

HISTORY_LIMIT = 20


def _session_or_404(db: Session, session_id: int) -> ChatSession:
    s = db.get(ChatSession, session_id)
    if s is None:
        raise ApiError("CHAT_SESSION_NOT_FOUND", f"会话 {session_id} 不存在", 404)
    return s


@router.get("/sessions", response_model=ChatSessionList, response_model_exclude_none=True)
def list_sessions(db: Session = Depends(get_db)):
    rows = db.execute(
        select(ChatSession).order_by(ChatSession.updated_at.desc(), ChatSession.id.desc()).limit(30)
    ).scalars().all()
    return {"items": [chat_session_out(s) for s in rows]}


@router.get("/sessions/{session_id}/messages", response_model=ChatMessagesOut)
def list_messages(session_id: int, db: Session = Depends(get_db)):
    _session_or_404(db, session_id)
    rows = db.execute(
        select(ChatMessage).where(ChatMessage.session_id == session_id).order_by(ChatMessage.id.asc())
    ).scalars().all()
    return {"session_id": session_id, "messages": [chat_message_out(m) for m in rows]}


@router.delete("/sessions/{session_id}", status_code=204)
def delete_session(session_id: int, db: Session = Depends(get_db)):
    s = _session_or_404(db, session_id)
    db.delete(s)  # chat_messages 通过外键级联删除
    db.commit()
    return Response(status_code=204)


@router.post("/messages", response_model=ChatSendOut, status_code=201)
def send_message(payload: ChatSendReq, db: Session = Depends(get_db)):
    content = (payload.content or "").strip()
    if not content:
        raise ApiError("VALIDATION_ERROR", "消息内容不能为空", 400)
    if len(content) > 4000:
        raise ApiError("VALIDATION_ERROR", "单条消息请控制在 4000 字以内", 400)

    now = now_iso()
    if payload.session_id is not None:
        session = _session_or_404(db, payload.session_id)
    else:
        session = ChatSession(title=clip(content, 30) or "新对话", created_at=now, updated_at=now)
        db.add(session)
        db.flush()

    user_msg = ChatMessage(session_id=session.id, role="user", content=content, created_at=now)
    db.add(user_msg)
    db.flush()
    # 先把用户消息提交，释放 SQLite 写锁后再去请求模型。
    # 模型调用可能持续几十秒；如果此时还占着写事务，后台自动保存等其它写接口会等锁超时。
    db.commit()

    # 取最近 N 条（包含刚存的这条）拼成对话历史
    rows = db.execute(
        select(ChatMessage)
        .where(ChatMessage.session_id == session.id)
        .order_by(ChatMessage.id.desc())
        .limit(HISTORY_LIMIT)
    ).scalars().all()
    rows = list(reversed(rows))
    messages = [{"role": "system", "content": CHAT_SYSTEM}] + [
        {"role": m.role, "content": m.content} for m in rows
    ]
    prompt_text = llm.prompt_to_text(messages)
    model = settings.deepseek_model

    try:
        # 解析要用的 AI：请求里指定的 provider_id → 默认提供商 → .env DeepSeek
        provider = llm.resolve_provider(db, payload.provider_id)
        model = provider.model
        reply, meta = llm.chat_completion(messages, provider=provider, temperature=0.6, max_tokens=1500)
    except ApiError as exc:
        # 调用失败：用户消息仍然保留在会话里，再记一条失败日志
        db.add(
            GenerationLog(
                kind="chat",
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

    if not reply.strip():
        raise ApiError("LLM_ERROR", "模型返回了空回复，请重试", 502)

    asst_at = now_iso()
    asst_msg = ChatMessage(session_id=session.id, role="assistant", content=reply, created_at=asst_at)
    db.add(asst_msg)
    db.flush()
    session.updated_at = asst_at
    db.add(
        GenerationLog(
            kind="chat",
            prompt=prompt_text[:8000],
            result=reply,
            model=str(meta.get("model") or model),
            status="ok",
            error=None,
            created_at=asst_at,
        )
    )
    db.commit()
    db.refresh(user_msg)
    db.refresh(asst_msg)
    db.refresh(session)
    return {
        "session_id": session.id,
        "title": session.title,
        "user_message": chat_message_out(user_msg),
        "assistant_message": chat_message_out(asst_msg),
    }
