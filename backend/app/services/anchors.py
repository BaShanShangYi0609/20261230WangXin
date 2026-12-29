"""锚点类型与 bbox 归一化工具。"""
from ..utils import clip, norm_space

# 四种内容锚点 + 手工节点用的 virtual
ANCHOR_TYPES = ("docx_para", "pptx_shape", "pdf_bbox", "image_bbox", "virtual")


def normalize_bbox(x0: float, y0: float, x1: float, y1: float, width: float, height: float) -> list[float] | None:
    """把绝对坐标换算成 0~1 的比例框 [x0, y0, x1, y1]，原点左上。宽高异常时返回 None。"""
    if not width or not height or width <= 0 or height <= 0:
        return None
    return [
        round(max(0.0, min(1.0, x0 / width)), 4),
        round(max(0.0, min(1.0, y0 / height)), 4),
        round(max(0.0, min(1.0, x1 / width)), 4),
        round(max(0.0, min(1.0, y1 / height)), 4),
    ]


def make_anchor(anchor_type: str, raw: dict, quote: str = "") -> dict:
    """统一补上 quote（兜底搜索用的原文片段），并裁到 80 字。"""
    anchor = dict(raw)
    anchor["quote"] = clip(quote or norm_space(str(raw.get("quote") or "")), 80)
    return anchor
