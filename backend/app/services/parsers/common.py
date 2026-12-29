"""各解析器共用的数据结构：解析结果块、上下文（保存资产、收集警告）。"""
from dataclasses import dataclass, field

from ...models import Asset
from ...utils import image_size, now_iso
from .. import storage


@dataclass
class ParseOutput:
    doc_type: str
    page_count: int
    body_html: str  # 预览正文 HTML 片段（不含 head/CSS）
    blocks: list[dict] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    block_count: int = 0


class ParseContext:
    """解析过程中需要写库/落盘时用的小助手。"""

    def __init__(self, db, doc):
        self.db = db
        self.doc = doc
        self.warnings: list[str] = []

    def add_asset(self, data: bytes, ext: str, mime: str, asset_type: str = "image", ocr_text: str | None = None) -> Asset:
        """保存一张图片资产：先插入记录拿 id，再写到 assets/{doc_id}/a{id}.{ext}。"""
        width, height = image_size(data)
        asset = Asset(
            doc_id=self.doc.id,
            type=asset_type,
            path="",
            mime=mime,
            width=width,
            height=height,
            ocr_text=ocr_text,
            created_at=now_iso(),
        )
        self.db.add(asset)
        self.db.flush()  # flush 后 asset.id 就有值了
        rel = f"assets/{self.doc.id}/a{asset.id}.{ext}"
        storage.write_bytes(rel, data)
        asset.path = rel
        return asset
