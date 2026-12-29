"""回归：事务与锁、删除/重建不丢数据、深层导出与输入安全。"""

import pytest

import app.services.llm as llm_mod
from helpers import make_docx, upload


def _walk(nodes):
    for node in nodes:
        yield node
        yield from _walk(node.get("children") or [])


def test_chat_commits_user_message_before_waiting_for_model(client, monkeypatch):
    """请求模型期间不能占着 SQLite 写锁，否则其它保存接口会等锁超时。"""
    from app import db as db_mod
    from app.config import settings
    from app.models import Textbook

    monkeypatch.setattr(settings, "deepseek_api_key", "sk-test")

    def fake_chat(messages, **kwargs):
        other = db_mod.get_session_factory()()
        try:
            other.add(
                Textbook(
                    title="等模型时也能保存",
                    markdown="ok",
                    doc_id=None,
                    template="biology",
                    created_at="2026-01-01T00:00:00Z",
                    updated_at="2026-01-01T00:00:00Z",
                )
            )
            other.commit()
        finally:
            other.close()
        return "模型回答", {"model": "fake"}

    monkeypatch.setattr(llm_mod, "chat_completion", fake_chat)
    r = client.post("/api/chat/messages", json={"content": "在等模型时测试并发写入"})
    assert r.status_code == 201, r.text
    assert client.get("/api/textbooks").json()["items"][0]["title"] == "等模型时也能保存"
    messages = client.get(f"/api/chat/sessions/{r.json()['session_id']}/messages").json()["messages"]
    assert [m["role"] for m in messages] == ["user", "assistant"]


def test_document_delete_db_failure_keeps_files(client, tmp_path, monkeypatch):
    """数据库没删成功时不能先删磁盘文件。"""
    from app.db import get_session_factory
    from app.models import Document
    from app.routers.documents import _cleanup_doc
    from app.services import storage

    r = upload(client, make_docx(tmp_path / "keep.docx"))
    assert r.status_code == 201, r.text
    doc_id = r.json()["id"]
    original = storage.absolute_path(f"uploads/{doc_id}/original.docx")
    preview = storage.absolute_path(f"previews/{doc_id}.html")
    assert original.exists() and preview.exists()

    db = get_session_factory()()
    try:
        doc = db.get(Document, doc_id)
        with monkeypatch.context() as m:
            def fail_commit():
                raise RuntimeError("模拟数据库提交失败")

            m.setattr(db, "commit", fail_commit)
            with pytest.raises(RuntimeError):
                _cleanup_doc(db, doc)
        db.rollback()
    finally:
        db.close()

    assert original.exists() and preview.exists()
    assert client.get(f"/api/documents/{doc_id}").status_code == 200
    assert client.get(f"/api/documents/{doc_id}/preview.html").status_code == 200


def test_rebuild_keeps_manual_subtree_and_remaps_diagram_and_textbook(client, tmp_path):
    doc = upload(client, make_docx(tmp_path / "rebuild.docx")).json()
    doc_id = doc["id"]
    roots = client.get(f"/api/documents/{doc_id}/tree").json()["nodes"]
    chap = roots[0]
    section = chap["children"][0]
    old_section_id = section["id"]

    manual = client.post(
        "/api/nodes",
        json={"doc_id": doc_id, "parent_id": old_section_id, "title": "我的手工小节", "content": "不要删我"},
    ).json()
    grand = client.post(
        "/api/nodes", json={"doc_id": doc_id, "parent_id": manual["id"], "title": "手工子项"}
    ).json()
    top = client.post("/api/nodes", json={"doc_id": doc_id, "title": "顶层手工节点"}).json()
    diagram = client.post(
        "/api/diagrams",
        json={"node_id": old_section_id, "mermaid_source": "flowchart TD\n  A[细胞膜] --> B[磷脂]"},
    ).json()
    textbook = client.post(
        "/api/textbooks",
        json={"title": "来源关联教材", "markdown": "# 测试", "doc_id": doc_id, "source_node_id": old_section_id},
    ).json()

    r = client.post(f"/api/documents/{doc_id}/tree/rebuild")
    assert r.status_code == 200, r.text
    nodes = list(_walk(r.json()["nodes"]))
    by_id = {n["id"]: n for n in nodes}

    # 手工节点/孙节点都保留原 id，从规则父节点提升到根级并重新计算层级。
    assert by_id[manual["id"]]["title"] == "我的手工小节"
    assert by_id[manual["id"]]["parent_id"] is None
    assert by_id[manual["id"]]["level"] == 0
    assert by_id[manual["id"]]["content"] == "不要删我"
    assert by_id[grand["id"]]["parent_id"] == manual["id"]
    assert by_id[grand["id"]]["level"] == 1
    assert by_id[top["id"]]["parent_id"] is None

    new_section = next(n for n in nodes if n["title"] == section["title"] and n["id"] != old_section_id)
    assert new_section["source"] == "rule"
    assert new_section["anchor_value"] == section["anchor_value"]
    # 流程图和教材没有因为旧规则节点被删除而级联消失，而是跟随锚点挂到新规则节点。
    assert client.get(f"/api/diagrams/{diagram['id']}").json()["node_id"] == new_section["id"]
    assert client.get(f"/api/textbooks/{textbook['id']}").json()["source_node_id"] == new_section["id"]


def test_node_and_document_export_include_deep_descendants(client, tmp_path):
    doc = upload(client, make_docx(tmp_path / "deep.docx")).json()
    root = client.get(f"/api/documents/{doc['id']}/tree").json()["nodes"][0]
    child = client.post(
        "/api/nodes", json={"doc_id": doc["id"], "parent_id": root["id"], "title": "二级自建标题", "content": "二级正文"}
    ).json()
    deep_title = "三级深层标题哨兵"
    deep_text = "三级深层正文哨兵"
    client.post(
        "/api/nodes",
        json={"doc_id": doc["id"], "parent_id": child["id"], "title": deep_title, "content": deep_text},
    )

    for body in (
        {"scope": "node", "target_id": root["id"], "format": "html"},
        {"scope": "document", "target_id": doc["id"], "format": "html"},
    ):
        r = client.post("/api/export", json=body)
        assert r.status_code == 201, r.text
        html = client.get(r.json()["url"]).text
        assert "二级自建标题" in html and deep_title in html and deep_text in html
        assert "<h3>" in html


def test_delete_document_cleans_trees_exports_and_logs_but_keeps_textbooks(client, tmp_path):
    from sqlalchemy import func, select

    from app.db import get_session_factory
    from app.models import Export, GenerationLog

    doc = upload(client, make_docx(tmp_path / "cleanup.docx")).json()
    doc_id = doc["id"]
    node_id = client.get(f"/api/documents/{doc_id}/tree").json()["nodes"][0]["id"]
    textbook = client.post(
        "/api/textbooks", json={"title": "保留的教材", "markdown": "# 保留", "doc_id": doc_id}
    ).json()
    tree = client.post(
        "/api/trees", json={"title": "删除的知识树", "markdown": "# 树\n- 点", "doc_id": doc_id}
    ).json()
    exports = []
    for body in (
        {"scope": "tree", "target_id": tree["id"], "template": "tree", "format": "html"},
        {"scope": "textbook", "target_id": textbook["id"], "format": "html"},
        {"scope": "node", "target_id": node_id, "format": "html"},
        {"scope": "document", "target_id": doc_id, "format": "html"},
    ):
        r = client.post("/api/export", json=body)
        assert r.status_code == 201, r.text
        exports.append(r.json()["url"])

    r = client.delete(f"/api/documents/{doc_id}")
    assert r.status_code == 204, r.text
    assert client.get(f"/api/documents/{doc_id}").status_code == 404
    assert client.get(f"/api/trees/{tree['id']}").status_code == 404
    for url in exports:
        assert client.get(url).status_code == 404
    # 已有设计：教材保留并解除与已删文档的关联。
    saved = client.get(f"/api/textbooks/{textbook['id']}").json()
    assert saved["doc_id"] is None
    db = get_session_factory()()
    try:
        assert db.scalar(select(func.count()).select_from(Export)) == 0
        assert db.scalar(select(func.count()).select_from(GenerationLog)) == 0
    finally:
        db.close()


def test_deleting_tree_or_textbook_removes_its_export_file(client):
    tree = client.post("/api/trees", json={"title": "独立知识树", "markdown": "# 树\n- 点"}).json()
    tb = client.post("/api/textbooks", json={"title": "独立教材", "markdown": "# 教材"}).json()
    tree_export = client.post(
        "/api/export", json={"scope": "tree", "target_id": tree["id"], "template": "tree", "format": "html"}
    ).json()
    tb_export = client.post(
        "/api/export", json={"scope": "textbook", "target_id": tb["id"], "format": "md"}
    ).json()
    assert client.get(tree_export["url"]).status_code == 200
    assert client.get(tb_export["url"]).status_code == 200

    assert client.delete(f"/api/trees/{tree['id']}").status_code == 204
    assert client.get(tree_export["url"]).status_code == 404
    assert client.get(tb_export["url"]).status_code == 200
    assert client.delete(f"/api/textbooks/{tb['id']}").status_code == 204
    assert client.get(tb_export["url"]).status_code == 404


def test_markdown_render_and_html_export_strip_active_content(client):
    md = """
# 净化测试

**加粗保留**，[安全链接](https://example.com)。

<span class="wl-note" title="笔记">✎ 这是一条笔记</span>

<script>window.__pwned = 1</script>
<img src="https://example.com/a.png" alt="图片" onerror="alert(1)">
<iframe srcdoc="<script>alert(2)</script>"></iframe>
<a href="java&#x09;script:alert(3)">坏链接</a>
<div style="background:url(javascript:alert(4))">样式</div>
<svg onload="alert(5)"><circle></circle></svg>
<img src="x" onerror="alert(6)">
"""
    html = client.post("/api/render/markdown", json={"markdown": md, "title": "安全"}).json()["html"]
    lowered = html.lower()
    for bad in ("<script", "<iframe", "<svg", "onerror", "onload", "javascript:", "background:url"):
        assert bad not in lowered
    assert "window.__pwned" not in html
    assert "<strong>加粗保留</strong>" in html
    assert 'href="https://example.com"' in html
    assert 'src="https://example.com/a.png"' in html
    assert 'class="wl-note"' in html and "这是一条笔记" in html

    tb = client.post("/api/textbooks", json={"title": "安全教材", "markdown": md}).json()
    r = client.post("/api/export", json={"scope": "textbook", "target_id": tb["id"], "format": "html"})
    exported = client.get(r.json()["url"]).text.lower()
    assert "<script" not in exported and "onerror" not in exported and "javascript:" not in exported
    assert 'class="wl-note"' in exported
    printed = client.get(f"/api/textbooks/{tb['id']}/print").text.lower()
    assert "window.__pwned" not in printed and "onerror" not in printed


def test_env_files_are_not_treated_as_uploadable_code(client, tmp_path):
    from app.services.storage import is_code_path

    for path in (".env", ".env.local", "config/.env.production", "config/prod.env", ".env.example"):
        assert not is_code_path(path), path
    # 不能误伤正常源码
    assert is_code_path("env.py") and is_code_path("src/environment.ts") and is_code_path("main.py")

    secret = "sk-must-not-leave-this-machine"
    r = client.post(
        "/api/documents/upload-folder",
        files=[
            ("files", ("demo/main.py", b"print('hello')\n", "text/plain")),
            ("files", ("demo/prod.env", f"OPENAI_API_KEY={secret}\n".encode(), "text/plain")),
            ("files", ("demo/.env.example", b"EXAMPLE_ONLY=1\n", "text/plain")),
        ],
        data={"paths": '["demo/main.py", "demo/prod.env", "demo/.env.example"]', "folder_name": "demo"},
    )
    assert r.status_code == 201, r.text
    preview = client.get(r.json()["preview_url"]).text
    assert "print" in preview and secret not in preview and "EXAMPLE_ONLY" not in preview
    # 单独当代码文件传 .env 也不允许
    env_file = tmp_path / "prod.env"
    env_file.write_text(f"SECRET={secret}\n", encoding="utf-8")
    r = upload(client, env_file)
    assert r.status_code == 400 and r.json()["code"] == "UNSUPPORTED_FILE_TYPE"
