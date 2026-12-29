"""验收清单 2：pptx 上传 → 目录只用每页标题 → 锚点带 slide_index → 按幻灯片画布预览。"""
from helpers import make_pptx, upload


def test_pptx_slides_tree_and_preview(client, tmp_path):
    p = make_pptx(tmp_path / "bio.pptx")
    r = upload(client, p)
    assert r.status_code == 201, r.text
    doc = r.json()
    assert doc["doc_type"] == "pptx"
    assert doc["parse_status"] == "done"
    assert doc["page_count"] == 2

    roots = client.get(f"/api/documents/{doc['id']}/tree").json()["nodes"]
    assert len(roots) == 2

    s0, s1 = roots
    assert s0["title"] == "光合作用"
    assert s0["anchor_type"] == "pptx_shape"
    assert s0["anchor_value"]["slide_index"] == 0
    assert s0["anchor_value"]["shape_index"] == 0
    # 目录只保留每页自带标题，不再把每个正文文本框拆成子节点。
    assert s0["children"] == []
    assert not (s0["content"] or "")

    assert s1["title"] == "细胞呼吸"
    assert s1["anchor_value"]["slide_index"] == 1
    assert s1["children"] == []

    html = client.get(f"/api/documents/{doc['id']}/preview.html").text
    assert 'id="slide-0"' in html and 'id="slide-1"' in html
    assert 'data-slide-index="0"' in html
    assert 'data-shape-index="0"' in html and 'data-shape-index="1"' in html
    assert "光反应发生在类囊体薄膜" in html
    # 每页是随宽度等比缩放的幻灯片画布，文本仍是可定位锚点。
    assert 'class="slide-canvas"' in html and 'aspect-ratio:' in html
    assert 'class="shape shape-text shape-title"' in html
    assert "max-width:1180px" in html


def test_pptx_duplicate_titles_keep_only_first_slide_in_directory(client, tmp_path):
    from pptx import Presentation

    prs = Presentation()
    for title in ("2.1 添加设备", "2.1  添加设备", "2.2 添加设备模块"):
        slide = prs.slides.add_slide(prs.slide_layouts[5])
        slide.shapes.title.text = title
    path = tmp_path / "duplicates.pptx"
    prs.save(str(path))
    doc = upload(client, path).json()
    roots = client.get(f"/api/documents/{doc['id']}/tree").json()["nodes"]
    # 重复标题只留第一次出现的那张幻灯片，点击时也定位到第一张
    assert [n["title"] for n in roots] == ["2.1 添加设备", "2.2 添加设备模块"]
    assert [n["anchor_value"]["slide_index"] for n in roots] == [0, 2]
    assert all(n["children"] == [] for n in roots)
    html = client.get(f"/api/documents/{doc['id']}/preview.html").text
    assert html.count('class="slide" id="slide-') == 3
