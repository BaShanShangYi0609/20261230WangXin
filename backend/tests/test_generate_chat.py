"""阶段 3：教材生成（假 LLM 挡掉真实网络调用）、AI 对话细化问题。"""
import pytest

import app.services.llm as llm_mod
from helpers import make_docx, upload

SAMPLE_TEACHING = """```markdown
# 第1章 细胞呼吸

## 第1节 细胞呼吸的方式

### 知识点1：有氧呼吸

有氧呼吸是细胞在氧气参与下分解有机物、释放能量的过程。

> 图1-1 有氧呼吸三个阶段

### 本节小结

- 有氧呼吸需要氧气
- 产物是二氧化碳和水
```"""


def _setup_doc(client, tmp_path):
    p = make_docx(tmp_path / "cell.docx")
    r = upload(client, p)
    assert r.status_code == 201, r.text
    doc = r.json()
    nodes = client.get(f"/api/documents/{doc['id']}/tree").json()["nodes"]
    return doc, nodes


def test_teaching_without_key_returns_503_and_logs(client, tmp_path, monkeypatch):
    from app.config import settings

    monkeypatch.setattr(settings, "deepseek_api_key", "")
    doc, nodes = _setup_doc(client, tmp_path)

    r = client.post("/api/generate/teaching", json={"source": "node", "node_id": nodes[0]["id"]})
    assert r.status_code == 503, r.text
    assert r.json()["code"] == "LLM_NOT_CONFIGURED"


def test_teaching_validation(client, tmp_path, monkeypatch):
    from app.config import settings

    monkeypatch.setattr(settings, "deepseek_api_key", "sk-test")
    doc, nodes = _setup_doc(client, tmp_path)

    assert client.post("/api/generate/teaching", json={"source": "node"}).status_code == 400
    assert client.post("/api/generate/teaching", json={"source": "document"}).status_code == 400
    assert client.post("/api/generate/teaching", json={"source": "topic", "topic": "   "}).status_code == 400
    assert client.post("/api/generate/teaching", json={"source": "weird", "topic": "x"}).status_code == 400

    r = client.post("/api/generate/teaching", json={"source": "node", "node_id": 9999})
    assert r.status_code == 404 and r.json()["code"] == "NODE_NOT_FOUND"


def test_teaching_with_fake_llm_creates_textbook(client, tmp_path, monkeypatch):
    from app.config import settings

    monkeypatch.setattr(settings, "deepseek_api_key", "sk-test")
    calls = []

    def fake_chat(messages, **kwargs):
        calls.append(messages)
        return SAMPLE_TEACHING, {"model": "deepseek-v4-pro", "usage": {"total_tokens": 123}}

    monkeypatch.setattr(llm_mod, "chat_completion", fake_chat)
    doc, nodes = _setup_doc(client, tmp_path)

    # 1) 按节点生成
    r = client.post(
        "/api/generate/teaching",
        json={"source": "node", "node_id": nodes[0]["id"], "options": {"max_words": 1200, "grade": "高中"}},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["generation_id"] is not None
    md = body["textbook"]["markdown"]
    assert md.startswith("# 第1章 细胞呼吸")  # 外层 ```markdown 围栏已剥掉
    assert "```" not in md
    assert body["textbook"]["title"] == "第1章 细胞呼吸"
    assert body["textbook"]["source_node_id"] == nodes[0]["id"]
    assert body["textbook"]["doc_id"] == doc["id"]
    # prompt 骨架：system 是通用的学习资料角色，不再带科目 / 学段人设，user 里带素材
    sent = calls[0]
    assert sent[0]["role"] == "system" and "学习资料编写者" in sent[0]["content"]
    for banned in ("高中生物", "课本", "高中生物教材"):
        assert banned not in sent[0]["content"] and banned not in sent[1]["content"]
    assert "素材开始" in sent[1]["content"] and "第1章 细胞的基本结构" in sent[1]["content"]

    # 2) 按整份文档生成
    r = client.post("/api/generate/teaching", json={"source": "document", "doc_id": doc["id"]})
    assert r.status_code == 200, r.text

    # 3) 按自定义主题生成（可以带 doc_id 当参考目录）
    r = client.post(
        "/api/generate/teaching",
        json={"source": "topic", "topic": "细胞呼吸", "doc_id": doc["id"], "title": "我的呼吸章节"},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["textbook"]["title"] == "我的呼吸章节"
    assert "主题：细胞呼吸" in calls[-1][1]["content"]

    # 三次生成 → 3 份教材，都挂在同一文档下
    lst = client.get(f"/api/textbooks?doc_id={doc['id']}").json()
    assert len(lst["items"]) == 3


def test_llm_error_is_logged_and_raised(client, tmp_path, monkeypatch):
    from app.config import settings
    from app.errors import ApiError

    monkeypatch.setattr(settings, "deepseek_api_key", "sk-test")

    def boom(messages, **kwargs):
        raise ApiError("LLM_TIMEOUT", "模型响应超时", 504)

    monkeypatch.setattr(llm_mod, "chat_completion", boom)
    _, nodes = _setup_doc(client, tmp_path)

    r = client.post("/api/generate/teaching", json={"source": "node", "node_id": nodes[0]["id"]})
    assert r.status_code == 504
    assert r.json()["code"] == "LLM_TIMEOUT"
    # 没有生成出教材
    assert client.get("/api/textbooks").json()["items"] == []


def test_chat_refinement_flow(client, monkeypatch):
    from app.config import settings

    monkeypatch.setattr(settings, "deepseek_api_key", "sk-test")
    captured = []

    def fake_chat(messages, **kwargs):
        captured.append(messages)
        return "为了把描述写详细，请回答：1. 给谁看？2. 大概多长？", {"model": "deepseek-v4-pro", "usage": {}}

    monkeypatch.setattr(llm_mod, "chat_completion", fake_chat)

    assert client.post("/api/chat/messages", json={"content": "  "}).status_code == 400

    r = client.post("/api/chat/messages", json={"content": "我想做一份关于细胞呼吸的教材"})
    assert r.status_code == 201, r.text
    body = r.json()
    sid = body["session_id"]
    assert body["title"] == "我想做一份关于细胞呼吸的教材"
    assert body["user_message"]["role"] == "user"
    assert body["assistant_message"]["role"] == "assistant"
    assert "请回答" in body["assistant_message"]["content"]
    # 第一次调用：system 是细化助手，后面跟用户消息
    assert captured[0][0]["role"] == "system" and "问题细化助手" in captured[0][0]["content"]
    assert captured[0][-1] == {"role": "user", "content": "我想做一份关于细胞呼吸的教材"}

    # 会话列表与消息历史
    sessions = client.get("/api/chat/sessions").json()["items"]
    assert len(sessions) == 1 and sessions[0]["id"] == sid
    msgs = client.get(f"/api/chat/sessions/{sid}/messages").json()["messages"]
    assert [m["role"] for m in msgs] == ["user", "assistant"]

    # 第二轮：带上 session_id，历史消息要一起发给模型
    r = client.post("/api/chat/messages", json={"session_id": sid, "content": "给高中生看，2000 字左右"})
    assert r.status_code == 201, r.text
    assert len(captured[1]) == 4  # system + 2 条历史 + 新问题
    msgs = client.get(f"/api/chat/sessions/{sid}/messages").json()["messages"]
    assert len(msgs) == 4

    # 不存在的会话
    r = client.post("/api/chat/messages", json={"session_id": 9999, "content": "你好"})
    assert r.status_code == 404 and r.json()["code"] == "CHAT_SESSION_NOT_FOUND"

    assert client.delete(f"/api/chat/sessions/{sid}").status_code == 204
    assert client.get(f"/api/chat/sessions/{sid}/messages").status_code == 404
    assert client.get("/api/chat/sessions").json()["items"] == []
