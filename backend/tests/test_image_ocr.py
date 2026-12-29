"""阶段 4：图片 OCR —— 每条识别出的文本行成为一个子节点，锚点是图内归一化 bbox。"""
from app.services.ocr import OcrLine, OcrResult

import app.routers.images as images_router
import app.services.parsers.image_parser as image_parser
from helpers import make_png, upload


def test_image_ocr_lines_become_child_nodes_with_bbox(client, tmp_path, monkeypatch):
    fake = OcrResult(
        text="光合作用：光反应与暗反应\n细胞呼吸产生 ATP",
        engine="rapidocr",
        lines=[
            OcrLine(text="光合作用：光反应与暗反应", bbox=[0.04, 0.15, 0.83, 0.35], score=0.88),
            OcrLine(text="细胞呼吸产生 ATP", bbox=[0.04, 0.58, 0.58, 0.8], score=0.83),
        ],
        warnings=[],
    )
    monkeypatch.setattr(image_parser, "recognize", lambda path: fake)
    monkeypatch.setattr(images_router, "recognize", lambda path: fake)

    p = make_png(tmp_path / "bio.png", 520, 180)
    r = upload(client, p, "生物笔记.png")
    assert r.status_code == 201, r.text
    doc = r.json()
    assert doc["node_count"] == 3  # 1 个根（整图） + 2 行 OCR

    roots = client.get(f"/api/documents/{doc['id']}/tree").json()["nodes"]
    assert len(roots) == 1
    root = roots[0]
    assert root["title"].startswith("光合作用")
    assert root["anchor_type"] == "image_bbox"
    assert root["anchor_value"]["bbox"] == [0, 0, 1, 1]
    assert "细胞呼吸" in (root["content"] or "")

    kids = root["children"]
    assert [k["title"] for k in kids] == ["光合作用：光反应与暗反应", "细胞呼吸产生 ATP"]
    assert kids[0]["anchor_type"] == "image_bbox"
    assert kids[0]["anchor_value"]["bbox"] == [0.04, 0.15, 0.83, 0.35]
    assert kids[1]["anchor_value"]["bbox"] == [0.04, 0.58, 0.58, 0.8]
    assert kids[0]["anchor_value"]["asset_id"] == root["asset_id"]

    # OCR 文本挂在资产上
    meta = client.get(f"/api/assets/{root['asset_id']}/meta").json()
    assert "光反应" in (meta["ocr_text"] or "")

    # 往该图片文档追加另一张图（带 doc_id），OCR 文本也写进节点内容
    r2 = client.post(
        "/api/images/upload",
        files={"file": ("extra.png", open(p, "rb"), "image/png")},
        data={"doc_id": str(doc["id"])},
    )
    assert r2.status_code == 201, r2.text
    new_node = r2.json()["node"]
    assert new_node["anchor_type"] == "image_bbox"
    assert "光反应" in (new_node["content"] or "")


def test_image_ocr_stub_engine_keeps_single_node(client, tmp_path):
    """conftest 里 ocr_engine=stub：不识别文字，只有整图一个节点。"""
    from app.config import settings

    assert settings.ocr_engine == "stub"
    p = make_png(tmp_path / "plain.png")
    r = upload(client, p)
    doc = r.json()
    assert doc["node_count"] == 1
    roots = client.get(f"/api/documents/{doc['id']}/tree").json()["nodes"]
    assert roots[0]["children"] == []
    assert roots[0]["anchor_value"]["bbox"] == [0, 0, 1, 1]
