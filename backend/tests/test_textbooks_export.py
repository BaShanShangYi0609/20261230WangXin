"""阶段 3：教材 CRUD、Markdown 渲染、导出 HTML、打印视图。"""
from urllib.parse import unquote

from helpers import make_docx, upload

SAMPLE_MD = """# 第1章 细胞的基本结构

## 第1节 细胞膜

### 知识点1：细胞膜的成分

细胞膜主要由磷脂和蛋白质组成。

> 图1-1 细胞膜的结构模型

### 本节小结

- 细胞膜由磷脂和蛋白质构成
- 细胞膜控制物质进出
"""


def _setup(client, tmp_path):
    p = make_docx(tmp_path / "cell.docx")
    r = upload(client, p)
    assert r.status_code == 201, r.text
    doc = r.json()
    tree = client.get(f"/api/documents/{doc['id']}/tree").json()["nodes"]
    return doc, tree


def test_textbook_crud_and_render(client, tmp_path):
    doc, _ = _setup(client, tmp_path)

    r = client.post("/api/textbooks", json={"title": "细胞教材", "markdown": SAMPLE_MD, "doc_id": doc["id"]})
    assert r.status_code == 201, r.text
    tb = r.json()
    tb_id = tb["id"]
    assert tb["template"] == "biology"

    lst = client.get(f"/api/textbooks?doc_id={doc['id']}").json()
    assert len(lst["items"]) == 1 and lst["items"][0]["id"] == tb_id

    r = client.put(f"/api/textbooks/{tb_id}", json={"title": "细胞教材（修订）", "markdown": "# 第1章 改\n\n正文"})
    assert r.status_code == 200, r.text
    assert r.json()["title"] == "细胞教材（修订）"
    assert r.json()["markdown"].startswith("# 第1章 改")
    # 没传的字段不被动
    assert r.json()["doc_id"] == doc["id"]

    assert client.put(f"/api/textbooks/{tb_id}", json={"template": "bogus"}).status_code == 400
    assert client.put(f"/api/textbooks/{tb_id}", json={"title": "  "}).status_code == 400

    # Markdown 渲染：套了教材 CSS；整篇包在 ```markdown 围栏里也能剥掉
    r = client.post(
        "/api/render/markdown",
        json={"markdown": "```markdown\n" + SAMPLE_MD + "\n```", "template": "biology"},
    )
    assert r.status_code == 200, r.text
    html = r.json()["html"]
    assert "<h1>第1章 细胞的基本结构</h1>" in html
    assert "知识点1：细胞膜的成分" in html
    assert 'class="paper"' in html and "tb-biology" in html
    assert "```" not in html

    r = client.post("/api/render/markdown", json={"markdown": "# x", "template": "nope"})
    assert r.status_code == 400

    assert client.delete(f"/api/textbooks/{tb_id}").status_code == 204
    assert client.get(f"/api/textbooks/{tb_id}").status_code == 404


def test_export_html_pdf_hint_and_print_view(client, tmp_path):
    doc, tree = _setup(client, tmp_path)
    tb = client.post(
        "/api/textbooks", json={"title": "第1章 细胞", "markdown": SAMPLE_MD, "doc_id": doc["id"]}
    ).json()

    # 导出 HTML
    r = client.post("/api/export", json={"scope": "textbook", "target_id": tb["id"], "format": "html"})
    assert r.status_code == 201, r.text
    out = r.json()
    assert out["format"] == "html" and out["filename"].endswith(".html")
    assert out["url"] == f"/api/exports/{out['export_id']}/file"

    dl = client.get(out["url"])
    assert dl.status_code == 200
    assert "attachment" in dl.headers["content-disposition"]
    assert "UTF-8''" in dl.headers["content-disposition"]
    assert unquote(dl.headers["content-disposition"].split("filename*=UTF-8''")[1]).endswith(".html")
    assert "<h1>第1章 细胞的基本结构</h1>" in dl.text
    assert dl.text.strip().startswith("<!doctype html>")

    # 导出 Markdown 文件：内容就是去掉外层围栏的原文，mime 为 text/markdown
    r = client.post("/api/export", json={"scope": "textbook", "target_id": tb["id"], "format": "md"})
    assert r.status_code == 201, r.text
    out_md = r.json()
    assert out_md["format"] == "md" and out_md["filename"].endswith(".md")
    dl_md = client.get(out_md["url"])
    assert dl_md.status_code == 200
    assert dl_md.headers["content-type"].startswith("text/markdown")
    assert dl_md.text.startswith("# 第1章 细胞的基本结构")
    assert "## 第1节 细胞膜" in dl_md.text

    # 导出 PDF：不真做，返回 501 + 打印地址
    r = client.post("/api/export", json={"scope": "textbook", "target_id": tb["id"], "format": "pdf"})
    assert r.status_code == 501
    body = r.json()
    assert body["code"] == "EXPORT_FORMAT_UNSUPPORTED"
    assert body["detail"]["print_url"] == f"/api/textbooks/{tb['id']}/print"

    # 打印视图：带打印按钮和自动打印脚本
    pv = client.get(f"/api/textbooks/{tb['id']}/print")
    assert pv.status_code == 200 and pv.headers["content-type"].startswith("text/html")
    assert "window.print()" in pv.text and "autoprint" in pv.text and "@page" in pv.text

    # 节点 / 整文档范围也能导出 HTML
    node_id = tree[0]["id"]
    r = client.post("/api/export", json={"scope": "node", "target_id": node_id, "format": "html"})
    assert r.status_code == 201, r.text
    assert "细胞的基本结构" in client.get(r.json()["url"]).text

    r = client.post("/api/export", json={"scope": "document", "target_id": doc["id"], "format": "html"})
    assert r.status_code == 201, r.text

    # 不存在的目标
    r = client.post("/api/export", json={"scope": "textbook", "target_id": 9999, "format": "html"})
    assert r.status_code == 404 and r.json()["code"] == "TEXTBOOK_NOT_FOUND"
    assert client.get("/api/exports/9999/file").status_code == 404
