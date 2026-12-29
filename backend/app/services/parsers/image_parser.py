"""图片解析：原图存成资产 + OCR 文本；整图一个根节点，每条 OCR 文本行一个子节点（带归一化 bbox）。

anchor 都是 image_bbox：{asset_id, bbox: [x0,y0,x1,y1], quote}，前端在图片上套高亮框。
OCR 通过 ocr.recognize() 调用；没装引擎时回退 stub 返回空结果。
"""
from html import escape
from pathlib import Path

from ...utils import clip
from ..ocr import recognize
from ..storage import absolute_path
from .common import ParseContext, ParseOutput

MAX_OCR_LINES = 200


def parse_image(path: Path, ctx: ParseContext) -> ParseOutput:
    data = path.read_bytes()
    ext = (path.suffix.lstrip(".") or "png").lower()
    mime = {
        "png": "image/png",
        "jpg": "image/jpeg",
        "jpeg": "image/jpeg",
        "webp": "image/webp",
        "bmp": "image/bmp",
    }.get(ext, "application/octet-stream")

    asset = ctx.add_asset(data, ext, mime, asset_type="image")

    res = recognize(absolute_path(asset.path))
    for w in res.warnings:
        ctx.warnings.append(w)
    asset.ocr_text = res.text or None
    lines = res.lines[:MAX_OCR_LINES]
    if res.engine != "stub":
        ctx.warnings.append(f"OCR 引擎：{res.engine}，识别到 {len(lines)} 行文字")

    body = (
        f'<div class="img-wrap" data-block-idx="0" data-asset-id="{asset.id}">'
        f'<img src="/api/assets/{asset.id}" data-asset-id="{asset.id}" alt="{escape(clip(res.text, 40))}">'
        "</div>"
    )

    # 根节点：整张图
    blocks: list[dict] = [
        {
            "kind": "image",
            "text": res.text,
            "level": 0,
            "anchor_type": "image_bbox",
            "anchor_value": {"asset_id": asset.id, "bbox": [0, 0, 1, 1], "quote": clip(res.text, 80)},
            "asset_id": asset.id,
        }
    ]
    # 子节点：每条 OCR 文本行，bbox 是它在图里的位置
    for ln in lines:
        blocks.append(
            {
                "kind": "ocr_line",
                "text": ln.text,
                "level": 1,
                "anchor_type": "image_bbox",
                "anchor_value": {"asset_id": asset.id, "bbox": ln.bbox, "quote": clip(ln.text, 80)},
                "asset_id": asset.id,
            }
        )

    return ParseOutput("image", 1, body, blocks, [], 1)
