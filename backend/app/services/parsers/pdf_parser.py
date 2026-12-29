"""PDF 解析：pdfplumber 抽词 → 按行聚合 → 按间距/字号聚段 → 每个字块一个绝对定位 div。

预览用原页坐标系（pt）绝对定位，所以 bbox 高亮框和文字是严格对齐的。
锚点 bbox 归一化到 0~1，前端不依赖页面实际尺寸。
"""
from collections import Counter
from html import escape
from pathlib import Path

import pdfplumber

from ...utils import clip
from .common import ParseContext, ParseOutput


def _word_size(w: dict) -> float:
    """pdfplumber 的 word 在 extra_attrs=["size"] 下带 size；拿不到就按字高估。"""
    try:
        return float(w["size"])
    except Exception:
        return max(1.0, (float(w["bottom"]) - float(w["top"])) * 0.8)


def _group_lines(words: list[dict]) -> list[dict]:
    """把词按纵向位置聚成行，行内按 x 排序并拼文本（中文不加空格，西文按间隙补空格）。"""
    if not words:
        return []
    ws = sorted(words, key=lambda w: (round(float(w["top"]), 1), float(w["x0"])))
    groups: list[list[dict]] = [[ws[0]]]
    for w in ws[1:]:
        cur = groups[-1]
        top_cur = sum(float(x["top"]) for x in cur) / len(cur)
        size_cur = sum(_word_size(x) for x in cur) / len(cur)
        tol = max(2.0, 0.45 * size_cur)
        if abs(float(w["top"]) - top_cur) <= tol:
            cur.append(w)
        else:
            groups.append([w])

    lines: list[dict] = []
    for g in groups:
        g.sort(key=lambda w: float(w["x0"]))
        text = ""
        prev = None
        for w in g:
            if prev is not None:
                gap = float(w["x0"]) - float(prev["x1"])
                if gap > 0.15 * _word_size(w):
                    text += " "
            text += w["text"]
            prev = w
        size = sum(_word_size(w) for w in g) / len(g)
        lines.append(
            {
                "text": text,
                "x0": min(float(w["x0"]) for w in g),
                "x1": max(float(w["x1"]) for w in g),
                "top": min(float(w["top"]) for w in g),
                "bottom": max(float(w["bottom"]) for w in g),
                "size": round(size, 2),
            }
        )
    lines.sort(key=lambda ln: (ln["top"], ln["x0"]))
    return lines


def _build_blocks(lines: list[dict]) -> list[dict]:
    """行 → 段。规则：字号明显大于正文算标题；字号变化 / 垂直间距过大就另起一段。"""
    if not lines:
        return []
    counter = Counter(round(l["size"]) for l in lines)
    body_size = counter.most_common(1)[0][0] or 10
    head_sizes = sorted({round(l["size"], 1) for l in lines if l["size"] >= body_size * 1.15}, reverse=True)
    level_of = {s: min(i + 1, 3) for i, s in enumerate(head_sizes)}

    blocks: list[dict] = []
    cur = None
    for ln in lines:
        r = round(ln["size"], 1)
        is_head = r in level_of
        new_block = (
            cur is None
            or is_head
            or cur["head"]
            or abs(r - cur["size"]) > 0.8
            or (ln["top"] - cur["bottom"]) > 0.75 * max(ln["size"], 8)
        )
        if new_block:
            if cur is not None:
                blocks.append(cur)
            cur = {
                "lines": [ln],
                "head": is_head,
                "level": level_of.get(r, 0),
                "size": r,
                "top": ln["top"],
                "bottom": ln["bottom"],
                "x0": ln["x0"],
                "size_of_line": ln["size"],
            }
        else:
            cur["lines"].append(ln)
            cur["bottom"] = max(cur["bottom"], ln["bottom"])
            cur["x0"] = min(cur["x0"], ln["x0"])
    if cur is not None:
        blocks.append(cur)
    return blocks


def parse_pdf(path: Path, ctx: ParseContext) -> ParseOutput:
    warnings: list[str] = []
    blocks: list[dict] = []
    html_parts: list[str] = []
    block_idx = 0

    with pdfplumber.open(str(path)) as pdf:
        pages = list(pdf.pages)
        for page_idx, page in enumerate(pages):
            pw = float(page.width or 595)
            ph = float(page.height or 842)
            try:
                words = page.extract_words(extra_attrs=["size"], keep_blank_chars=False, use_text_flow=False) or []
            except Exception as exc:
                warnings.append(f"第 {page_idx + 1} 页文本抽取失败：{exc}")
                words = []

            lines = _group_lines(words)
            para_blocks = _build_blocks(lines)

            html_parts.append(
                f'<div class="pdf-page" data-page="{page_idx}" style="width:{pw:.1f}pt;height:{ph:.1f}pt">'
            )
            for b in para_blocks:
                lns = b["lines"]
                bx0 = min(l["x0"] for l in lns)
                by0 = min(l["top"] for l in lns)
                bx1 = max(l["x1"] for l in lns)
                by1 = max(l["bottom"] for l in lns)
                text = "\n".join(l["text"] for l in lns)
                nbbox = [
                    round(max(0.0, min(1.0, bx0 / pw)), 4),
                    round(max(0.0, min(1.0, by0 / ph)), 4),
                    round(max(0.0, min(1.0, bx1 / pw)), 4),
                    round(max(0.0, min(1.0, by1 / ph)), 4),
                ]
                blocks.append(
                    {
                        "kind": "heading" if b["head"] else "para",
                        "text": text.replace("\n", " "),
                        "level": b["level"],
                        "anchor_type": "pdf_bbox",
                        "anchor_value": {
                            "page": page_idx,
                            "bbox": nbbox,
                            "block_idx": block_idx,
                            "quote": clip(text, 80),
                        },
                        "asset_id": None,
                    }
                )
                for l in lns:
                    font_size = max(4.0, l["bottom"] - l["top"])
                    html_parts.append(
                        f'<div class="pdf-line" data-block-idx="{block_idx}" '
                        f'data-bbox="{l["x0"]:.1f},{l["top"]:.1f},{l["x1"]:.1f},{l["bottom"]:.1f}" '
                        f'style="left:{l["x0"]:.1f}pt;top:{l["top"]:.1f}pt;width:{max(l["x1"] - l["x0"], 1):.1f}pt;'
                        f'height:{font_size:.1f}pt;font-size:{l["size"]:.1f}pt;line-height:{font_size:.1f}pt"'
                        f">{escape(l['text'])}</div>"
                    )
                block_idx += 1
            html_parts.append("</div>")
        page_count = len(pages)

    return ParseOutput("pdf", page_count, "".join(html_parts), blocks, warnings, block_idx)
