"""模块笔记（教材 / 知识树 / 图 + 所属部分）与空回复重试回归。"""
import copy

import pytest

import app.services.llm as llm_mod
from helpers import make_docx, upload


def test_module_notes_store_target_part_and_show_in_document_preview(client, tmp_path):
    doc = upload(client, make_docx(tmp_path / "notes.docx")).json()
    doc_id = doc["id"]
    tb = client.post("/api/textbooks", json={"title": "测试讲义", "markdown": "# 章\n\n## 部分一\n正文\n", "doc_id": doc_id}).json()
    tree = client.post("/api/trees", json={"title": "测试树", "markdown": "# 树\n- 节点", "doc_id": doc_id}).json()
    diagram = client.post("/api/diagrams", json={"node_id": None, "textbook_id": tb["id"], "mermaid_source": "flowchart TD\n  A[开始] --> B[结束]"}).json()

    created = []
    for target_type, target_id, key, title in (
        ("textbook", tb["id"], "heading:1", "部分一"),
        ("tree", tree["id"], "n1", "节点"),
        ("diagram", diagram["id"], "node:A", "开始"),
        ("document", doc_id, "node:1", "第1章"),
    ):
        r = client.post(
            "/api/notes",
            json={
                "doc_id": doc_id, "content": f"{target_type} 的笔记", "quote": "正文片段",
                "target_type": target_type, "target_id": target_id, "section_key": key, "section_title": title,
            },
        )
        assert r.status_code == 201, r.text
        body = r.json()
        assert body["target_type"] == target_type and body["target_id"] == target_id
        assert body["section_key"] == key and body["section_title"] == title
        created.append(body)

    for target_type, target_id, key, _ in (
        ("textbook", tb["id"], "heading:1", ""), ("tree", tree["id"], "n1", ""),
        ("diagram", diagram["id"], "node:A", ""), ("document", doc_id, "node:1", ""),
    ):
        items = client.get(f"/api/notes?doc_id={doc_id}&target_type={target_type}&target_id={target_id}").json()["items"]
        assert [n["section_key"] for n in items] == [key]
    assert len(client.get(f"/api/notes?doc_id={doc_id}").json()["items"]) == 4

    # 原文预览里的笔记变成可折叠 details，并标出所属部分、仍放在命中段落附近。
    html = client.get(f"/api/documents/{doc_id}/preview.html").text
    assert '<details class="wl-note"' in html and "<summary>" in html
    assert created[-1]["content"] in html
    assert "第1章" in html
    # 其它模块的笔记不能被混进原文预览
    assert created[0]["content"] not in html and created[1]["content"] not in html

    # 可修改归属与内容
    nid = created[0]["id"]
    r = client.put(f"/api/notes/{nid}", json={"section_key": "heading:0", "section_title": "章", "content": "新内容"})
    assert r.status_code == 200 and r.json()["section_title"] == "章" and r.json()["content"] == "新内容"

    # 校验与归属
    assert client.post("/api/notes", json={"doc_id": doc_id, "content": "x", "target_type": "bogus"}).status_code == 400
    assert client.post("/api/notes", json={"doc_id": doc_id, "content": "x", "target_type": "diagram", "target_id": 99999}).status_code == 404
    other = upload(client, make_docx(tmp_path / "other.docx")).json()
    assert client.post("/api/notes", json={"doc_id": other["id"], "content": "x", "target_type": "textbook", "target_id": tb["id"]}).status_code == 400

    # 删除模块目标会清掉挂在该目标上的笔记
    assert client.delete(f"/api/diagrams/{diagram['id']}").status_code == 204
    assert client.get(f"/api/notes?doc_id={doc_id}&target_type=diagram&target_id={diagram['id']}").json()["items"] == []


class _FakeResponse:
    def __init__(self, content: str, finish_reason: str):
        self.status_code = 200
        self._content = content
        self._finish_reason = finish_reason

    def json(self):
        return {
            "model": "deepseek-flash",
            "usage": {"total_tokens": 10},
            "choices": [{"finish_reason": self._finish_reason, "message": {"content": self._content, "reasoning_content": "推理过程"}}],
        }


def _fake_httpx(monkeypatch, responses):
    import httpx

    calls = []

    class FakeClient:
        def __init__(self, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def post(self, url, json, headers):
            calls.append(copy.deepcopy(json))
            content, reason = responses[min(len(calls) - 1, len(responses) - 1)]
            return _FakeResponse(content, reason)

    monkeypatch.setattr(llm_mod.httpx, "Client", FakeClient)
    monkeypatch.setattr(llm_mod.time, "sleep", lambda _: None)
    return calls


def test_empty_llm_reply_retries_and_disables_thinking_for_deepseek(monkeypatch):
    cfg = llm_mod.ProviderCfg(id=1, name="DeepSeek", base_url="https://api.deepseek.com", model="deepseek-flash", api_key="sk-test")
    calls = _fake_httpx(monkeypatch, [("", "length"), ("正常回答", "stop")])
    content, meta = llm_mod.chat_completion([{"role": "user", "content": "hi"}], provider=cfg, max_tokens=100)
    assert content == "正常回答" and meta["attempts"] == 2
    assert len(calls) == 2 and "thinking" not in calls[0]
    assert calls[1]["thinking"] == {"type": "disabled"}


def test_empty_llm_reply_raises_after_retries(monkeypatch):
    cfg = llm_mod.ProviderCfg(id=1, name="DeepSeek", base_url="https://api.deepseek.com", model="deepseek-flash", api_key="sk-test")
    calls = _fake_httpx(monkeypatch, [("", "length")])
    with pytest.raises(llm_mod.ApiError) as exc:
        llm_mod.chat_completion([{"role": "user", "content": "hi"}], provider=cfg)
    assert exc.value.code == "LLM_EMPTY_REPLY" and len(calls) == 3


def test_empty_mermaid_reply_does_not_create_placeholder_diagram(client, tmp_path, monkeypatch):
    from app.config import settings

    monkeypatch.setattr(settings, "deepseek_api_key", "sk-test")
    monkeypatch.setattr(llm_mod, "chat_completion", lambda *a, **k: ("   ", {"model": "fake"}))
    r = client.post("/api/generate/mermaid", json={"source_text": "开始然后结束", "mermaid_type": "flowchart"})
    assert r.status_code == 502 and r.json()["code"] == "LLM_EMPTY_REPLY"
    assert client.get("/api/diagrams").json()["items"] == []


def test_diagram_name_new_and_doc_layer_list(client, tmp_path):
    doc = upload(client, make_docx(tmp_path / "layers.docx")).json()
    doc_id = doc["id"]
    first = client.post(
        "/api/diagrams",
        json={"doc_id": doc_id, "name": "主流程", "diagram_type": "flowchart", "mermaid_source": "flowchart TD\n  A[\"开始\"] --> B[\"结束\"]"},
    )
    assert first.status_code == 201, first.text
    d1 = first.json()
    assert d1["doc_id"] == doc_id and d1["name"] == "主流程"
    # 不传名字的新图自动编号命名，且能通过 doc_id 列出（不依赖节点或旧教材筛选）
    d2 = client.post(
        "/api/diagrams",
        json={"doc_id": doc_id, "diagram_type": "flowchart", "mermaid_source": "flowchart TD\n  A[\"开始\"] --> B[\"结束\"]"},
    ).json()
    assert d2["name"] == "流程图 2"
    seq = client.post(
        "/api/diagrams",
        json={"doc_id": doc_id, "diagram_type": "sequence", "mermaid_source": "sequenceDiagram\n  A->>B: 请求"},
    ).json()
    assert seq["name"] == "时序图 1"
    renamed = client.put(f"/api/diagrams/{d2['id']}", json={"name": "分支流程"})
    assert renamed.status_code == 200 and renamed.json()["name"] == "分支流程"
    listed = client.get(f"/api/diagrams?doc_id={doc_id}").json()["items"]
    assert {d["name"] for d in listed} == {"主流程", "分支流程", "时序图 1"}
    flow_before = [d for d in listed if d["diagram_type"] == "flowchart"]
    assert [d["id"] for d in flow_before] == [d1["id"], d2["id"]]
    # 右侧图层栏拖拽排序：保存顺序后刷新保持不变
    reordered = client.post(
        "/api/diagrams/reorder",
        json={"doc_id": doc_id, "diagram_type": "flowchart", "ids": [d2["id"], d1["id"]]},
    )
    assert reordered.status_code == 200, reordered.text
    assert [d["id"] for d in reordered.json()["items"]] == [d2["id"], d1["id"]]
    assert [d["name"] for d in reordered.json()["items"]] == ["分支流程", "主流程"]
    listed_after = [d for d in client.get(f"/api/diagrams?doc_id={doc_id}").json()["items"] if d["diagram_type"] == "flowchart"]
    assert [d["id"] for d in listed_after] == [d2["id"], d1["id"]]
    assert [d["sort_order"] for d in listed_after] == [1, 2]
    # 时序图与流程图的顺序互不影响
    assert client.get(f"/api/diagrams?doc_id={doc_id}").json()["items"][0]["diagram_type"] == "flowchart"
    assert len([d for d in client.get(f"/api/diagrams?doc_id={doc_id}").json()["items"] if d["diagram_type"] == "sequence"]) == 1
    # 不完整 / 重复的列表不能覆盖顺序
    assert client.post("/api/diagrams/reorder", json={"doc_id": doc_id, "diagram_type": "flowchart", "ids": [d2["id"]]}).status_code == 400
    assert client.post("/api/diagrams/reorder", json={"doc_id": doc_id, "diagram_type": "flowchart", "ids": [d2["id"], d2["id"]]}).status_code == 400
    # 别的资料看不到当前资料的图层
    other = upload(client, make_docx(tmp_path / "other-layers.docx")).json()
    assert client.get(f"/api/diagrams?doc_id={other['id']}").json()["items"] == []
