"""知识树知识点 ↔ 原文 / 教材 对应关系匹配（纯本地规则，不调 AI）。

思路：
- 原文：拿 parse_meta.blocks 里每个块的文字当语料（docx / pptx / pdf / 图片 OCR 都有 text 与锚点），
  块内按句切段做句级打分，命中后返回该块的 anchor_type / anchor_value，前端直接按锚点跳转高亮。
- 教材：把 Markdown 拆成标题 / 段落 / 列表项 / 表格单元格，同样句级打分；
  命中后返回教材 id、章节路径、命中句子和所在段落文字，前端在预览 iframe 里找文字滚动并高亮。
- 打分：中文按二元组切词 + IDF 权重（越少见的词权重越高），查询里语料没出现过的词不占权重；
  长查询要求至少命中多个词，避免只撞到一个常见词就误判。
"""
import math
import re

from sqlalchemy import select

from ..models import Document, KnowledgeTree, Textbook

# 知识树里纯分类标签（不是具体知识点，不参与匹配）
_GENERIC_PUNCT_RE = re.compile(r"[\s·•\-—_/／：:]+")
_GENERIC_LABELS = {
    "核心概念", "核心本质", "主要维度", "关键细节", "延伸应用", "底层逻辑运作机制",
    "底层逻辑", "运作机制", "易混淆点认知误区", "易混淆点", "认知误区",
    "实际应用场景", "应用场景", "实际应用", "定义", "概念", "作用", "特点",
    "分类", "举例", "例子", "总结", "知识点", "核心", "延伸",
}

# 只删多字虚词，保留单字（否则会把「上电」「中断」这类词拆坏）
_STOP_WORDS = sorted(
    {
        "如果", "因为", "所以", "因此", "从而", "通过", "可以", "需要", "以及", "或者",
        "用于", "用来", "具有", "包括", "主要", "之间", "及其", "能够", "必须", "不能",
        "不是", "是否", "一下", "时候", "这个", "那个", "这些", "那些", "什么", "怎么",
        "这样", "那样", "就能", "这是", "那是", "只有", "还要", "并将", "然后", "并且",
        "而且", "但是", "不过", "例如", "比如", "其中", "之一", "每种", "每个", "一个",
        "一种", "一台", "进行", "实现", "我们", "你们", "他们", "它们", "甚至", "只需",
        "只要", "还是", "不再", "不可", "不用", "不会", "也就是", "等于", "属于", "知识点",
    },
    key=len,
    reverse=True,
)
_STOP_RE = re.compile("|".join(re.escape(w) for w in _STOP_WORDS))

_ASCII_RE = re.compile(r"[a-z0-9][a-z0-9._+-]*")
_CJK_RUN_RE = re.compile(r"[^\u4e00-\u9fff]+")
_IMG_RE = re.compile(r"!\[[^\]]*\]\([^)]*\)")
_LINK_RE = re.compile(r"\[([^\]]+)\]\([^)]*\)")
_SEG_SPLIT_RE = re.compile(r"(?<=[。！？；!?;])|\n+| / ")

_MIN_SCORE = 0.22
_MAX_NODES = 600
_MAX_DOC_HITS = 3
_MAX_TEXTBOOK_HITS = 4
# 查询里语料没出现过的词给一个中等权重参与分母，避免整句大多是生词时靠撞到一两个常见词就刷出满分
_OOV_IDF = 2.0


def _clean_inline(s: str) -> str:
    """去掉 Markdown 行内标记，得到渲染后大体会出现的纯文本。"""
    s = s or ""
    s = _IMG_RE.sub("", s)
    s = _LINK_RE.sub(r"\1", s)
    s = re.sub(r"<[^>]+>", "", s)
    s = s.replace("**", "").replace("__", "").replace("`", "").replace("~~", "")
    return s.strip()


def _norm(s: str) -> str:
    return re.sub(r"\s+", "", s or "")


def _tokens(s: str) -> set[str]:
    """中文二元组 + 英文/数字词。"""
    s = _clean_inline(s).lower()
    toks: set[str] = set()
    for w in _ASCII_RE.findall(s):
        if len(w) >= 2:
            toks.add(w)
    zh = _CJK_RUN_RE.sub("|", s)
    for run in zh.split("|"):
        run = _STOP_RE.sub(" ", run)
        for part in run.split():
            n = len(part)
            if n < 2:
                continue
            for i in range(n - 1):
                toks.add(part[i : i + 2])
    return toks


def _split_sentences(text: str) -> list[str]:
    parts = [p.strip() for p in _SEG_SPLIT_RE.split(text or "") if p and p.strip()]
    out = [p for p in parts if len(_norm(p)) >= 4]
    if not out and (text or "").strip():
        out = [text.strip()]
    return out


def _clip(s: str, n: int) -> str:
    s = (s or "").strip()
    return s if len(s) <= n else s[: n - 1] + "…"


def is_generic_label(text: str) -> bool:
    t = _clean_inline(text)
    t = _GENERIC_PUNCT_RE.sub("", t).lower()
    return (not t) or t in _GENERIC_LABELS


# ---------------- 知识树 Markdown 节点（与前端 parseMarkdownTree 的编号一致） ----------------


def parse_tree_nodes(markdown: str) -> list[dict]:
    """把知识树 Markdown 解析成 [{id, text}]；id 规则与前端 MindMap.tsx 一致（n0 根 + n1..nN）。"""
    lines = (markdown or "").replace("\r\n", "\n").replace("\r", "\n").split("\n")
    title = ""
    in_fence = False
    items: list[str] = []
    for raw in lines:
        line = raw.replace("\t", "  ")
        if re.match(r"^\s*```", line):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        h = re.match(r"^\s*#\s+(.+)$", line)
        if h and not title:
            title = h.group(1).strip()
            continue
        m = re.match(r"^(\s*)(?:[-*+]|\d+[.)])\s+(.+)$", line)
        if m:
            items.append(m.group(2).strip())
    out = [{"id": "n0", "text": title or "知识树"}]
    for i, text in enumerate(items, start=1):
        out.append({"id": f"n{i}", "text": text})
    return out


# ---------------- 语料构建 ----------------


def _doc_entities(doc: Document | None) -> list[dict]:
    """原文语料：每个块一个实体，同时维护标题路径用于显示所在章节。"""
    if doc is None or not isinstance(doc.parse_meta, dict):
        return []
    blocks = doc.parse_meta.get("blocks") or []
    ents: list[dict] = []
    stack: list[tuple[int, str]] = []
    for b in blocks:
        if not isinstance(b, dict):
            continue
        text = (b.get("text") or "").strip()
        if not text:
            continue
        kind = str(b.get("kind") or "para")
        try:
            level = int(b.get("level") or 0)
        except (TypeError, ValueError):
            level = 0
        if kind == "slide_title":
            stack = [(1, text)]
        elif kind == "heading":
            lvl = max(1, min(level or 1, 6))
            stack = [x for x in stack if x[0] < lvl]
            stack.append((lvl, text))
        if kind == "code_block":
            file = str(b.get("file") or "")
            chunk_name = str(b.get("chunk_title") or "")
            section = " › ".join(x for x in (file, chunk_name) if x) or file
        else:
            section = " › ".join(t for _, t in stack)
        ents.append(
            {
                "text": text,
                "segs": _split_sentences(text),
                "section": section,
                "kind": kind,
                "anchor_type": str(b.get("anchor_type") or ""),
                "anchor_value": b.get("anchor_value") or {},
            }
        )
    return ents


def _textbook_entities(markdown: str) -> list[dict]:
    """教材语料：标题 / 段落 / 列表项 / 表格单元格各算一个实体，带章节路径。"""
    md = (markdown or "").replace("\r\n", "\n").replace("\r", "\n")
    ents: list[dict] = []
    stack: list[str] = []
    in_fence = False
    for raw in md.split("\n"):
        line = raw.strip()
        if line.startswith("```"):
            in_fence = not in_fence
            continue
        if in_fence or not line:
            continue
        if re.fullmatch(r"[-*_=]{3,}", line):
            continue
        hm = re.match(r"^(#{1,6})\s+(.+)$", line)
        if hm:
            lvl = len(hm.group(1))
            text = _clean_inline(hm.group(2))
            if not text:
                continue
            stack = stack[: lvl - 1] + [text]
            ents.append(
                {
                    "text": text,
                    "segs": [text],
                    "kind": "heading",
                    "heading": text,
                    "section": " › ".join(stack),
                }
            )
            continue
        if line.startswith("|"):
            for cell in line.strip("|").split("|"):
                cell = _clean_inline(cell)
                if not cell or re.fullmatch(r":?-{2,}:?", cell):
                    continue
                ents.append(
                    {
                        "text": cell,
                        "segs": _split_sentences(cell),
                        "kind": "cell",
                        "heading": stack[-1] if stack else "",
                        "section": " › ".join(stack),
                    }
                )
            continue
        text = re.sub(r"^(\d+[.)]|[-*+]|>)\s*", "", line)
        text = _clean_inline(text)
        if not text:
            continue
        ents.append(
            {
                "text": text,
                "segs": _split_sentences(text),
                "kind": "para",
                "heading": stack[-1] if stack else "",
                "section": " › ".join(stack),
            }
        )
    return ents


# ---------------- 打分与检索 ----------------


def _build_index(entities: list[dict]):
    rows: list[tuple[int, str, set[str], str]] = []
    df: dict[str, int] = {}
    for ei, ent in enumerate(entities):
        segs = ent.get("segs") or [ent.get("text") or ""]
        for seg in segs:
            ns = _norm(seg)
            if len(ns) < 4:
                continue
            ts = _tokens(seg)
            if not ts:
                continue
            rows.append((ei, ns, ts, seg.strip()))
            for t in ts:
                df[t] = df.get(t, 0) + 1
    total = len(rows)

    def idf(t: str) -> float:
        d = df.get(t, 0)
        if d == 0:
            return _OOV_IDF
        return math.log((total + 1) / (d + 0.5))

    return rows, idf


def _search(entities: list[dict], rows, idf, query: str, topk: int):
    qt = _tokens(query)
    if not qt or not rows:
        return []
    weights = {t: idf(t) for t in qt}
    total = sum(weights.values())
    if total <= 1e-9:
        return []
    nq = _norm(_clean_inline(query))
    # 查询越长要求命中的词越多，避免撞到一个常见词就误判
    n = len(qt)
    min_hits = 1 if n <= 2 else (2 if n <= 8 else 3)

    best: dict[int, tuple[float, str]] = {}
    for ei, ns, ts, raw_seg in rows:
        hit = 0.0
        cnt = 0
        for t in qt:
            w = weights[t]
            if w > 0 and t in ts:
                hit += w
                cnt += 1
        if hit <= 0 or cnt < min_hits:
            continue
        sc = hit / total
        if len(nq) >= 4 and nq in ns:
            sc = min(1.0, sc * 1.2 + 0.12)
        ent = entities[ei]
        if ent.get("kind") in ("heading", "slide_title"):
            sc = min(1.0, sc * 1.08)
        prev = best.get(ei)
        if prev is None or sc > prev[0]:
            best[ei] = (sc, raw_seg)
    items = sorted(best.items(), key=lambda kv: (-kv[1][0], kv[0]))[:topk]
    return [(sc, entities[ei], seg) for ei, (sc, seg) in items if sc >= _MIN_SCORE]


def build_links(db, tree: KnowledgeTree, nodes: list[dict]) -> dict:
    """给每个知识树节点算原文命中与教材命中，返回 {node_id: {...}}。"""
    doc = db.get(Document, tree.doc_id) if tree.doc_id else None
    textbooks: list[Textbook] = []
    if tree.doc_id:
        textbooks = (
            db.execute(select(Textbook).where(Textbook.doc_id == tree.doc_id).order_by(Textbook.id))
            .scalars()
            .all()
        )

    doc_ents = _doc_entities(doc)
    doc_rows, doc_idf = _build_index(doc_ents)

    tb_corpora = []
    for tb in textbooks:
        ents = _textbook_entities(tb.markdown)
        rows, idf = _build_index(ents)
        tb_corpora.append((tb, ents, rows, idf))

    result: dict[str, dict] = {}
    for item in nodes[:_MAX_NODES]:
        nid = str(item.get("id") or "").strip()[:40]
        raw = str(item.get("text") or "")
        if not nid:
            continue
        if is_generic_label(raw):
            result[nid] = {"text": raw, "skipped": True, "doc_hits": [], "textbook_hits": []}
            continue

        doc_hits: list[dict] = []
        if doc_ents and doc_rows:
            for sc, ent, seg in _search(doc_ents, doc_rows, doc_idf, raw, topk=_MAX_DOC_HITS):
                doc_hits.append(
                    {
                        "score": round(sc, 3),
                        "snippet": _clip(_clean_inline(seg), 140),
                        "section": ent.get("section") or "",
                        "kind": ent.get("kind") or "",
                        "anchor_type": ent.get("anchor_type") or "",
                        "anchor_value": ent.get("anchor_value") or {},
                    }
                )

        tb_hits: list[dict] = []
        for tb, ents, rows, idf in tb_corpora:
            if not rows:
                continue
            for sc, ent, seg in _search(ents, rows, idf, raw, topk=_MAX_DOC_HITS):
                tb_hits.append(
                    {
                        "score": round(sc, 3),
                        "snippet": _clip(_clean_inline(seg), 140),
                        "match_text": seg,
                        "entity_text": _clip(ent.get("text") or "", 1200),
                        "section": ent.get("section") or "",
                        "heading": ent.get("heading") or "",
                        "kind": ent.get("kind") or "",
                        "textbook_id": tb.id,
                        "textbook_title": tb.title,
                    }
                )
        tb_hits.sort(key=lambda h: (-h["score"], h["textbook_id"]))
        # 同一教材里文字完全相同的命中只留一条
        seen: set[tuple[int, str]] = set()
        deduped: list[dict] = []
        for h in tb_hits:
            key = (h["textbook_id"], _norm(h["entity_text"]))
            if key in seen:
                continue
            seen.add(key)
            deduped.append(h)
            if len(deduped) >= _MAX_TEXTBOOK_HITS:
                break

        result[nid] = {"text": raw, "skipped": False, "doc_hits": doc_hits, "textbook_hits": deduped}
    return result
