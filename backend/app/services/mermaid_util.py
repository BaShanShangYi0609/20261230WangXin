"""Mermaid 源码的抽取与轻量预检。

真正能不能画由前端 mermaid.js 决定（后面的 mermaid.parse / render 会再校验一次），
这里只负责：从模型输出里把 ```mermaid 围栏抽出来，并挡掉最明显的错误（空、缺图类型声明）。
"""
import re

# 支持的图类型首关键字（第一行第一个词）
DIAGRAM_KEYWORDS = (
    "flowchart",
    "graph",
    "sequenceDiagram",
    "classDiagram",
    "stateDiagram",
    "stateDiagram-v2",
    "erDiagram",
    "mindmap",
    "gantt",
    "pie",
    "journey",
    "timeline",
)

_FENCE_RE = re.compile(r"```[ \t]*([A-Za-z0-9_-]*)[ \t]*\r?\n(.*?)\r?\n[ \t]*```", re.S)
_FLOW_DIR_RE = re.compile(r"^(flowchart|graph)\s+(TD|TB|LR|RL|BT)\b")


def _first_word(text: str) -> str:
    for ln in (text or "").splitlines():
        s = ln.strip()
        if s:
            return s.split()[0].split(";")[0]
    return ""


def _first_line(text: str) -> str:
    for ln in (text or "").splitlines():
        s = ln.strip()
        if s:
            return s
    return ""


def extract_mermaid(text: str) -> str | None:
    """从模型输出里抽 mermaid 源码。

    1) 优先找 ```mermaid 围栏（也接受 ``` 无语言标记但内容是 mermaid 的围栏）；
    2) 没有围栏时，如果整段文字第一行就是图类型声明，也当作源码返回；
    3) 都找不到返回 None（模型输出的是普通文字）。
    """
    t = (text or "").strip()
    if not t:
        return None

    fences = _FENCE_RE.findall(t)
    for lang, body in fences:
        cand = body.strip()
        if not cand:
            continue
        if lang.lower() == "mermaid" or _first_word(cand) in DIAGRAM_KEYWORDS:
            return cand

    # 模型可能只写了开头围栏、结尾忘了：把 ``` 行去掉再判断
    stripped = "\n".join(ln for ln in t.splitlines() if not ln.strip().startswith("```")).strip()
    if stripped and _first_word(stripped) in DIAGRAM_KEYWORDS:
        return stripped
    return None


def validate_mermaid(src: str) -> tuple[bool, str]:
    """轻量预检，返回 (是否通过, 提示信息)。"""
    s = (src or "").strip()
    if not s:
        return False, "mermaid 源码为空"
    if "```" in s:
        return False, "源码里不要带 ``` 围栏，只保留 mermaid 正文（例如第一行 flowchart TD）"
    first = _first_word(s)
    if first not in DIAGRAM_KEYWORDS:
        return False, f"第一行应该是图类型声明（flowchart TD / sequenceDiagram 等），当前是：{_first_line(s)[:30] or '（空）'}"
    if first in ("flowchart", "graph") and not _FLOW_DIR_RE.match(_first_line(s)):
        return False, "flowchart 第一行要带方向，例如 flowchart TD 或 flowchart LR"
    return True, ""


def infer_diagram_type(src: str) -> str:
    """按首词推断图类型：sequenceDiagram → sequence，其余按 flowchart 记。"""
    return "sequence" if _first_word(src or "").startswith("sequenceDiagram") else "flowchart"
