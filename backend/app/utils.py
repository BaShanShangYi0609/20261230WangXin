"""零碎小工具：时间戳、文本归一化、图片尺寸、标题截断。"""
import io
import re
from datetime import datetime, timezone
from pathlib import Path

_WS = re.compile(r"\s+")


def now_iso() -> str:
    """UTC 时间，形如 2026-12-29T06:20:00Z。"""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def squash(text: str) -> str:
    """去掉所有空白，用于段落文本比对（加粗、换行造成的空白差异不算不同）。"""
    return _WS.sub("", text or "")


def norm_space(text: str) -> str:
    """把连续空白压成一个空格并去掉首尾。"""
    return _WS.sub(" ", text or "").strip()


def clip(text: str, n: int) -> str:
    """压成单行并截断到 n 个字符，超长加省略号。"""
    t = norm_space(text)
    if len(t) <= n:
        return t
    return t[:n].rstrip() + "…"


def image_size(data: bytes):
    """用 Pillow 读宽高；读不出来（缺 Pillow 或坏图）就返回 (None, None)。"""
    try:
        from PIL import Image

        with Image.open(io.BytesIO(data)) as im:
            return im.size
    except Exception:
        return (None, None)


def title_from_filename(filename: str) -> str:
    stem = Path(filename or "").stem.strip()
    return stem or "未命名文档"
