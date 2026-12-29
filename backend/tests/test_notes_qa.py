"""阶段 6：原文笔记接口 + 预览注入 + 上下文 AI 问答 + 教材笔记样式。"""
import app.services.llm as llm_mod
from helpers import make_docx, upload


def _doc(client, tmp_path):
    r = upload(client, make_docx(tmp_path / "cell.docx"))
    assert r.status_code == 201, r.text
    return r.json()


def test_document_notes_crud_and_preview_injection(client, tmp_path):
    doc = _doc(client, tmp_path)
    doc_id = doc["id"]
    prev = client.get(f"/api/documents/{doc_id}/preview.html").text
    assert 'class="wl-note"' not in prev and 'class="wl-note-block"' not in prev

    # 参数校验
    assert client.post("/api/notes", json={"doc_id": doc_id, "quote": "x", "content": "  "}).status_code == 400
    assert client.post("/api/notes", json={"doc_id": 99999, "quote": "x", "content": "y"}).status_code == 404

    # 选中原文里的词加笔记（quote 是选中文字）
    r = client.post(
        "/api/notes",
        json={"doc_id": doc_id, "quote": "磷脂和蛋白质", "content": "磷脂双分子层是膜的基本骨架", "source": "ai"},
    )
    assert r.status_code == 201, r.text
    note = r.json()
    assert note["source"] == "ai" and note["doc_id"] == doc_id

    lst = client.get(f"/api/notes?doc_id={doc_id}").json()["items"]
    assert [n["id"] for n in lst] == [note["id"]]

    # 预览里动态注入：浅红小字楷体样式 + 笔记内容 + 放在选中文字所在段落里
    html = client.get(f"/api/documents/{doc_id}/preview.html").text
    assert 'class="wl-note"' in html
    assert f'data-note-id="{note["id"]}"' in html
    assert "磷脂双分子层是膜的基本骨架" in html
    assert ".wl-note{" in html and "KaiTi" in html
    # 笔记紧跟在原文那段（含「磷脂和蛋白质」的段落）附近
    para_pos = html.find("磷脂和蛋白质")
    note_pos = html.find("磷脂双分子层是膜的基本骨架")
    assert 0 < para_pos < note_pos and note_pos - para_pos < 200
    # 重复请求不会重复注入（每次都从磁盘原预览重新生成）
    html2 = client.get(f"/api/documents/{doc_id}/preview.html").text
    assert html2.count("磷脂双分子层是膜的基本骨架") == 1

    # quote 找不到时附到文末，不丢笔记
    r2 = client.post("/api/notes", json={"doc_id": doc_id, "quote": "原文里没有这句", "content": "兜底附在文末的笔记"})
    assert r2.status_code == 201
    html3 = client.get(f"/api/documents/{doc_id}/preview.html").text
    assert 'class="wl-note-block"' in html3 and "兜底附在文末的笔记" in html3

    # 改笔记内容 & 删除
    r = client.put(f"/api/notes/{note['id']}", json={"content": "改过的笔记"})
    assert r.status_code == 200 and r.json()["content"] == "改过的笔记"
    assert client.delete(f"/api/notes/{note['id']}").status_code == 204
    assert all(n["id"] != note["id"] for n in client.get(f"/api/notes?doc_id={doc_id}").json()["items"])
    html4 = client.get(f"/api/documents/{doc_id}/preview.html").text
    assert "改过的笔记" not in html4
    assert client.delete(f"/api/notes/{note['id']}").status_code == 404


def test_markdown_render_keeps_note_span_and_style(client):
    md = (
        "# 第1章 细胞呼吸\n\n"
        "有氧呼吸是细胞在氧气参与下分解有机物的过程。"
        '<span class="wl-note" title="笔记">✎ **注意**：这里指有氧呼吸</span>\n\n'
        "后续正文。\n"
    )
    r = client.post("/api/render/markdown", json={"markdown": md, "template": "biology", "title": "测试"})
    assert r.status_code == 200, r.text
    html = r.json()["html"]
    assert 'class="wl-note"' in html
    assert "这里指有氧呼吸" in html
    # 笔记样式：浅红、小字号、楷体
    assert ".wl-note{" in html and "#c95555" in html and "KaiTi" in html and "font-size:.84em" in html


def test_qa_ask_with_fake_llm_and_validation(client, monkeypatch):
    from app.config import settings

    monkeypatch.setattr(settings, "deepseek_api_key", "sk-test")
    captured = []

    def fake_chat(messages, **kwargs):
        captured.append(messages)
        return "细胞膜的基本支架是磷脂双分子层，蛋白质镶嵌其中。", {"model": "deepseek-v4-pro", "usage": {}}

    monkeypatch.setattr(llm_mod, "chat_completion", fake_chat)

    assert client.post("/api/qa/ask", json={"question": " ", "context": " "}).status_code == 400

    r = client.post(
        "/api/qa/ask",
        json={"context": "细胞膜主要由磷脂和蛋白质组成。", "question": "磷脂的作用是什么？"},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert "磷脂双分子层" in body["answer"]
    assert body["model"] == "deepseek-v4-pro"
    sent = captured[0]
    assert sent[0]["role"] == "system" and "学习答疑助手" in sent[0]["content"]
    assert "磷脂和蛋白质" in sent[1]["content"] and "磷脂的作用" in sent[1]["content"]

    # 不提问只选段：自动补一句「请解释这段内容」
    r = client.post("/api/qa/ask", json={"context": "光反应发生在类囊体薄膜"})
    assert r.status_code == 200, r.text
    assert "请解释这段内容" in captured[1][1]["content"]

    # 没有配置 AI → 503
    monkeypatch.setattr(settings, "deepseek_api_key", "")
    r = client.post("/api/qa/ask", json={"question": "你好"})
    assert r.status_code == 503 and r.json()["code"] == "LLM_NOT_CONFIGURED"
