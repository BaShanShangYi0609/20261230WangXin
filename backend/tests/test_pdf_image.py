"""PDF 解析与图片文档（验收清单 3 的后端部分）。"""
from helpers import make_pdf, make_png, upload


def test_pdf_parses_pages_bbox_and_heading(client, tmp_path):
    p = make_pdf(
        tmp_path / "paper.pdf",
        [
            [
                (72, 80, 20, "Chapter 1 Cells"),
                (72, 130, 11, "The cell membrane is made of lipids and proteins."),
                (72, 146, 11, "It controls what enters and leaves the cell."),
            ],
            [(72, 100, 11, "Page two body text.")],
        ],
    )
    r = upload(client, p)
    assert r.status_code == 201, r.text
    doc = r.json()
    assert doc["doc_type"] == "pdf"
    assert doc["page_count"] == 2

    roots = client.get(f"/api/documents/{doc['id']}/tree").json()["nodes"]
    assert len(roots) == 1
    root = roots[0]
    assert root["title"] == "Chapter 1 Cells"
    assert root["anchor_type"] == "pdf_bbox"
    av = root["anchor_value"]
    assert av["page"] == 0
    x0, y0, x1, y1 = av["bbox"]
    assert 0 <= x0 < x1 <= 1 and 0 <= y0 < y1 <= 1
    assert "cell membrane" in (root["content"] or "")

    html = client.get(f"/api/documents/{doc['id']}/preview.html").text
    assert 'class="pdf-page" data-page="0"' in html
    assert 'data-page="1"' in html
    assert 'class="pdf-line" data-block-idx="0"' in html
    assert "Chapter 1 Cells" in html


def test_image_document_upload_bbox_anchor_and_append(client, tmp_path):
    p = make_png(tmp_path / "note.png")
    r = upload(client, p, "笔记.png")
    assert r.status_code == 201, r.text
    doc = r.json()
    assert doc["doc_type"] == "image"
    assert doc["parse_status"] == "done"

    roots = client.get(f"/api/documents/{doc['id']}/tree").json()["nodes"]
    assert len(roots) == 1
    root = roots[0]
    assert root["anchor_type"] == "image_bbox"
    av = root["anchor_value"]
    assert av["bbox"] == [0, 0, 1, 1]
    asset_id = av["asset_id"]
    assert isinstance(asset_id, int)

    html = client.get(f"/api/documents/{doc['id']}/preview.html").text
    assert f'data-asset-id="{asset_id}"' in html
    assert f'/api/assets/{asset_id}' in html

    img = client.get(f"/api/assets/{asset_id}")
    assert img.status_code == 200
    assert img.headers["content-type"].startswith("image/png")

    meta = client.get(f"/api/assets/{asset_id}/meta").json()
    assert meta["width"] == 320 and meta["height"] == 200

    # 往已有文档追加一张图：/api/images/upload 带 doc_id
    with open(p, "rb") as fh:
        r2 = client.post(
            "/api/images/upload",
            files={"file": ("extra.png", fh, "image/png")},
            data={"doc_id": str(doc["id"]), "description": "补充图"},
        )
    assert r2.status_code == 201, r2.text
    body = r2.json()
    new_asset_id = body["asset"]["id"]
    assert new_asset_id != asset_id
    assert body["node"]["anchor_type"] == "image_bbox"
    assert body["node"]["anchor_value"]["asset_id"] == new_asset_id
    assert body["node"]["source"] == "manual"

    html2 = client.get(f"/api/documents/{doc['id']}/preview.html").text
    assert f'data-asset-id="{new_asset_id}"' in html2
