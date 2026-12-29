"""节点编辑（标题/内容/移动/防环/删除）与重建树。"""
from helpers import make_docx, upload


def _setup_doc(client, tmp_path):
    p = make_docx(tmp_path / "cell.docx")
    r = upload(client, p)
    assert r.status_code == 201, r.text
    doc = r.json()
    roots = client.get(f"/api/documents/{doc['id']}/tree").json()["nodes"]
    return doc, roots


def test_node_update_title_content_and_anchor(client, tmp_path):
    doc, roots = _setup_doc(client, tmp_path)
    sec = roots[0]["children"][0]

    r = client.put(f"/api/nodes/{sec['id']}", json={"title": "第1节 细胞膜（改）", "content": "人工改写"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["title"] == "第1节 细胞膜（改）"
    assert body["content"] == "人工改写"
    # 没传的字段不应被清空
    assert body["anchor_value"] == sec["anchor_value"]

    r = client.put(f"/api/nodes/{sec['id']}", json={"anchor_type": "bogus"})
    assert r.status_code == 400 and r.json()["code"] == "VALIDATION_ERROR"

    r = client.put(f"/api/nodes/{sec['id']}", json={"title": "   "})
    assert r.status_code == 400


def test_node_reparent_cycle_and_delete_rebuild(client, tmp_path):
    doc, roots = _setup_doc(client, tmp_path)
    chap1, chap2 = roots
    sec = chap1["children"][0]

    # 把章移到节的下面 → 成环，必须 400
    r = client.put(f"/api/nodes/{chap1['id']}", json={"parent_id": sec["id"]})
    assert r.status_code == 400, r.text
    assert r.json()["code"] == "TREE_CYCLE"

    # 把第 2 章挂到第 1 章下面（合法），level 应变成 1
    r = client.put(f"/api/nodes/{chap2['id']}", json={"parent_id": chap1["id"]})
    assert r.status_code == 200, r.text
    moved = r.json()
    assert moved["level"] == 1
    assert len(moved["children"]) == 0

    tree = client.get(f"/api/documents/{doc['id']}/tree").json()["nodes"]
    assert len(tree) == 1 and len(tree[0]["children"]) == 2

    # 删除节 → 204
    r = client.delete(f"/api/nodes/{sec['id']}")
    assert r.status_code == 204
    tree = client.get(f"/api/documents/{doc['id']}/tree").json()["nodes"]
    assert len(tree[0]["children"]) == 1

    # 手工加一个节点，rebuild 之后它应保留，规则节点恢复原样
    r = client.post("/api/nodes", json={"doc_id": doc["id"], "title": "我的笔记"})
    assert r.status_code == 201, r.text
    manual_id = r.json()["id"]

    r = client.post(f"/api/documents/{doc['id']}/tree/rebuild")
    assert r.status_code == 200, r.text
    nodes = r.json()["nodes"]
    titles = [n["title"] for n in nodes]
    assert "我的笔记" in titles
    # 规则节点被恢复：第 2 章回到根级，第 1 节也回来了
    assert "第2章 细胞的代谢" in titles
    chap = next(n for n in nodes if n["title"] == "第1章 细胞的基本结构")
    assert [c["title"] for c in chap["children"]] == ["第1节 细胞膜"]
    assert any(n["id"] == manual_id for n in nodes)


def test_create_node_validation_and_document_delete(client, tmp_path):
    doc, _ = _setup_doc(client, tmp_path)

    r = client.post("/api/nodes", json={"doc_id": 9999, "title": "x"})
    assert r.status_code == 404 and r.json()["code"] == "DOC_NOT_FOUND"

    r = client.post("/api/nodes", json={"doc_id": doc["id"], "title": ""})
    assert r.status_code == 400

    # 删除文档：记录和磁盘文件都要清掉
    r = client.delete(f"/api/documents/{doc['id']}")
    assert r.status_code == 204
    assert client.get("/api/documents").json()["total"] == 0
    assert client.get(f"/api/documents/{doc['id']}").status_code == 404
