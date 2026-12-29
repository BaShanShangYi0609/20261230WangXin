"""代码文件夹上传、代码预览与建树、代码模式生成提示词、自定义要求。"""
import json
import re
from pathlib import Path

import app.services.llm as llm_mod
from helpers import make_docx, upload

ARDUINO = "\n".join(
    [
        "#include <Arduino.h>",
        "#define PIN 5",
        "",
        "int count = 0;",
        "",
        "void setup() {",
        "  pinMode(PIN, OUTPUT);",
        "  Serial.begin(9600);",
        "}",
        "",
        "void loop() {",
        "  if (count < 10) {",
        "    count++;",
        "  }",
        "  digitalWrite(PIN, HIGH);",
        "  delay(100);",
        "}",
        "",
    ]
)
PY = "\n".join(
    [
        "def add(a, b):",
        "    return a + b",
        "",
        "class Motor:",
        "    def run(self):",
        "        return 1",
        "",
    ]
)


def _upload_folder(client):
    files = [
        ("files", ("main.ino", ARDUINO.encode("utf-8"), "text/plain")),
        ("files", ("motor.py", PY.encode("utf-8"), "text/plain")),
        ("files", ("logo.png", b"\x89PNG\r\n\x1a\n\x00\x00", "application/octet-stream")),
    ]
    paths = ["demo/src/main.ino", "demo/motor.py", "demo/logo.png"]
    return client.post(
        "/api/documents/upload-folder",
        files=files,
        data={"paths": json.dumps(paths), "folder_name": "demo"},
    )


def _walk(nodes):
    for n in nodes:
        yield n
        yield from _walk(n.get("children") or [])


def test_upload_multiple_folders_as_one_code_project(client):
    files = [
        ("files", ("main.py", PY.encode("utf-8"), "text/plain")),
        ("files", ("app.js", b"export function boot() { return 1 }\n", "text/plain")),
    ]
    paths = ["frontend/main.py", "backend/app.js"]
    r = client.post(
        "/api/documents/upload-folder",
        files=files,
        data={"paths": json.dumps(paths), "folder_name": "frontend + backend"},
    )
    assert r.status_code == 201, r.text
    doc = r.json()
    assert doc["doc_type"] == "code" and doc["filename"] == "frontend + backend"
    # 多文件夹不会被误当成单一根目录剥掉；两个顶层文件夹都出现在项目树里
    tree = client.get(f"/api/documents/{doc['id']}/tree").json()
    nodes = list(_walk(tree["nodes"]))
    titles = [n["title"] for n in nodes]
    assert "frontend" in titles and "backend" in titles
    html = client.get(doc["preview_url"]).text
    assert "frontend/main.py" in html and "backend/app.js" in html
    plain = re.sub(r"<[^>]+>", "", html)
    assert "def add(a, b):" in plain and "export function boot()" in plain


def test_upload_code_folder_preview_and_tree(client, tmp_path):
    r = _upload_folder(client)
    assert r.status_code == 201, r.text
    doc = r.json()
    assert doc["doc_type"] == "code"
    assert doc["filename"] == "demo"
    assert doc["preview_url"].endswith("/preview.html")
    assert doc["node_count"] > 0

    # 预览：目录 + 文件路径 + 代码行号 + 关键字着色，代码里的 < > 已转义
    html = client.get(doc["preview_url"]).text
    assert "code-file" in html and "src/main.ino" in html and "motor.py" in html
    assert "setup()" in html
    assert 'class="cl"' in html and "tok-kw" in html
    assert "&lt;Arduino.h&gt;" in html and "<Arduino.h>" not in html
    assert "logo.png" not in html  # 二进制文件被跳过

    # 文档树：项目 → 文件夹 src → 文件 → 函数/代码块
    tree = client.get(f"/api/documents/{doc['id']}/tree").json()
    nodes = list(_walk(tree["nodes"]))
    titles = [n["title"] for n in nodes]
    assert tree["nodes"][0]["title"] == "demo"
    assert any(t == "src" for t in titles)
    assert any(t == "main.ino（Arduino）" for t in titles)
    setup = next(n for n in nodes if "setup()" in n["title"])
    assert setup["anchor_type"] == "code_block"
    av = setup["anchor_value"]
    assert isinstance(av.get("file_idx"), int) and av.get("file") == "src/main.ino"
    assert av.get("start_line") == 6 and av.get("end_line") == 9
    # 文件夹节点锚到它下面第一个代码块，点文件夹能定位
    src = next(n for n in nodes if n["title"] == "src")
    assert src["anchor_type"] == "code_block"

    # 知识树知识点 ↔ 代码块匹配：命中 setup() 代码块，前端按 code_block 锚点跳转
    kt = client.post(
        "/api/trees",
        json={
            "title": "demo 知识树",
            "markdown": "# demo 知识树\n\n- **setup 初始化**\n  - 核心本质\n    - 调用 pinMode(PIN, OUTPUT) 设置引脚输出模式\n",
            "doc_id": doc["id"],
        },
    ).json()
    links = client.post(f"/api/trees/{kt['id']}/links").json()
    hits = links["nodes"]["n3"]["doc_hits"]
    assert hits, links["nodes"]["n3"]
    assert hits[0]["anchor_type"] == "code_block"
    assert hits[0]["anchor_value"].get("file") == "src/main.ino"
    assert hits[0]["anchor_value"].get("start_line") == 6

    # 代码文件也能单个上传
    single_path = tmp_path / "single.py"
    single_path.write_text("x = 1\n\ndef hi():\n    return x\n", encoding="utf-8")
    single = upload(client, single_path)
    assert single.status_code == 201, single.text
    assert single.json()["doc_type"] == "code"
    assert single.json()["node_count"] > 0
    single_tree = client.get(f"/api/documents/{single.json()['id']}/tree").json()
    assert any("hi" in n["title"] for n in _walk(single_tree["nodes"]))


def test_code_mode_prompts_and_custom_requirement(client, monkeypatch):
    from app.config import settings

    r = _upload_folder(client)
    assert r.status_code == 201, r.text
    doc_id = r.json()["id"]
    tree = client.get(f"/api/documents/{doc_id}/tree").json()
    nodes = list(_walk(tree["nodes"]))
    setup = next(n for n in nodes if "setup()" in n["title"])

    monkeypatch.setattr(settings, "deepseek_api_key", "sk-test")
    calls = []

    def fake_chat(messages, **kwargs):
        calls.append(messages)
        sys_msg = messages[0]["content"]
        if "时序图助手" in sys_msg:
            return '```mermaid\nflowchart TD\n  A["setup 初始化引脚"] --> B["loop 循环"]\n```', {"model": "fake"}
        if "知识架构师" in sys_msg:
            return "# 代码知识树\n\n- **主程序**\n  - 核心本质\n    - setup 初始化引脚\n", {"model": "fake"}
        return (
            "# 第1章 直流电机控制\n\n## 第1节 主程序\n\n### 知识点1：setup\n初始化引脚。\n\n### 本节小结\n- 初始化 GPIO\n",
            {"model": "fake"},
        )

    monkeypatch.setattr(llm_mod, "chat_completion", fake_chat)

    # 教材：代码模式系统提示词 + 默认覆盖全部知识点 + 用户自定义要求
    r = client.post(
        "/api/generate/teaching",
        json={
            "source": "document",
            "doc_id": doc_id,
            "template": "plain",
            "requirement": "面向零基础，按文件逐行讲解",
        },
    )
    assert r.status_code == 200, r.text
    sys_msg = calls[-1][0]["content"]
    user_msg = calls[-1][1]["content"]
    assert "编程 / 技术学习资料编写者" in sys_msg and "全部知识点" in sys_msg
    assert "覆盖代码涉及的全部知识点" in user_msg
    assert "用户自定义要求" in user_msg and "面向零基础，按文件逐行讲解" in user_msg
    assert "pinMode(PIN, OUTPUT)" in user_msg  # 代码内容进了素材

    # 知识树：代码项目模式 + 自定义要求
    r = client.post(
        "/api/generate/tree",
        json={"source": "document", "doc_id": doc_id, "requirement": "突出通信接口"},
    )
    assert r.status_code == 200, r.text
    user_msg = calls[-1][1]["content"]
    assert "代码项目模式" in user_msg and "全部知识点" in user_msg
    assert "突出通信接口" in user_msg and "void loop()" in user_msg

    # 流程图：代码项目默认画代码执行流程图 + 自定义要求
    r = client.post(
        "/api/generate/mermaid",
        json={"node_id": setup["id"], "mermaid_type": "flowchart", "requirement": "节点里写函数名"},
    )
    assert r.status_code == 200, r.text
    assert r.json()["valid"] is True
    user_msg = calls[-1][1]["content"]
    assert "代码执行流程图" in user_msg and "节点里写函数名" in user_msg
    assert "pinMode" in user_msg


def test_normal_doc_requirement_still_passed(client, tmp_path, monkeypatch):
    from app.config import settings

    monkeypatch.setattr(settings, "deepseek_api_key", "sk-test")
    calls = []

    def fake_chat(messages, **kwargs):
        calls.append(messages)
        return "# 第1章 细胞\n\n## 第1节 细胞膜\n\n### 知识点1：成分\n正文。\n\n### 本节小结\n- 磷脂\n", {"model": "fake"}

    monkeypatch.setattr(llm_mod, "chat_completion", fake_chat)
    doc = upload(client, make_docx(tmp_path / "cell.docx")).json()
    r = client.post(
        "/api/generate/teaching",
        json={"source": "document", "doc_id": doc["id"], "template": "plain", "requirement": "多举生活例子"},
    )
    assert r.status_code == 200, r.text
    user_msg = calls[-1][1]["content"]
    assert "用户自定义要求" in user_msg and "多举生活例子" in user_msg
    assert "代码项目模式" not in user_msg
    assert "学习资料编写者" in calls[-1][0]["content"]
    for banned in ("高中生物", "课本", "高中生物教材"):
        assert banned not in calls[-1][0]["content"]
