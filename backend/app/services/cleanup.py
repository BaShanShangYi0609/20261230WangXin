"""数据库提交成功后的文件清理。"""
import logging
from collections.abc import Iterable

from . import storage

logger = logging.getLogger(__name__)


def remove_files_best_effort(paths: Iterable[str], *, reason: str) -> None:
    """删除已经不再被数据库引用的文件。

    只能在数据库事务提交成功之后调用。文件被占用或权限不足时只记日志，
    不能反过来把已经成功的数据删除报成失败；残留文件可由后续维护清理。
    """
    for rel in dict.fromkeys(p for p in paths if p):
        try:
            storage.remove_path(rel)
        except Exception:
            logger.warning("%s：清理文件失败 %s", reason, rel, exc_info=True)
