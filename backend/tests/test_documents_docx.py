"""验收清单 1：docx 上传 → 建树 → 点节点预览对应段落并高亮（后端接口部分）。"""
from pathlib import Path

from helpers import make_docx, make_docx_single_chapter, upload


def test_docx_upload_builds_tree_and_preview_anchor(client, tmp_path):
    p = make_docx(tmp_path / "cell.docx")

    r = upload(client, p)
    assert r.status_code == 201, r.text
    doc = r.json()
    assert doc["doc_type"] == "docx"
    assert doc["parse_status"] == "done"
    assert doc["node_count"] == 3  # 两章 + 一节
    assert doc["preview_url"] == f"/api/documents/{doc['id']}/preview.html"

    tree = client.get(f"/api/documents/{doc['id']}/tree").json()
    roots = tree["nodes"]
    assert [n["title"] for n in roots] == ["第1章 细胞的基本结构", "第2章 细胞的代谢"]
    sec = roots[0]["children"][0]
    assert sec["title"] == "第1节 细胞膜"
    assert sec["anchor_type"] == "docx_para"

    av = sec["anchor_value"]
    assert isinstance(av["para_index"], int)
    assert isinstance(av["block_idx"], int)
    assert "细胞膜" in av["quote"]

    # 预览 HTML 里必须能找到对应的数据块和段落号，前端才能 scrollTo + 高亮
    html = client.get(f"/api/documents/{doc['id']}/preview.html").text
    assert f'data-block-idx="{av["block_idx"]}"' in html
    assert f'data-para-index="{av["para_index"]}"' in html
    assert "细胞膜主要由磷脂和蛋白质组成" in html

    meta = client.get(f"/api/documents/{doc['id']}/preview").json()
    assert meta["preview_url"].endswith("/preview.html")
    assert meta["block_count"] >= 5

    # 清单接口也能看到 node_count
    listing = client.get("/api/documents").json()
    assert listing["total"] == 1
    assert listing["items"][0]["node_count"] == 3


def test_docx_para_index_aligns_with_python_docx(client, tmp_path):
    """标题前面有普通段落时，para_index 仍要等于 python-docx 里真实的段落序号。"""
    p = make_docx_single_chapter(tmp_path / "align.docx")
    r = upload(client, p)
    assert r.status_code == 201, r.text
    doc = r.json()
    roots = client.get(f"/api/documents/{doc['id']}/tree").json()["nodes"]
    assert len(roots) == 1 and roots[0]["title"] == "第一章 总论"
    assert roots[0]["anchor_value"]["para_index"] == 1  # 0 是「开头一段」
    assert "正文内容" in (roots[0]["content"] or "")


def test_upload_rejects_unsupported_type(client, tmp_path):
    p = tmp_path / "note.zip"
    p.write_bytes(b"PK\x03\x04 not supported")
    r = upload(client, p)
    assert r.status_code == 400, r.text
    body = r.json()
    assert body["code"] == "UNSUPPORTED_FILE_TYPE"
    assert client.get("/api/documents").json()["total"] == 0


def test_upload_empty_file_and_missing_doc(client, tmp_path):
    p = tmp_path / "empty.docx"
    p.write_bytes(b"")
    r = upload(client, p)
    assert r.status_code == 400
    assert r.json()["code"] == "VALIDATION_ERROR"

    r = client.get("/api/documents/9999/tree")
    assert r.status_code == 404
    assert r.json()["code"] == "DOC_NOT_FOUND"

    r = client.delete("/api/nodes/9999")
    assert r.status_code == 404 and r.json()["code"] == "NODE_NOT_FOUND"


def test_health_and_config(client):
    h = client.get("/api/health").json()
    assert h["status"] == "ok" and h["ocr_engine"] == "stub"
    cfg = client.get("/api/config").json()
    assert ".docx" in cfg["allowed_ext"] and "deepseek_api_key" not in cfg
