"""DOCX 解析：mammoth 转 HTML 保留结构，python-docx 读段落列表做 para_index 对齐。

难点：mammoth 会跳过空段落，HTML 块数 ≠ python-docx 段落数，所以两边用文本贪心匹配：
每个 h1-h6/p 块按顺序去 python-docx 段落里找第一条文本相等的段落，找到就写 data-para-index。
"""
import base64
import re
from pathlib import Path

import docx as docx_lib
import mammoth
from bs4 import BeautifulSoup

from ...utils import clip, norm_space, squash
from .common import ParseContext, ParseOutput

DATA_URI_RE = re.compile(r"^data:(image/[\w.+-]+);base64,(.+)$", re.S)

MIME_EXT = {
    "image/png": "png",
    "image/jpeg": "jpg",
    "image/jpg": "jpg",
    "image/gif": "gif",
    "image/bmp": "bmp",
    "image/webp": "webp",
    "image/svg+xml": "svg",
    "image/tiff": "tiff",
    "image/x-emf": "emf",
    "image/x-wmf": "wmf",
}

HEADING_TAGS = {"h1", "h2", "h3", "h4", "h5", "h6"}
# mammoth 输出的顶层块级标签
TOP_BLOCK_TAGS = ("h1", "h2", "h3", "h4", "h5", "h6", "p", "table", "ul", "ol", "blockquote")


def _block_text(el) -> str:
    """取块的可读纯文本：列表用 / 分隔项，表格用 | 分隔单元格。"""
    if el.name in ("ul", "ol"):
        items = [norm_space(li.get_text()) for li in el.find_all("li", recursive=False)]
        return " / ".join(t for t in items if t)
    if el.name == "table":
        rows = []
        for tr in el.find_all("tr"):
            cells = [norm_space(td.get_text()) for td in tr.find_all(["td", "th"])]
            rows.append(" | ".join(c for c in cells if c))
        return " ；".join(r for r in rows if r)
    return norm_space(el.get_text())


def _para_match(paragraph_text: str, block_text: str) -> bool:
    """去空白后比对；一方是另一方前缀（前 10 个非空白字符相同）也算命中。"""
    a, b = squash(paragraph_text), squash(block_text)
    if not a or not b:
        return False
    if a == b:
        return True
    n = min(len(a), len(b), 10)
    return a[:n] == b[:n]


def parse_docx(path: Path, ctx: ParseContext) -> ParseOutput:
    warnings: list[str] = []

    with path.open("rb") as fh:
        result = mammoth.convert_to_html(fh)
    for msg in list(getattr(result, "messages", None) or [])[:20]:
        warnings.append(f"mammoth: {getattr(msg, 'message', str(msg))}")

    soup = BeautifulSoup("<div id='__root__'>" + (result.value or "") + "</div>", "lxml")
    root = soup.find("div", id="__root__")
    if root is None:
        return ParseOutput("docx", 0, "<p>（空文档）</p>", [], warnings, 0)

    # <br> 换成换行文本，保留段落内的软换行
    for br in root.find_all("br"):
        br.replace_with("\n")

    # 1) 内嵌图片（mammoth 默认转成 base64 data URI）抽成资产文件，src 换成本地地址
    for img in root.find_all("img"):
        src = img.get("src") or ""
        m = DATA_URI_RE.match(src)
        if not m:
            continue
        mime = m.group(1).lower()
        try:
            data = base64.b64decode(m.group(2))
        except Exception:
            warnings.append("有一张内嵌图片解码失败，已跳过")
            img.decompose()
            continue
        asset = ctx.add_asset(data, MIME_EXT.get(mime, "bin"), mime)
        img["src"] = f"/api/assets/{asset.id}"
        img["data-asset-id"] = str(asset.id)

    # 2) python-docx 段落文本列表，只用来对齐 para_index
    d = docx_lib.Document(str(path))
    para_texts = [norm_space(p.text) for p in d.paragraphs]

    # 3) 顶层块顺序编号，生成建树用的 blocks
    blocks: list[dict] = []
    block_idx = 0
    pi = 0  # python-docx 段落游标，只往前走
    for el in root.find_all(TOP_BLOCK_TAGS, recursive=False):
        tag = el.name
        el["data-block-idx"] = str(block_idx)
        text = _block_text(el)
        is_heading = tag in HEADING_TAGS
        para_index = None
        if tag in HEADING_TAGS or tag == "p":
            j = pi
            while j < len(para_texts):
                if _para_match(para_texts[j], text):
                    para_index = j
                    break
                j += 1
            if para_index is not None:
                el["data-para-index"] = str(para_index)
                pi = para_index + 1
        if text:
            anchor = {
                "para_index": para_index,
                "char_start": 0,
                "char_end": len(text),
                "block_idx": block_idx,
                "quote": clip(text, 80),
            }
            blocks.append(
                {
                    "kind": "heading" if is_heading else "para",
                    "text": text,
                    "level": int(tag[1]) if is_heading else 0,
                    "anchor_type": "docx_para",
                    "anchor_value": anchor,
                    "asset_id": None,
                }
            )
        block_idx += 1

    body_html = "".join(str(c) for c in root.contents)
    return ParseOutput("docx", len(para_texts), body_html, blocks, warnings, block_idx)
