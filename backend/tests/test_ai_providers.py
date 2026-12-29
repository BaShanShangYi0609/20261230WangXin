"""阶段 3.5：用户自配 AI 提供商（多 AI 接入、Key 打码、默认切换、连通测试、与生成/对话联动）。"""
import app.services.llm as llm_mod
from helpers import make_docx, upload


def test_provider_crud_mask_default_and_health(client, monkeypatch):
    from app.config import settings

    monkeypatch.setattr(settings, "deepseek_api_key", "")

    body = client.get("/api/ai/providers").json()
    assert body == {"items": [], "default_id": None, "env_fallback": False}
    assert client.get("/api/health").json()["llm_configured"] is False

    # 校验
    assert client.post("/api/ai/providers", json={"name": "", "base_url": "https://x", "model": "m"}).status_code == 400
    assert client.post("/api/ai/providers", json={"name": "x", "base_url": "ftp://x", "model": "m"}).status_code == 400
    assert client.post("/api/ai/providers", json={"name": "x", "base_url": "https://x", "model": "  "}).status_code == 400

    # 创建第一个：自动成为默认；Key 只回打码串
    r = client.post(
        "/api/ai/providers",
        json={"name": "DeepSeek", "base_url": "https://api.deepseek.com/", "model": "deepseek-v4-pro", "api_key": "sk-1234567890abcdef"},
    )
    assert r.status_code == 201, r.text
    p1 = r.json()
    assert p1["is_default"] is True
    assert p1["has_key"] is True
    assert p1["api_key_hint"] == "sk-…cdef"
    assert p1["base_url"] == "https://api.deepseek.com"  # 尾部斜杠去掉
    assert "api_key" not in p1 and "sk-1234567890abcdef" not in r.text

    # 第二个设为默认：第一个自动取消
    r = client.post(
        "/api/ai/providers",
        json={"name": "Kimi", "base_url": "https://api.moonshot.cn/v1", "model": "moonshot-v1-8k", "api_key": "sk-kimi-0000aaaa", "is_default": True},
    )
    assert r.status_code == 201, r.text
    p2 = r.json()
    assert p2["is_default"] is True and p2["api_key_hint"] == "sk-…aaaa"

    lst = client.get("/api/ai/providers").json()
    assert lst["default_id"] == p2["id"]
    assert [p["is_default"] for p in lst["items"]] == [False, True]
    assert "sk-kimi-0000aaaa" not in str(lst)
    assert client.get("/api/health").json()["llm_configured"] is True
    assert client.get("/api/config").json()["llm_configured"] is True

    # 更新时 api_key 传空串 = 保持原 Key；clear_key=true 才清空
    r = client.put(f"/api/ai/providers/{p1['id']}", json={"model": "deepseek-v4-flash", "api_key": "   "})
    assert r.status_code == 200, r.text
    assert r.json()["model"] == "deepseek-v4-flash"
    assert r.json()["api_key_hint"] == "sk-…cdef"
    assert r.json()["has_key"] is True

    r = client.put(f"/api/ai/providers/{p1['id']}", json={"is_default": True})
    assert r.status_code == 200 and r.json()["is_default"] is True
    assert client.get("/api/ai/providers").json()["default_id"] == p1["id"]

    # 校验失败不落库
    assert client.put(f"/api/ai/providers/{p1['id']}", json={"base_url": "not-a-url"}).status_code == 400

    # 清空 Key
    r = client.put(f"/api/ai/providers/{p2['id']}", json={"clear_key": True})
    assert r.json()["has_key"] is False and r.json()["api_key_hint"] == ""

    # 删除默认提供商 → 剩下的自动提为默认
    assert client.delete(f"/api/ai/providers/{p1['id']}").status_code == 204
    lst = client.get("/api/ai/providers").json()
    assert len(lst["items"]) == 1
    assert lst["items"][0]["id"] == p2["id"] and lst["items"][0]["is_default"] is True
    assert lst["default_id"] == p2["id"]

    assert client.delete("/api/ai/providers/9999").status_code == 404
    assert client.put("/api/ai/providers/9999", json={"name": "x"}).status_code == 404
    assert client.post("/api/ai/providers/9999/test").status_code == 404


def test_env_fallback_when_no_db_provider(client, monkeypatch):
    from app.config import settings

    monkeypatch.setattr(settings, "deepseek_api_key", "sk-env-only-key-9999")
    body = client.get("/api/ai/providers").json()
    assert body["items"] == [] and body["env_fallback"] is True
    assert client.get("/api/health").json()["llm_configured"] is True


def test_provider_connectivity_test_endpoint(client, monkeypatch):
    from app.config import settings

    monkeypatch.setattr(settings, "deepseek_api_key", "")
    p = client.post(
        "/api/ai/providers",
        json={"name": "Ollama 本地", "base_url": "http://127.0.0.1:11434/v1", "model": "qwen2.5:7b", "api_key": ""},
    ).json()
    assert p["has_key"] is False

    seen = {}

    def fake_ok(messages, **kwargs):
        seen.update(kwargs)
        return "正常", {"model": "qwen2.5:7b", "usage": {}, "provider": kwargs["provider"].name}

    monkeypatch.setattr(llm_mod, "chat_completion", fake_ok)
    r = client.post(f"/api/ai/providers/{p['id']}/test")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["ok"] is True and body["message"] == "正常" and body["model"] == "qwen2.5:7b"
    assert body["latency_ms"] is not None and body["latency_ms"] >= 0
    # 用的是这个提供商自己的 base_url / model，空 Key 不发 Authorization
    assert seen["provider"].base_url == "http://127.0.0.1:11434/v1"
    assert seen["provider"].api_key == ""

    # 失败也不抛 500，返回 ok=false + 中文原因
    from app.errors import ApiError

    def fake_fail(messages, **kwargs):
        raise ApiError("LLM_ERROR", "Ollama 本地 返回错误（HTTP 401）：invalid api key", 502)

    monkeypatch.setattr(llm_mod, "chat_completion", fake_fail)
    r = client.post(f"/api/ai/providers/{p['id']}/test")
    assert r.status_code == 200
    body = r.json()
    assert body["ok"] is False and "invalid api key" in body["message"] and body["model"] is None


def test_generation_and_chat_use_selected_provider(client, tmp_path, monkeypatch):
    """生成教材和对话都能指定 provider_id；不指定就用默认那个。"""
    from app.config import settings

    monkeypatch.setattr(settings, "deepseek_api_key", "")
    p_a = client.post(
        "/api/ai/providers",
        json={"name": "AI-A", "base_url": "https://a.example.com/v1", "model": "model-a", "api_key": "sk-aaaa-1111"},
    ).json()
    p_b = client.post(
        "/api/ai/providers",
        json={"name": "AI-B", "base_url": "https://b.example.com/v1", "model": "model-b", "api_key": "sk-bbbb-2222", "is_default": True},
    ).json()

    used = []

    def fake_chat(messages, **kwargs):
        used.append(kwargs["provider"])
        return "# 第1章 测试\n\n## 第1节 小节\n\n### 知识点1：甲\n\n正文。", {"model": kwargs["provider"].model, "usage": {}}

    monkeypatch.setattr(llm_mod, "chat_completion", fake_chat)

    # 上传一份 docx 供按主题生成
    p = make_docx(tmp_path / "cell.docx")
    doc = upload(client, p).json()

    # 不传 provider_id → 用默认 AI-B
    r = client.post("/api/generate/teaching", json={"source": "topic", "topic": "细胞呼吸", "doc_id": doc["id"]})
    assert r.status_code == 200, r.text
    assert used[-1].name == "AI-B" and used[-1].model == "model-b"

    # 指定 provider_id → 用 AI-A
    r = client.post(
        "/api/generate/teaching",
        json={"source": "topic", "topic": "光合作用", "doc_id": doc["id"], "provider_id": p_a["id"]},
    )
    assert r.status_code == 200, r.text
    assert used[-1].name == "AI-A" and used[-1].model == "model-a" and used[-1].api_key == "sk-aaaa-1111"

    # 不存在的 provider_id → 404 PROVIDER_NOT_FOUND，且不产出教材
    r = client.post("/api/generate/teaching", json={"source": "topic", "topic": "x", "provider_id": 9999})
    assert r.status_code == 404 and r.json()["code"] == "PROVIDER_NOT_FOUND"

    # 对话指定 AI-A
    def fake_chat_reply(messages, **kwargs):
        used.append(kwargs["provider"])
        return "请补充：给谁看？", {"model": kwargs["provider"].model, "usage": {}}

    monkeypatch.setattr(llm_mod, "chat_completion", fake_chat_reply)
    r = client.post("/api/chat/messages", json={"content": "我想做一份教材", "provider_id": p_a["id"]})
    assert r.status_code == 201, r.text
    assert used[-1].name == "AI-A"
    # 传了 provider_id 但会话里仍是默认 B 的话不影响
    assert p_b["id"] != p_a["id"]
