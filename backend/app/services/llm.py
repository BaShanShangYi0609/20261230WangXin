"""AI 文本模型客户端（OpenAI 兼容 /chat/completions）。

支持多个用户自配的 AI 提供商（DeepSeek / OpenAI / Kimi / 通义 / 智谱 / 硅基流动 / Ollama 本地 等，
只要兼容 OpenAI 的 /chat/completions 即可）。Key 只在后端数据库里，接口只回末 4 位，前端永远拿不到明文。
没配数据库提供商时，仍然兼容老办法：backend/.env 里的 DEEPSEEK_API_KEY。
"""
import time
from dataclasses import dataclass

import httpx
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..config import settings
from ..errors import ApiError


@dataclass
class ProviderCfg:
    id: int | None
    name: str
    base_url: str
    model: str
    api_key: str


def mask_key(key: str) -> str:
    """打码：只保留前 3 位和末 4 位，如 sk-…cdef。"""
    k = (key or "").strip()
    if not k:
        return ""
    if len(k) <= 8:
        return "****"
    return f"{k[:3]}…{k[-4:]}"


def is_configured(db: Session) -> bool:
    """有没有可用的 AI：数据库里至少一个提供商，或 .env 里填了 Key。"""
    from ..models import AiProvider

    if db.scalar(select(func.count()).select_from(AiProvider)):
        return True
    return bool(settings.deepseek_api_key.strip())


def resolve_provider(db: Session, provider_id: int | None = None) -> ProviderCfg:
    """按 provider_id → 默认提供商 → 第一个提供商 → .env DeepSeek 的顺序解析；都没有就抛 503。"""
    from ..models import AiProvider

    row = None
    if provider_id is not None:
        row = db.get(AiProvider, provider_id)
        if row is None:
            raise ApiError("PROVIDER_NOT_FOUND", f"AI 提供商 {provider_id} 不存在，请到「AI 设置」里检查", 404)
    else:
        row = db.execute(
            select(AiProvider).where(AiProvider.is_default == 1).order_by(AiProvider.id)
        ).scalars().first()
        if row is None:
            row = db.execute(select(AiProvider).order_by(AiProvider.id)).scalars().first()

    if row is not None:
        return ProviderCfg(
            id=row.id, name=row.name, base_url=row.base_url, model=row.model, api_key=row.api_key or ""
        )
    if settings.deepseek_api_key.strip():
        return ProviderCfg(
            id=None,
            name="DeepSeek（.env）",
            base_url=settings.deepseek_base_url,
            model=settings.deepseek_model,
            api_key=settings.deepseek_api_key,
        )
    raise ApiError(
        "LLM_NOT_CONFIGURED",
        "还没有配置 AI：点页面右上角「AI 设置」添加一个提供商并填入 API Key（或者在 backend/.env 里填 DEEPSEEK_API_KEY）",
        503,
    )


def chat_completion(
    messages: list[dict],
    *,
    provider: ProviderCfg,
    temperature: float = 0.5,
    max_tokens: int | None = None,
    timeout: float | None = None,
    extra_body: dict | None = None,
    retry_empty: bool = True,
) -> tuple[str, dict]:
    """返回 (模型回复文本, 元信息{model, usage, provider, provider_id})。失败统一抛 ApiError。

    timeout 不传就用 .env 的 DEEPSEEK_TIMEOUT（默认 180 秒，给长文生成留足时间）；
    连通测试这类小请求传个短值，免得用户干等 3 分钟。
    extra_body 用来透传各家自己的私有参数（如 DeepSeek 的 thinking 开关）。
    """
    url = provider.base_url.rstrip("/") + "/chat/completions"
    payload: dict = {
        "model": provider.model,
        "messages": messages,
        "temperature": temperature,
        "stream": False,
    }
    if max_tokens:
        payload["max_tokens"] = max_tokens
    if extra_body:
        payload.update(extra_body)

    headers = {"Content-Type": "application/json"}
    if (provider.api_key or "").strip():
        headers["Authorization"] = f"Bearer {provider.api_key.strip()}"

    wait = timeout if timeout is not None else float(settings.deepseek_timeout)
    # 空回复通常是一次性的推理/网络抖动：自动重试，而不是把空串交给上层。
    # 官方 DeepSeek 若没显式指定 thinking，重试时关闭思考，避免推理内容耗完 token 后没有最终回答。
    max_attempts = (2 if payload.get("thinking") else 3) if retry_empty else 1
    finish_reason: str | None = None
    reasoning_only = False
    meta: dict = {}
    with httpx.Client(timeout=httpx.Timeout(wait, connect=15.0)) as client:
        for attempt in range(max_attempts):
            try:
                resp = client.post(url, json=payload, headers=headers)
            except httpx.TimeoutException as exc:
                raise ApiError(
                    "LLM_TIMEOUT",
                    f"模型响应超时（超过 {int(wait)} 秒），可以重试，或把生成范围调小一点",
                    504,
                ) from exc
            except httpx.HTTPError as exc:
                raise ApiError("LLM_ERROR", f"连不上 {provider.name}（{provider.base_url}）：{exc}", 502) from exc

            if resp.status_code >= 400:
                msg = ""
                try:
                    msg = str(resp.json().get("error", {}).get("message") or "")
                except Exception:
                    msg = resp.text[:200]
                hint = ""
                if resp.status_code in (401, 403):
                    hint = "（检查一下 API Key 是否正确、是否有权限）"
                raise ApiError("LLM_ERROR", f"{provider.name} 返回错误（HTTP {resp.status_code}）{hint}：{msg}", 502)

            try:
                data = resp.json()
                choice = data["choices"][0]
                message = choice["message"] or {}
                content = message.get("content") or ""
            except Exception as exc:
                raise ApiError("LLM_ERROR", f"{provider.name} 返回的数据格式不符合预期", 502) from exc

            meta = {
                "model": data.get("model") or provider.model,
                "usage": data.get("usage") or {},
                "provider": provider.name,
                "provider_id": provider.id,
            }
            if content.strip():
                meta["attempts"] = attempt + 1
                return content.strip(), meta

            finish_reason = choice.get("finish_reason")
            reasoning_only = bool(message.get("reasoning_content"))
            if attempt < max_attempts - 1:
                if "deepseek" in provider.base_url.lower() and "thinking" not in payload:
                    payload["thinking"] = {"type": "disabled"}
                time.sleep(0.35 * (attempt + 1))

    detail = f"finish_reason={finish_reason or 'unknown'}"
    if reasoning_only:
        detail += "，只返回了推理内容，没有最终回答"
    raise ApiError(
        "LLM_EMPTY_REPLY",
        f"{provider.name} 连续 {max_attempts} 次返回空内容（{detail}），已停止本次生成，请稍后重试。",
        502,
    )


def prompt_to_text(messages: list[dict]) -> str:
    """把 messages 摊平成一段文本，存 generation_logs.prompt 用。"""
    return "\n\n".join(f"[{m.get('role')}]\n{m.get('content')}" for m in messages)


def ping(provider: ProviderCfg) -> dict:
    """连通性测试：发一句最短的话，返回 {ok, message, model, latency_ms}。永远不抛异常。

    用 30 秒短超时：flash 这类非思考模型 1~3 秒就该回；pro 是思考模式，
    也要 10~30 秒；超过 30 秒基本就是网络问题，早点报错别让用户干等。
    """
    started = time.perf_counter()
    try:
        # DeepSeek 的 v4 系模型默认开着「思考模式」，测试没必要等它想；
        # 只对 DeepSeek 域名关闭思考，别把私有参数发给其它厂商
        extra = None
        if "deepseek" in provider.base_url.lower():
            extra = {"thinking": {"type": "disabled"}}
        reply, meta = chat_completion(
            [{"role": "user", "content": "只回复两个字：正常"}],
            provider=provider,
            temperature=0,
            max_tokens=32,
            timeout=30.0,
            extra_body=extra,
            retry_empty=False,
        )
        ms = int((time.perf_counter() - started) * 1000)
        return {"ok": True, "message": reply[:80] or "（空回复，但接口可用）", "model": meta.get("model"), "latency_ms": ms}
    except ApiError as exc:
        ms = int((time.perf_counter() - started) * 1000)
        return {"ok": False, "message": exc.message, "model": None, "latency_ms": ms}
    except Exception as exc:  # 理论上走不到，兜底不让测试接口 500
        ms = int((time.perf_counter() - started) * 1000)
        return {"ok": False, "message": f"测试失败：{exc}", "model": None, "latency_ms": ms}
