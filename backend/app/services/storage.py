"""磁盘存储：所有文件都落在 DATA_DIR 下，路径一律由后端生成、数据库里存相对路径。"""
import os
import re
import stat
import uuid
from pathlib import Path

from ..config import settings

# 允许上传的扩展名 → doc_type
EXT_TO_DOC_TYPE = {
    ".docx": "docx",
    ".pptx": "pptx",
    ".pdf": "pdf",
    ".png": "image",
    ".jpg": "image",
    ".jpeg": "image",
    ".webp": "image",
    ".bmp": "image",
}
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".bmp"}

# 代码 / 文本项目：支持查看的源码与常见文本文件（扩展名统一小写）
CODE_EXTS = {
    ".c", ".h", ".cpp", ".cc", ".cxx", ".hpp", ".hh", ".hxx", ".ino", ".pde",
    ".py", ".pyw", ".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".vue", ".svelte",
    ".java", ".kt", ".kts", ".cs", ".go", ".rs", ".rb", ".php", ".swift", ".m", ".mm",
    ".lua", ".r", ".pl", ".sh", ".bash", ".zsh", ".ps1", ".bat", ".cmd",
    ".sql", ".html", ".htm", ".css", ".scss", ".sass", ".less",
    ".json", ".yaml", ".yml", ".toml", ".ini", ".cfg", ".conf", ".xml",
    ".md", ".txt", ".cmake", ".gradle", ".properties", ".example",
}
CODE_FILENAMES = {
    "makefile", "dockerfile", "cmakelists.txt", "platformio.ini", ".gitignore",
    ".editorconfig", "requirements.txt", "package.json", "tsconfig.json",
}
# 上传文件夹 / 解析时跳过的目录
IGNORED_DIRS = {
    ".git", ".svn", ".hg", ".idea", ".vscode", "node_modules", "__pycache__",
    ".venv", "venv", "env", ".pytest_cache", ".cache", "dist", "build", "out",
    "target", ".next", ".nuxt", "coverage", "bin", "obj", ".mypy_cache",
}
CODE_MAX_FILES = 300
CODE_MAX_FILE_BYTES = 512 * 1024
CODE_MAX_TOTAL_BYTES = 12 * 1024 * 1024
_ENV_FILE_RE = re.compile(r"\.env(?:\.|$)", re.I)


def is_code_path(rel_path: str) -> bool:
    """判断相对路径是否是允许查看的代码 / 文本文件（忽略依赖、构建产物目录）。"""
    parts = [p for p in (rel_path or "").replace("\\", "/").split("/") if p and p != "."]
    if not parts:
        return False
    if any(p in IGNORED_DIRS for p in parts[:-1]):
        return False
    name = parts[-1]
    low = name.lower()
    # .env、.env.local、prod.env 等可能存放密钥，不作为源码上传，更不能随生成请求发给模型。
    if _ENV_FILE_RE.search(low):
        return False
    if low in CODE_FILENAMES:
        return True
    suffix = Path(low).suffix
    return suffix in CODE_EXTS
MIME_BY_EXT = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".bmp": "image/bmp",
    ".gif": "image/gif",
    ".svg": "image/svg+xml",
}


def data_dir() -> Path:
    p = Path(settings.data_dir)
    p.mkdir(parents=True, exist_ok=True)
    return p


def ensure_dirs() -> None:
    for name in ("uploads", "previews", "assets", "exports", "tmp"):
        (data_dir() / name).mkdir(parents=True, exist_ok=True)


def absolute_path(rel: str) -> Path:
    """相对路径 → 绝对路径。rel 只接受后端自己生成的字符串，不接用户输入。"""
    return data_dir() / rel


def new_tmp_path(ext: str) -> Path:
    (data_dir() / "tmp").mkdir(parents=True, exist_ok=True)
    return data_dir() / "tmp" / f"{uuid.uuid4().hex}{ext}"


def _ensure_parent(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def write_bytes(rel: str, data: bytes) -> Path:
    path = _ensure_parent(absolute_path(rel))
    path.write_bytes(data)
    return path


def write_text(rel: str, text: str) -> Path:
    path = _ensure_parent(absolute_path(rel))
    path.write_text(text, encoding="utf-8")
    return path


def move_into_place(src: Path, rel: str) -> Path:
    dest = _ensure_parent(absolute_path(rel))
    os.replace(src, dest)
    return dest


def lock_readonly(path: Path) -> None:
    """把原文件设成只读，防止任何代码路径意外改写它。"""
    try:
        os.chmod(path, stat.S_IREAD)
    except OSError:
        pass


def _unlock(path: Path) -> None:
    try:
        os.chmod(path, stat.S_IREAD | stat.S_IWRITE)
    except OSError:
        pass


def remove_path(rel_or_path) -> None:
    """删除文件或目录；Windows 上只读文件要先恢复写权限才删得掉。"""
    path = rel_or_path if isinstance(rel_or_path, Path) else absolute_path(str(rel_or_path))
    if path.is_dir():
        for p in sorted(path.rglob("*"), key=lambda x: len(x.parts), reverse=True):
            _unlock(p)
            if p.is_dir():
                p.rmdir()
            else:
                p.unlink(missing_ok=True)
        _unlock(path)
        path.rmdir()
    elif path.exists():
        _unlock(path)
        path.unlink(missing_ok=True)
