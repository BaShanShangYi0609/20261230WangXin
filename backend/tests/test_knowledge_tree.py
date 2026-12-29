"""AI 深度知识树模块：提示词要求、生成接口、CRUD、tree 模板渲染与导出。"""
import app.services.llm as llm_mod
from app.services.prompts import TREE_SYSTEM
from helpers import make_docx, upload

SAMPLE_TREE = """```markdown
# 细胞呼吸知识树

- **细胞呼吸**
  - 核心本质
    - **有机物氧化分解、释放能量并生成 ATP**
  - 底层逻辑·运作机制
    - 糖酵解 → 三羧酸循环 → 氧化磷酸化
  - 易混淆点·认知误区
    - 误以为呼吸作用只在肺部发生
  - 实际应用场景
    - 判断剧烈运动后的乳酸堆积
```"""


def test_tree_system_prompt_keeps_user_requirements():
    for kw in ("知识架构师", "左根右枝", "3-4级", "核心本质", "易混淆点", "底层逻辑", "实际应用场景", "加粗"):
        assert kw in TREE_SYSTEM, f"提示词里缺少要求：{kw}"


def test_generate_tree_with_fake_llm(client, tmp_path, monkeypatch):
    from app.config import settings

    monkeypatch.setattr(settings, "deepseek_api_key", "sk-test")
    calls = []

    def fake_chat(messages, **kwargs):
        calls.append(messages)
        return SAMPLE_TREE, {"model": "deepseek-flash", "usage": {}}

    monkeypatch.setattr(llm_mod, "chat_completion", fake_chat)

    # 1) 自定义主题生成
    r = client.post("/api/generate/tree", json={"source": "topic", "topic": "细胞呼吸"})
    assert r.status_code == 200, r.text
    body = r.json()
    tree = body["tree"]
    assert tree["markdown"].startswith("# 细胞呼吸知识树")
    assert "```" not in tree["markdown"]
    assert tree["title"] == "细胞呼吸知识树"
    assert tree["doc_id"] is None
    assert body["generation_id"] is not None
    # system prompt 就是用户要求的那份骨架；user 里带主题
    assert calls[0][0]["role"] == "system" and "知识架构师" in calls[0][0]["content"]
    assert "主题：细胞呼吸" in calls[0][1]["content"]

    # 2) 从节点生成（带 doc_id 关联）
    doc = upload(client, make_docx(tmp_path / "cell.docx")).json()
    nodes = client.get(f"/api/documents/{doc['id']}/tree").json()["nodes"]
    r = client.post("/api/generate/tree", json={"source": "subtree", "node_id": nodes[0]["id"]})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["tree"]["doc_id"] == doc["id"]
    assert body["tree"]["source_node_id"] == nodes[0]["id"]
    assert "细胞的基本结构" in calls[-1][1]["content"]

    # 3) 从教材生成
    tb = client.post("/api/textbooks", json={"title": "细胞教材", "markdown": "# 第1章 细胞\n\n正文内容", "doc_id": doc["id"]}).json()
    r = client.post("/api/generate/tree", json={"source": "textbook", "textbook_id": tb["id"]})
    assert r.status_code == 200, r.text
    assert "教材《细胞教材》" in calls[-1][1]["content"]

    # 列表（按 doc_id）与单条
    lst = client.get(f"/api/trees?doc_id={doc['id']}").json()["items"]
    assert len(lst) == 2
    assert client.get("/api/trees").json()["items"].__len__() == 3
    tid = lst[0]["id"]
    assert client.get(f"/api/trees/{tid}").json()["id"] == tid


def test_generate_tree_validation_and_no_key(client, tmp_path, monkeypatch):
    from app.config import settings

    monkeypatch.setattr(settings, "deepseek_api_key", "")
    r = client.post("/api/generate/tree", json={"source": "topic", "topic": "x"})
    assert r.status_code == 503 and r.json()["code"] == "LLM_NOT_CONFIGURED"

    monkeypatch.setattr(settings, "deepseek_api_key", "sk-test")
    assert client.post("/api/generate/tree", json={"source": "node"}).status_code == 400
    assert client.post("/api/generate/tree", json={"source": "document"}).status_code == 400
    assert client.post("/api/generate/tree", json={"source": "textbook"}).status_code == 400
    assert client.post("/api/generate/tree", json={"source": "topic", "topic": "  "}).status_code == 400
    assert client.post("/api/generate/tree", json={"source": "nope", "topic": "x"}).status_code == 400
    r = client.post("/api/generate/tree", json={"source": "node", "node_id": 9999})
    assert r.status_code == 404 and r.json()["code"] == "NODE_NOT_FOUND"
    r = client.post("/api/generate/tree", json={"source": "textbook", "textbook_id": 9999})
    assert r.status_code == 404 and r.json()["code"] == "TEXTBOOK_NOT_FOUND"


def test_tree_crud_render_export_and_print(client, tmp_path):
    md = "# 细胞呼吸知识树\n\n- **细胞呼吸**\n  - 核心本质\n    - **释放能量**\n  - 实际应用场景\n    - 运动后乳酸堆积\n"
    r = client.post("/api/trees", json={"title": "草稿树", "markdown": md})
    assert r.status_code == 201, r.text
    tid = r.json()["id"]
    assert client.post("/api/trees", json={"title": "  "}).status_code == 400

    # 修改
    r = client.put(f"/api/trees/{tid}", json={"title": "修改后的树", "markdown": md + "\n- 补充\n"})
    assert r.status_code == 200, r.text
    assert r.json()["title"] == "修改后的树"
    assert client.put(f"/api/trees/{tid}", json={"title": ""}).status_code == 400

    # tree 模板渲染（和教材同一套 render 接口）
    html = client.post("/api/render/markdown", json={"markdown": md, "template": "tree"}).json()["html"]
    assert "tb-tree" in html
    assert "<strong>细胞呼吸</strong>" in html
    assert "border-left:2px solid #d5e9dc" in html  # tree 模板的层级引导线样式生效
    assert "mermaid.min.js" not in html

    # 导出 html / md
    out = client.post("/api/export", json={"scope": "tree", "target_id": tid, "template": "tree", "format": "html"})
    assert out.status_code == 201, out.text
    out_j = out.json()
    assert out_j["filename"].endswith(".html")
    exported = client.get(out_j["url"]).text
    assert "tb-tree" in exported and "修改后的树" in exported

    out_md = client.post("/api/export", json={"scope": "tree", "target_id": tid, "template": "tree", "format": "md"})
    assert out_md.status_code == 201
    assert client.get(out_md.json()["url"]).text.startswith("# 细胞呼吸知识树")

    # 打印视图
    pv = client.get(f"/api/trees/{tid}/print")
    assert pv.status_code == 200 and "window.print()" in pv.text and "tb-tree" in pv.text

    # 校验与删除
    assert client.post("/api/export", json={"scope": "tree", "target_id": 9999, "format": "html"}).status_code == 404
    assert client.get("/api/trees/9999/print").status_code == 404
    assert client.delete(f"/api/trees/{tid}").status_code == 204
    assert client.get(f"/api/trees/{tid}").status_code == 404
