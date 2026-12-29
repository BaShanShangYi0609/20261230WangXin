"""PPTX 解析：按幻灯片原始坐标渲染可读的 16:9 画布，并保留文本锚点。

早先只是把文字、表格、图片按文档流竖着堆在一起，图片会被原尺寸撑得很大，
也丢掉了幻灯片本来的位置关系。这里直接使用 python-pptx 提供的形状坐标、
字号 / 颜色 / 填充，把每页还原成一张随宽度等比缩放的幻灯片。

没有现成库做 pptx→HTML，这里是用库抽内容再拼，属于组合库不是手写 OOXML 解析。
"""
import re
from html import escape
from pathlib import Path
from xml.etree import ElementTree as ET

from pptx import Presentation
from pptx.enum.dml import MSO_FILL_TYPE
from pptx.enum.shapes import MSO_SHAPE_TYPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.opc.constants import RELATIONSHIP_TYPE as RT

from ...utils import clip, norm_space
from .common import ParseContext, ParseOutput

_A_NS = {"a": "http://schemas.openxmlformats.org/drawingml/2006/main"}
_THEME_TAGS = {
    "TEXT_1": "dk1", "DARK_1": "dk1", "BACKGROUND_1": "lt1", "LIGHT_1": "lt1",
    "TEXT_2": "dk2", "DARK_2": "dk2", "BACKGROUND_2": "lt2", "LIGHT_2": "lt2",
    "ACCENT_1": "accent1", "ACCENT_2": "accent2", "ACCENT_3": "accent3",
    "ACCENT_4": "accent4", "ACCENT_5": "accent5", "ACCENT_6": "accent6",
    "HYPERLINK": "hlink", "FOLLOWED_HYPERLINK": "folHlink",
}


def _shape_bbox(shape, sw: int, sh: int) -> list[float] | None:
    """shape 在幻灯片里的归一化比例框，拿不到位置就返回 None。"""
    try:
        left, top, width, height = shape.left, shape.top, shape.width, shape.height
        if None in (left, top, width, height) or not sw or not sh:
            return None
        return [
            round(max(0.0, min(1.0, left / sw)), 4),
            round(max(0.0, min(1.0, top / sh)), 4),
            round(max(0.0, min(1.0, (left + width) / sw)), 4),
            round(max(0.0, min(1.0, (top + height) / sh)), 4),
        ]
    except Exception:
        return None


def _try_image(shape):
    """只有图片形状才有 .image，其它形状会抛异常，统一吞掉。"""
    try:
        return shape.image
    except Exception:
        return None


def _theme_colors(prs) -> dict[str, str]:
    """从母版主题读出配色，PowerPoint 默认控件的填充 / 文字颜色常引用这些主题色。"""
    colors: dict[str, str] = {}
    try:
        part = prs.slide_masters[0].part.part_related_by(RT.THEME)
        root = ET.fromstring(part.blob)
        scheme = root.find(".//a:clrScheme", _A_NS)
        if scheme is None:
            return colors
        for node in list(scheme):
            name = node.tag.rsplit("}", 1)[-1]
            for child in list(node):
                value = child.attrib.get("val") or child.attrib.get("lastClr")
                if value and re.fullmatch(r"[0-9a-fA-F]{6}", value):
                    colors[name] = value.upper()
                    break
    except Exception:
        pass
    return colors


def _color_hex(color, theme: dict[str, str]) -> str | None:
    if color is None:
        return None
    try:
        rgb = getattr(color, "rgb", None)
        if rgb is not None:
            return "#" + str(rgb)
    except Exception:
        pass
    try:
        tc = getattr(color, "theme_color", None)
        if tc is not None:
            key = getattr(tc, "name", None) or str(tc).split()[0]
            value = theme.get(_THEME_TAGS.get(str(key).upper(), ""))
            if value:
                return "#" + value
    except Exception:
        pass
    return None


def _solid_fill(shape, theme: dict[str, str]) -> str | None:
    try:
        if shape.fill.type != MSO_FILL_TYPE.SOLID:
            return None
        return _color_hex(shape.fill.fore_color, theme)
    except Exception:
        return None


def _line_hex(shape, theme: dict[str, str]) -> str | None:
    try:
        color = shape.line.color
        return _color_hex(color, theme)
    except Exception:
        return None


def _shape_bg_style(shape, bbox: list[float], theme: dict[str, str]) -> str | None:
    fill = _solid_fill(shape, theme)
    if not fill:
        return None
    x0, y0, x1, y1 = bbox
    style = (
        f"left:{x0 * 100:.3f}%;top:{y0 * 100:.3f}%;"
        f"width:{max(0.0, x1 - x0) * 100:.3f}%;height:{max(0.0, y1 - y0) * 100:.3f}%;"
        f"background:{fill};"
    )
    line = _line_hex(shape, theme)
    if line:
        style += f"border:1px solid {line};"
    name = (getattr(shape, "name", "") or "").lower()
    if "oval" in name or "椭圆" in name:
        style += "border-radius:50%;"
    elif shape.shape_type == MSO_SHAPE_TYPE.AUTO_SHAPE:
        style += "border-radius:4px;"
    return style


def _font_pt(font, fallback: float = 18.0) -> float:
    try:
        if font.size is not None:
            return float(font.size.pt)
    except Exception:
        pass
    return fallback


def _max_font_pt(shape) -> float:
    best = 0.0
    try:
        for p in shape.text_frame.paragraphs:
            pfont = getattr(p, "font", None)
            psize = pfont.size.pt if pfont is not None and pfont.size is not None else 0.0
            best = max(best, float(psize or 0))
            for r in p.runs:
                if r.font.size is not None:
                    best = max(best, float(r.font.size.pt))
    except Exception:
        pass
    return best


def _pick_title_index(slide, sw: int, sh: int) -> int | None:
    """选出这页幻灯片自己的标题（优先标题占位符，其次字号最大且靠上的非编号文本）。"""
    try:
        title = slide.shapes.title
        if title is not None and getattr(title, "has_text_frame", False) and title.text.strip():
            for idx, shape in enumerate(slide.shapes):
                if shape.shape_id == title.shape_id:
                    return idx
    except Exception:
        pass
    cands: list[tuple[float, float, int, str]] = []
    all_text: list[tuple[float, float, int, str]] = []
    for idx, shape in enumerate(slide.shapes):
        try:
            if not getattr(shape, "has_text_frame", False):
                continue
            txt = " ".join(p.text.strip() for p in shape.text_frame.paragraphs if p.text.strip()).strip()
            if not txt:
                continue
            pt = _max_font_pt(shape)
            top = float(shape.top or 0) / max(1, sh)
            item = (-pt, top, idx, txt)
            all_text.append(item)
            if not re.fullmatch(r"[\d\s.．、,，()（）\-—_]+", txt):
                cands.append(item)
        except Exception:
            continue
    pool = cands or all_text
    if not pool:
        return None
    pool.sort(key=lambda x: (x[0], x[1], x[2]))
    return pool[0][2]


def _text_html(paragraph, theme: dict[str, str], sw: int) -> str:
    """保留段落里的字号、粗斜体、颜色和对齐方式；字号按幻灯片宽度等比缩放。"""
    try:
        align = {PP_ALIGN.CENTER: "center", PP_ALIGN.RIGHT: "right", PP_ALIGN.JUSTIFY: "justify"}.get(paragraph.alignment, "left")
    except Exception:
        align = "left"
    spans: list[str] = []
    runs = list(paragraph.runs)
    if not runs:
        txt = escape((paragraph.text or "").replace("\v", "\n")).replace("\n", "<br>")
        return f'<p style="text-align:{align}">{txt}</p>'
    for run in runs:
        raw = run.text or ""
        if not raw:
            continue
        font = run.font
        pt = _font_pt(font, _font_pt(getattr(paragraph, "font", None), 18.0))
        cqw = pt * 12700 / max(1, sw) * 100
        styles = [f"font-size:{cqw:.3f}cqw"]
        try:
            if font.bold:
                styles.append("font-weight:700")
        except Exception:
            pass
        try:
            if font.italic:
                styles.append("font-style:italic")
        except Exception:
            pass
        try:
            if font.underline:
                styles.append("text-decoration:underline")
        except Exception:
            pass
        try:
            color = _color_hex(font.color, theme)
            if color:
                styles.append(f"color:{color}")
        except Exception:
            pass
        txt = escape(raw.replace("\v", "\n")).replace("\n", "<br>")
        spans.append(f'<span style="{";".join(styles)}">{txt}</span>')
    return f'<p style="text-align:{align}">{"".join(spans)}</p>'


def parse_pptx(path: Path, ctx: ParseContext) -> ParseOutput:
    prs = Presentation(str(path))
    sw = prs.slide_width or 9144000
    sh = prs.slide_height or 6858000
    theme = _theme_colors(prs)
    slides = list(prs.slides)
    warnings: list[str] = []
    blocks: list[dict] = []
    html_parts: list[str] = []

    for si, slide in enumerate(slides):
        title_idx = _pick_title_index(slide, sw, sh)
        html_parts.append(f'<section class="slide" id="slide-{si}" data-slide-index="{si}">')
        html_parts.append(f'<div class="slide-label"><span>第 {si + 1} 页 / 共 {len(slides)} 页</span><span>幻灯片预览</span></div>')
        bg = "#ffffff"
        try:
            if slide.background.fill.type == MSO_FILL_TYPE.SOLID:
                bg = _color_hex(slide.background.fill.fore_color, theme) or bg
        except Exception:
            pass
        html_parts.append(f'<div class="slide-canvas" style="aspect-ratio:{sw} / {sh};background:{bg}">')
        shapes_html: list[str] = []
        flow_html: list[str] = []
        has_visual = False
        title_added = False
        last_bbox: list[float] | None = None
        last_shape_idx = -1

        for idx, shape in enumerate(slide.shapes):
            bbox = _shape_bbox(shape, sw, sh)
            if bbox:
                last_bbox = bbox
                last_shape_idx = idx

            # 1) 图片：按 PPT 里给定位置铺在画布上，不再按原始大图撑满一列。
            img = _try_image(shape)
            if img is not None:
                ext = (img.ext or "png").lower()
                mime = img.content_type or f"image/{'jpeg' if ext in ('jpg', 'jpeg') else ext}"
                asset = ctx.add_asset(img.blob, ext, mime)
                style = ""
                if bbox:
                    x0, y0, x1, y1 = bbox
                    style = (
                        f'left:{x0 * 100:.3f}%;top:{y0 * 100:.3f}%;'
                        f'width:{(x1 - x0) * 100:.3f}%;height:{(y1 - y0) * 100:.3f}%;'
                    )
                shapes_html.append(
                    f'<div class="shape shape-picture{" shape-flow" if not bbox else ""}" '
                    f'data-shape-index="{idx}" style="{style}">'
                    f'<img class="slide-img" src="/api/assets/{asset.id}" data-asset-id="{asset.id}" alt=""></div>'
                )
                has_visual = True
                continue

            # 2) 表格
            if getattr(shape, "has_table", False) and shape.has_table:
                rows_html: list[str] = []
                for row in shape.table.rows:
                    cells = "".join(f"<td>{escape(cell.text)}</td>" for cell in row.cells)
                    rows_html.append(f"<tr>{cells}</tr>")
                style = ""
                if bbox:
                    x0, y0, x1, y1 = bbox
                    style = (
                        f'left:{x0 * 100:.3f}%;top:{y0 * 100:.3f}%;'
                        f'width:{(x1 - x0) * 100:.3f}%;height:{(y1 - y0) * 100:.3f}%;'
                    )
                shapes_html.append(
                    f'<div class="shape shape-table{" shape-flow" if not bbox else ""}" data-shape-index="{idx}" style="{style}">'
                    f'<table class="slide-table">{"".join(rows_html)}</table></div>'
                )
                has_visual = True
                continue

            # 3) 色块 / 线条 / 圆角条等装饰形状：用 PPT 的填充色和位置近似还原。
            if bbox:
                bg_style = _shape_bg_style(shape, bbox, theme)
                if bg_style:
                    shapes_html.append(f'<div class="shape-bg" style="{bg_style}"></div>')
                    has_visual = True

            # 4) 文本框 / 自选图形里的文字：原位排版，保留原始文字片段作为锚点。
            if getattr(shape, "has_text_frame", False) and shape.has_text_frame:
                paras = [p for p in shape.text_frame.paragraphs if p.text.strip()]
                if not paras:
                    continue
                txt = "\n".join(p.text.strip() for p in paras)
                flat = norm_space(txt)
                is_title = title_idx is not None and idx == title_idx
                if is_title:
                    title_added = True
                vertical = "flex-start"
                try:
                    if shape.text_frame.vertical_anchor == MSO_ANCHOR.MIDDLE:
                        vertical = "center"
                    elif shape.text_frame.vertical_anchor == MSO_ANCHOR.BOTTOM:
                        vertical = "flex-end"
                except Exception:
                    pass
                p_html = "".join(_text_html(p, theme, sw) for p in paras)
                if bbox:
                    x0, y0, x1, y1 = bbox
                    style = (
                        f'left:{x0 * 100:.3f}%;top:{y0 * 100:.3f}%;'
                        f'width:{max(0.0, x1 - x0) * 100:.3f}%;height:{max(0.0, y1 - y0) * 100:.3f}%;'
                        f"justify-content:{vertical};"
                    )
                    shapes_html.append(
                        f'<div class="shape shape-text{" shape-title" if is_title else ""}" '
                        f'data-shape-index="{idx}" style="{style}">{p_html}</div>'
                    )
                else:
                    flow_html.append(
                        f'<div class="shape shape-text shape-flow{" shape-title" if is_title else ""}" '
                        f'data-shape-index="{idx}">{p_html}</div>'
                    )
                has_visual = True
                anchor = {"slide_index": si, "shape_index": idx, "quote": clip(flat, 80), "bbox": bbox}
                blocks.append(
                    {
                        "kind": "slide_title" if is_title else "shape_para",
                        "text": flat,
                        "level": 0 if is_title else 1,
                        "anchor_type": "pptx_shape",
                        "anchor_value": anchor,
                        "asset_id": None,
                    }
                )

        if not title_added:
            # 没有文字标题的页面（例如纯图页）仍给目录一个简短条目，不展开文本框明细。
            fallback = f"第{si + 1}页"
            anchor = {"slide_index": si, "shape_index": last_shape_idx, "quote": fallback, "bbox": last_bbox}
            blocks.append(
                {
                    "kind": "slide_title",
                    "text": fallback,
                    "level": 0,
                    "anchor_type": "pptx_shape",
                    "anchor_value": anchor,
                    "asset_id": None,
                }
            )
        shapes_html.extend(flow_html)
        if not has_visual:
            shapes_html.append('<div class="slide-empty">（本页没有可提取的文字或图形）</div>')
        html_parts.extend(shapes_html)
        html_parts.append("</div></section>")

    return ParseOutput("pptx", len(slides), "".join(html_parts), blocks, warnings, len(blocks))
