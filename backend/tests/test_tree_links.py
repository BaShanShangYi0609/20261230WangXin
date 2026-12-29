"""知识树知识点 ↔ 原文 / 教材对应位置匹配接口。"""
from helpers import make_docx, upload

TREE_MD = """# 细胞知识树

- **细胞膜**
  - 核心本质
    - 细胞膜主要由磷脂和蛋白质组成
  - 底层逻辑·运作机制
    - 细胞呼吸分解有机物释放能量
- **完全无关的知识点**
  - 量子纠缠与相对论
"""

TEXTBOOK_MD = """# 第1章 细胞

## 第1节 细胞膜的结构

### 知识点1：细胞膜的成分

细胞膜主要由磷脂和蛋白质组成，磷脂双分子层构成基本骨架。

### 知识点2：细胞的代谢

细胞呼吸是分解有机物释放能量的过程，主要在线粒体中进行。
"""


def test_tree_links_doc_and_textbook_hits(client, tmp_path):
    doc = upload(client, make_docx(tmp_path / "cell.docx")).json()
    tb = client.post(
        "/api/textbooks",
        json={"title": "细胞教材", "markdown": TEXTBOOK_MD, "doc_id": doc["id"]},
    ).json()
    tree = client.post(
        "/api/trees",
        json={"title": "细胞知识树", "markdown": TREE_MD, "doc_id": doc["id"]},
    ).json()

    # 不传 nodes 时后端按 markdown 解析（n0 根 + n1..nN，与前端编号一致）
    r = client.post(f"/api/trees/{tree['id']}/links")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["tree_id"] == tree["id"] and body["doc_id"] == doc["id"]
    nodes = body["nodes"]
    assert "n0" in nodes and "n1" in nodes

    # 分类标签跳过
    assert nodes["n2"]["skipped"] is True
    assert nodes["n2"]["doc_hits"] == [] and nodes["n2"]["textbook_hits"] == []

    # 具体知识点：原文命中 docx_para 锚点，教材命中对应段落
    n3 = nodes["n3"]
    assert n3["skipped"] is False
    assert n3["doc_hits"], n3
    dh = n3["doc_hits"][0]
    assert dh["anchor_type"] == "docx_para"
    assert isinstance(dh["anchor_value"].get("block_idx"), int)
    assert "磷脂" in dh["snippet"]
    assert n3["textbook_hits"], n3
    th = n3["textbook_hits"][0]
    assert th["textbook_id"] == tb["id"]
    assert "磷脂" in th["snippet"]
    assert "细胞膜" in th["section"]
    assert th["entity_text"]  # 前端用它找整段文字

    # 第二条知识点：原文第二段、教材第二节（n4 是分类标签「底层逻辑·运作机制」，n5 才是具体要点）
    assert nodes["n4"]["skipped"] is True
    n5 = nodes["n5"]
    assert n5["doc_hits"] and "细胞呼吸" in n5["doc_hits"][0]["snippet"]
    assert n5["textbook_hits"] and "细胞呼吸" in n5["textbook_hits"][0]["snippet"]

    # 原文 / 教材里都没有的内容不会硬凑命中（n6 分支标题、n7 叶子）
    for key in ("n6", "n7"):
        assert nodes[key]["doc_hits"] == [] and nodes[key]["textbook_hits"] == [], nodes[key]

    # 前端传 nodes 时以传入的节点为准（用于未保存的 Markdown）
    r = client.post(
        f"/api/trees/{tree['id']}/links",
        json={"nodes": [{"id": "custom1", "text": "细胞膜主要由磷脂和蛋白质组成"}]},
    )
    assert r.status_code == 200
    custom = r.json()["nodes"]
    assert list(custom.keys()) == ["custom1"]
    assert custom["custom1"]["doc_hits"] and custom["custom1"]["textbook_hits"]

    # 不存在的知识树
    assert client.post("/api/trees/9999/links").status_code == 404


def test_tree_links_without_doc_or_textbook(client):
    tree = client.post(
        "/api/trees",
        json={"title": "纯度树", "markdown": "# 主题\n\n- 葡萄糖\n  - 氧化分解产生能量\n"},
    ).json()
    r = client.post(f"/api/trees/{tree['id']}/links")
    assert r.status_code == 200
    nodes = r.json()["nodes"]
    assert r.json()["doc_id"] is None
    for v in nodes.values():
        assert v["doc_hits"] == [] and v["textbook_hits"] == []
