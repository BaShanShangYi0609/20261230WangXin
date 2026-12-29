"""阶段 4：Mermaid 流程图生成、源码抽取校验、diagrams CRUD。"""
import app.services.llm as llm_mod
from app.services import mermaid_util
from helpers import make_docx, upload


def test_extract_and_validate_mermaid():
    raw = "下面是流程图：\n\n```mermaid\nflowchart TD\n  A[\"光反应\"] --> B[\"暗反应\"]\n```\n说明文字"
    src = mermaid_util.extract_mermaid(raw)
    assert src is not None and src.startswith("flowchart TD")
    assert mermaid_util.validate_mermaid(src)[0] is True
    assert mermaid_util.infer_diagram_type(src) == "flowchart"

    # 没有围栏但首行就是图声明也认
    assert mermaid_util.extract_mermaid("sequenceDiagram\n  A->>B: 你好") == "sequenceDiagram\n  A->>B: 你好"
    assert mermaid_util.infer_diagram_type("sequenceDiagram\nA->>B: hi") == "sequence"

    # 普通文字抽不出 mermaid
    assert mermaid_util.extract_mermaid("这是一段普通的说明文字，没有图。") is None

    # 校验：空、带围栏、首行不对、flowchart 缺方向
    assert mermaid_util.validate_mermaid("")[0] is False
    assert mermaid_util.validate_mermaid("```mermaid\nflowchart TD\nA-->B\n```")[0] is False
    assert mermaid_util.validate_mermaid("这里不是图")[0] is False
    ok, msg = mermaid_util.validate_mermaid("flowchart\n  A --> B")
    assert ok is False and "方向" in msg
    assert mermaid_util.validate_mermaid("flowchart LR\n  A --> B")[0] is True


def test_generate_mermaid_from_text_and_save_edit_delete(client, monkeypatch):
    from app.config import settings

    monkeypatch.setattr(settings, "deepseek_api_key", "sk-test")
    calls = []

    def fake_chat(messages, **kwargs):
        calls.append(messages)
        return (
            "好的，图如下：\n```mermaid\nflowchart TD\n  A[\"光反应（类囊体）\"] --> B[\"暗反应（基质）\"]\n  B --> C[\"葡萄糖\"]\n```",
            {"model": "deepseek-flash", "usage": {}},
        )

    monkeypatch.setattr(llm_mod, "chat_completion", fake_chat)

    r = client.post(
        "/api/generate/mermaid",
        json={"source_text": "光反应在类囊体薄膜进行，暗反应在基质进行，最终生成葡萄糖", "mermaid_type": "flowchart"},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["valid"] is True
    dg = body["diagram"]
    assert dg["mermaid_source"].startswith("flowchart TD")
    assert "```" not in dg["mermaid_source"]
    assert dg["diagram_type"] == "flowchart"
    assert dg["node_id"] is None and dg["textbook_id"] is None
    # prompt：system 是 mermaid 助手，user 里带原文
    assert "流程图 / 时序图助手" in calls[0][0]["content"]
    assert "类囊体薄膜" in calls[0][1]["content"] and "flowchart TD" in calls[0][1]["content"]

    did = dg["id"]
    # 列表 + 单条
    assert client.get("/api/diagrams").json()["items"][0]["id"] == did
    assert client.get(f"/api/diagrams/{did}").json()["mermaid_source"] == dg["mermaid_source"]

    # 人工改源码保存
    r = client.put(f"/api/diagrams/{did}", json={"mermaid_source": "sequenceDiagram\n  光-->>暗: 电子\n"})
    assert r.status_code == 200, r.text
    assert r.json()["diagram_type"] == "sequence"
    assert r.json()["mermaid_source"].startswith("sequenceDiagram")
    assert client.put(f"/api/diagrams/{did}", json={"mermaid_source": "  "}).status_code == 400
    assert client.put(f"/api/diagrams/{did}", json={"diagram_type": "bogus"}).status_code == 400

    # 手工新建 + 删除
    r = client.post("/api/diagrams", json={"mermaid_source": "flowchart TD\n  A --> B", "diagram_type": "auto"})
    assert r.status_code == 201, r.text
    manual_id = r.json()["id"]
    assert r.json()["diagram_type"] == "flowchart"
    assert client.post("/api/diagrams", json={"mermaid_source": ""}).status_code == 400
    assert client.delete(f"/api/diagrams/{manual_id}").status_code == 204
    assert client.get(f"/api/diagrams/{manual_id}").status_code == 404
    assert client.delete("/api/diagrams/9999").status_code == 404


def test_generate_mermaid_from_node_and_plain_text_fallback(client, tmp_path, monkeypatch):
    from app.config import settings

    monkeypatch.setattr(settings, "deepseek_api_key", "sk-test")
    doc = upload(client, make_docx(tmp_path / "cell.docx")).json()
    nodes = client.get(f"/api/documents/{doc['id']}/tree").json()["nodes"]

    # 1) 按节点生成，模型这次不守规矩只回了普通文字 → valid=false，但原文存进编辑框
    monkeypatch.setattr(
        llm_mod,
        "chat_completion",
        lambda messages, **kw: ("这个内容不太适合画图，我直接解释一下步骤吧。", {"model": "deepseek-flash", "usage": {}}),
    )
    r = client.post("/api/generate/mermaid", json={"node_id": nodes[0]["id"], "mermaid_type": "auto"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["valid"] is False
    assert "flowchart" in body["message"]  # 提示怎么手动改
    assert body["diagram"]["node_id"] == nodes[0]["id"]
    assert "不太适合画图" in body["diagram"]["mermaid_source"]

    # 2) 流程图的第一行不合法（缺方向）→ valid=false 并给出原因
    monkeypatch.setattr(
        llm_mod,
        "chat_completion",
        lambda messages, **kw: ("```mermaid\nflowchart\n  A --> B\n```", {"model": "deepseek-flash", "usage": {}}),
    )
    r = client.post("/api/generate/mermaid", json={"node_id": nodes[0]["id"]})
    body = r.json()
    assert body["valid"] is False and "方向" in body["message"]

    # 节点维度能查到刚才生成的图
    lst = client.get(f"/api/diagrams?node_id={nodes[0]['id']}").json()["items"]
    assert len(lst) == 2

    # 参数校验
    assert client.post("/api/generate/mermaid", json={}).status_code == 400
    assert client.post("/api/generate/mermaid", json={"source_text": "   "}).status_code == 400
    assert client.post("/api/generate/mermaid", json={"node_id": 9999}).status_code == 404
    assert client.post("/api/generate/mermaid", json={"source_text": "x", "mermaid_type": "pie3d"}).status_code == 400


def test_generate_mermaid_without_key_returns_503(client, monkeypatch):
    from app.config import settings

    monkeypatch.setattr(settings, "deepseek_api_key", "")
    r = client.post("/api/generate/mermaid", json={"source_text": "A 然后 B 然后 C"})
    assert r.status_code == 503 and r.json()["code"] == "LLM_NOT_CONFIGURED"


def test_mermaid_block_is_loaded_in_preview_and_inlined_on_export(client, tmp_path):
    doc = upload(client, make_docx(tmp_path / "cell.docx")).json()
    md = '# 第1章 图\n\n正文\n\n```mermaid\nflowchart TD\n  A["甲"] --> B["乙"]\n```\n'

    # 预览：带 mermaid 代码块时挂 /static/mermaid.min.js 并初始化
    html = client.post("/api/render/markdown", json={"markdown": md, "template": "biology"}).json()["html"]
    assert "language-mermaid" in html
    assert "/static/mermaid.min.js" in html
    assert "mermaid.initialize" in html

    # 没有 mermaid 的普通教材不加载脚本
    plain = client.post("/api/render/markdown", json={"markdown": "# 只有文字\n\n正文", "template": "biology"}).json()["html"]
    assert "mermaid.min.js" not in plain

    # 导出 HTML：内联 mermaid.min.js，不引用后端 /static（离线双击也能画图）
    tb = client.post("/api/textbooks", json={"title": "带图教材", "markdown": md, "doc_id": doc["id"]}).json()
    out = client.post("/api/export", json={"scope": "textbook", "target_id": tb["id"], "format": "html"}).json()
    exported = client.get(out["url"]).text
    assert "/static/mermaid.min.js" not in exported
    assert "mermaid.initialize" in exported
    assert len(exported) > 1_000_000  # 已把 mermaid.min.js 内联进去
