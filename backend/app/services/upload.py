"""上传文件分块落盘，同时卡大小上限。"""
from pathlib import Path

from fastapi import UploadFile

from ..config import settings
from ..errors import ApiError

CHUNK = 1024 * 1024


async def save_upload(file: UploadFile, dest: Path, max_bytes: int | None = None) -> int:
    """把 UploadFile 写到 dest（临时文件），返回字节数；超限抛 FILE_TOO_LARGE，空文件抛 VALIDATION_ERROR。"""
    if max_bytes is None:
        max_bytes = settings.max_upload_mb * 1024 * 1024
    dest.parent.mkdir(parents=True, exist_ok=True)
    size = 0
    try:
        with dest.open("wb") as out:
            while True:
                chunk = await file.read(CHUNK)
                if not chunk:
                    break
                size += len(chunk)
                if size > max_bytes:
                    out.close()
                    dest.unlink(missing_ok=True)
                    raise ApiError("FILE_TOO_LARGE", f"文件超过 {settings.max_upload_mb} MB 上限", 413)
                out.write(chunk)
    except ApiError:
        raise
    if size == 0:
        dest.unlink(missing_ok=True)
        raise ApiError("VALIDATION_ERROR", "上传的文件是空的", 400)
    return size
