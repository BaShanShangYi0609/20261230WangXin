"""资产（图片）读取接口。"""
from mimetypes import guess_type

from fastapi import APIRouter, Depends
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from ..db import get_db
from ..errors import ApiError
from ..models import Asset
from ..schemas import AssetOut
from ..ser import asset_out
from ..services import storage

router = APIRouter(prefix="/api/assets", tags=["assets"])


def _get_asset_or_404(db: Session, asset_id: int) -> Asset:
    asset = db.get(Asset, asset_id)
    if asset is None:
        raise ApiError("ASSET_NOT_FOUND", f"资产 {asset_id} 不存在", 404)
    return asset


@router.get("/{asset_id}", response_class=FileResponse)
def get_asset_file(asset_id: int, db: Session = Depends(get_db)):
    asset = _get_asset_or_404(db, asset_id)
    path = storage.absolute_path(asset.path)
    if not path.exists():
        raise ApiError("ASSET_NOT_FOUND", "资产文件已丢失", 404)
    media_type = asset.mime or guess_type(str(path))[0] or "application/octet-stream"
    return FileResponse(
        path,
        media_type=media_type,
        headers={"Cache-Control": "public, max-age=31536000, immutable"},
    )


@router.get("/{asset_id}/meta", response_model=AssetOut)
def get_asset_meta(asset_id: int, db: Session = Depends(get_db)):
    return asset_out(_get_asset_or_404(db, asset_id))
