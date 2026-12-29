"""代码项目解析：把一个文件夹里的源码 / 文本文件渲染成可阅读的预览，并按文件/函数切块。

- 预览：顶部文件目录 + 每个文件一节，代码带行号、基础语法着色；每个函数/类是一块 `.code-chunk`，
  带 `data-file-idx` / `data-start-line`，定位锚点类型 `code_block`。
- 建树：blocks 里每块带 file / file_idx / chunk_title / start_line / end_line，
  tree_builder 按「项目 → 文件夹 → 文件 → 函数/代码块」建树。
"""
import re
from dataclasses import dataclass
from html import escape
from pathlib import Path

from ...utils import clip
from ..storage import CODE_MAX_FILES, CODE_MAX_FILE_BYTES, is_code_path
from .common import ParseContext, ParseOutput

# 扩展名 → (显示语言名, 高亮族)
_LANG_MAP = {
    ".c": ("C", "brace"), ".h": ("C/C++ 头文件", "brace"),
    ".cpp": ("C++", "brace"), ".cc": ("C++", "brace"), ".cxx": ("C++", "brace"),
    ".hpp": ("C++ 头文件", "brace"), ".hh": ("C++ 头文件", "brace"), ".hxx": ("C++ 头文件", "brace"),
    ".ino": ("Arduino", "brace"), ".pde": ("Processing", "brace"),
    ".py": ("Python", "python"), ".pyw": ("Python", "python"),
    ".js": ("JavaScript", "brace"), ".jsx": ("React JSX", "brace"),
    ".ts": ("TypeScript", "brace"), ".tsx": ("React TSX", "brace"),
    ".mjs": ("JavaScript", "brace"), ".cjs": ("JavaScript", "brace"),
    ".vue": ("Vue", "markup"), ".svelte": ("Svelte", "markup"),
    ".java": ("Java", "brace"), ".kt": ("Kotlin", "brace"), ".kts": ("Kotlin", "brace"),
    ".cs": ("C#", "brace"), ".go": ("Go", "brace"), ".rs": ("Rust", "brace"),
    ".rb": ("Ruby", "hash"), ".php": ("PHP", "brace"), ".swift": ("Swift", "brace"),
    ".m": ("Objective-C", "brace"), ".mm": ("Objective-C++", "brace"),
    ".lua": ("Lua", "hash"), ".r": ("R", "hash"), ".pl": ("Perl", "hash"),
    ".sh": ("Shell", "hash"), ".bash": ("Shell", "hash"), ".zsh": ("Shell", "hash"),
    ".ps1": ("PowerShell", "hash"), ".bat": ("批处理", "plain"), ".cmd": ("批处理", "plain"),
    ".sql": ("SQL", "plain"), ".html": ("HTML", "markup"), ".htm": ("HTML", "markup"),
    ".css": ("CSS", "markup"), ".scss": ("SCSS", "markup"), ".sass": ("Sass", "markup"), ".less": ("Less", "markup"),
    ".json": ("JSON", "plain"), ".yaml": ("YAML", "hash"), ".yml": ("YAML", "hash"),
    ".toml": ("TOML", "hash"), ".ini": ("INI", "hash"), ".cfg": ("配置文件", "hash"),
    ".conf": ("配置文件", "hash"), ".xml": ("XML", "markup"),
    ".md": ("Markdown", "plain"), ".txt": ("文本", "plain"),
    ".cmake": ("CMake", "hash"), ".gradle": ("Gradle", "brace"),
    ".properties": ("Properties", "hash"),
}
_FILE_LANG = {
    "makefile": ("Makefile", "hash"), "dockerfile": ("Dockerfile", "hash"),
    "cmakelists.txt": ("CMake", "hash"), "platformio.ini": ("PlatformIO", "hash"),
    ".gitignore": ("Git 配置", "hash"), ".editorconfig": ("配置", "hash"),
    "requirements.txt": ("依赖清单", "plain"), "package.json": ("JSON", "plain"),
    "tsconfig.json": ("JSON", "plain"),
}

_KEYWORDS = {
    "if", "else", "elif", "for", "while", "do", "switch", "case", "default", "break", "continue",
    "return", "class", "struct", "enum", "interface", "union", "namespace", "using", "typedef",
    "template", "typename", "public", "private", "protected", "static", "const", "constexpr",
    "volatile", "extern", "inline", "virtual", "override", "final", "void", "int", "float",
    "double", "char", "long", "short", "unsigned", "signed", "bool", "boolean", "string", "str",
    "true", "false", "null", "nullptr", "none", "None", "True", "False", "import", "from", "as",
    "def", "async", "await", "yield", "lambda", "try", "except", "finally", "raise", "with",
    "throw", "new", "delete", "extends", "implements", "super", "this", "self", "let", "var",
    "function", "export", "module", "require", "package", "func", "go", "defer", "chan", "map",
    "range", "select", "type", "match", "fn", "impl", "trait", "mut", "pub", "use", "where",
    "sizeof", "operator", "friend", "explicit", "auto", "register", "goto", "assert",
}

# 各高亮族的关键词子集：避免把普通英文单词误染成关键字
_LANG_KEYWORDS = {
    "python": {
        "def", "class", "import", "from", "as", "return", "if", "elif", "else", "for", "while",
        "break", "continue", "pass", "yield", "lambda", "try", "except", "finally", "raise",
        "with", "async", "await", "in", "is", "not", "and", "or", "None", "True", "False",
        "global", "nonlocal", "assert", "del", "self",
    },
    "brace": {
        "if", "else", "for", "while", "do", "switch", "case", "default", "break", "continue",
        "return", "class", "struct", "enum", "interface", "namespace", "using", "typedef",
        "template", "typename", "public", "private", "protected", "static", "const", "constexpr",
        "volatile", "extern", "inline", "virtual", "override", "void", "int", "float", "double",
        "char", "long", "short", "unsigned", "signed", "bool", "boolean", "string", "true",
        "false", "null", "nullptr", "import", "export", "from", "function", "let", "var", "new",
        "delete", "this", "super", "extends", "implements", "try", "catch", "finally", "throw",
        "async", "await", "package", "func", "go", "defer", "type", "fn", "impl", "trait",
        "mut", "pub", "use", "range", "sizeof", "auto", "define",
    },
    "hash": {
        "if", "then", "else", "elif", "fi", "for", "in", "do", "done", "while", "case", "esac",
        "function", "return", "end", "def", "class", "import", "from", "as", "true", "false",
        "null", "local", "export", "set", "echo",
    },
    "markup": {
        "import", "from", "export", "default", "const", "let", "var", "function", "return",
        "if", "else", "class", "true", "false", "null", "new", "this",
    },
    "plain": set(),
}

_CTRL_WORDS = {
    "if", "for", "while", "switch", "catch", "else", "do", "try", "return", "sizeof", "case",
    "default", "new", "delete", "throw", "foreach", "elif", "synchronized", "lock", "using",
}


@dataclass
class Chunk:
    name: str
    start: int  # 1-based（含）
    end: int  # 1-based（含）
    text: str


def _lang_info(filename: str) -> tuple[str, str]:
    low = Path(filename).name.lower()
    if low in _FILE_LANG:
        return _FILE_LANG[low]
    info = _LANG_MAP.get(Path(low).suffix)
    if info:
        return info
    return ("文本", "plain")


def _detect_family(filename: str) -> str:
    return _lang_info(filename)[1]


# ---------------- 切块 ----------------


def _chunk_python(lines: list[str]) -> list[Chunk]:
    starts: list[tuple[int, str]] = []
    for i, line in enumerate(lines):
        m = re.match(r"^(async\s+def|def)\s+([A-Za-z_]\w*)", line) or re.match(r"^(class)\s+([A-Za-z_]\w*)", line)
        if not m:
            continue
        s = i
        # 把紧挨着的装饰器行算进同一个块
        k = i - 1
        while k >= 0 and lines[k].startswith("@"):
            s = k
            k -= 1
        name = f"{m.group(1)} {m.group(2)}"
        if starts and starts[-1][0] >= s:
            continue
        starts.append((s, name))

    chunks: list[Chunk] = []
    if not starts:
        return _chunk_fallback(lines)
    first = starts[0][0]
    if any(l.strip() for l in lines[:first]):
        chunks.append(Chunk("文件头部", 1, max(1, first), "\n".join(lines[:first])))
    for idx, (s, name) in enumerate(starts):
        e = (starts[idx + 1][0] - 1) if idx + 1 < len(starts) else len(lines) - 1
        # 去掉块尾空白行
        while e > s and not lines[e].strip():
            e -= 1
        chunks.append(Chunk(name, s + 1, e + 1, "\n".join(lines[s : e + 1])))
    return chunks


def _strip_c_line(line: str, state: dict) -> str:
    """去掉字符串、// 注释、/* */ 注释，只留用于数花括号的骨架。"""
    out: list[str] = []
    i = 0
    n = len(line)
    in_str: str | None = None
    while i < n:
        if state.get("block"):
            j = line.find("*/", i)
            if j == -1:
                return "".join(out)
            state["block"] = False
            i = j + 2
            continue
        ch = line[i]
        if in_str:
            if ch == "\\":
                i += 2
                continue
            if ch == in_str:
                in_str = None
            i += 1
            continue
        if ch in ('"', "'"):
            in_str = ch
            i += 1
            continue
        if ch == "/" and i + 1 < n and line[i + 1] == "*":
            state["block"] = True
            i += 2
            continue
        if ch == "/" and i + 1 < n and line[i + 1] == "/":
            break
        out.append(ch)
        i += 1
    return "".join(out)


_DEF_CLASS_RE = re.compile(
    r"^(?:export\s+|public\s+|private\s+|protected\s+|abstract\s+|final\s+|static\s+|sealed\s+|internal\s+|open\s+|data\s+)*"
    r"(?:class|struct|interface|enum|namespace|union|trait|protocol|record|object)\s+([A-Za-z_]\w*)"
)
_ARROW_RE = re.compile(
    r"(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*=\s*(?:async\s*)?(?:\([^)]*\)|[A-Za-z_$][\w$]*)\s*=>"
)


def _brace_def_name(line: str, skeleton: str, next_skeleton: str) -> str | None:
    s = line.strip()
    if not s or s.startswith("#") or s.startswith("//") or s.startswith("/*") or s.startswith("*"):
        return None
    m = _DEF_CLASS_RE.match(s)
    if m:
        return m.group(1)
    if "{" not in skeleton and "{" not in next_skeleton:
        return None
    m = _ARROW_RE.search(s)
    if m:
        return f"{m.group(1)}()"
    if "(" not in skeleton or ")" not in skeleton:
        return None
    if s.endswith(";"):
        return None
    head = skeleton.split("(", 1)[0].strip()
    words = re.findall(r"[A-Za-z_$~][\w$~:]*", head)
    if not words:
        return None
    name = words[-1]
    short = name.split("::")[-1].lower()
    first_word = (re.match(r"[A-Za-z_$]+", s) or [""])[0].lower()
    if short in _CTRL_WORDS or first_word in _CTRL_WORDS:
        return None
    if first_word in {"else", "do", "try", "catch", "finally"}:
        return None
    return f"{name}()"


def _chunk_brace(lines: list[str]) -> list[Chunk]:
    n = len(lines)
    chunks: list[Chunk] = []
    gap_start = 0
    depth = 0
    gap_state = {"block": False}
    i = 0

    def flush_gap(end_exclusive: int, name: str = "全局代码 / 文件头部") -> None:
        nonlocal gap_start
        end = end_exclusive - 1
        while end >= gap_start and not lines[end].strip():
            end -= 1
        if end >= gap_start and any(l.strip() for l in lines[gap_start : end + 1]):
            chunks.append(Chunk(name, gap_start + 1, end + 1, "\n".join(lines[gap_start : end + 1])))
        gap_start = end_exclusive

    while i < n:
        line = lines[i]
        # 找下一条非空行的骨架，用于「左花括号写在下一行」的风格
        j = i + 1
        while j < n and not lines[j].strip():
            j += 1
        next_skel = ""
        if j < n:
            tmp = {"block": False}
            next_skel = _strip_c_line(lines[j], tmp)

        if depth == 0:
            sk = _strip_c_line(line, {"block": False})
            name = _brace_def_name(line, sk, next_skel)
            if name:
                flush_gap(i)
                state = {"block": False}
                d = 0
                opened = False
                end = n - 1
                for k in range(i, n):
                    clean = _strip_c_line(lines[k], state)
                    if "{" in clean:
                        opened = True
                    d += clean.count("{") - clean.count("}")
                    if opened and d <= 0:
                        end = k
                        break
                if not opened:
                    # 防御：签名没有花括号（极少见），只吃这一行
                    end = i
                while end > i and not lines[end].strip():
                    end -= 1
                chunks.append(Chunk(name, i + 1, end + 1, "\n".join(lines[i : end + 1])))
                i = end + 1
                gap_start = i
                depth = 0
                gap_state = {"block": False}
                continue

        # 非定义行：累计花括号深度，确保全局初始化块不误判
        clean = _strip_c_line(line, gap_state if depth >= 0 else {"block": False})
        depth += clean.count("{") - clean.count("}")
        if depth < 0:
            depth = 0
        i += 1

    flush_gap(n, "文件其余代码")
    return chunks or _chunk_fallback(lines)


def _chunk_fallback(lines: list[str], size: int = 40) -> list[Chunk]:
    if not lines:
        return [Chunk("空文件", 1, 1, "")]
    chunks: list[Chunk] = []
    for s in range(0, len(lines), size):
        e = min(len(lines), s + size) - 1
        chunks.append(Chunk(f"第 {s + 1}-{e + 1} 行", s + 1, e + 1, "\n".join(lines[s : e + 1])))
    return chunks


def _chunk_file(lines: list[str], filename: str) -> list[Chunk]:
    family = _detect_family(filename)
    if family == "python":
        return _chunk_python(lines)
    if family == "brace":
        return _chunk_brace(lines)
    return _chunk_fallback(lines)


# ---------------- 基础语法着色 ----------------


def _highlight_line(line: str, family: str) -> str:
    if family == "plain":
        return escape(line)
    keywords = _LANG_KEYWORDS.get(family, set())
    hash_comment = family == "hash"
    parts: list[str] = []
    i = 0
    n = len(line)
    plain_start = 0
    while i < n:
        ch = line[i]
        # 注释
        is_comment = False
        if hash_comment and ch == "#":
            is_comment = True
        elif family in ("brace", "markup") and ch == "/" and i + 1 < n and line[i + 1] == "/":
            is_comment = True
        if is_comment:
            if i > plain_start:
                parts.append(_highlight_words(line[plain_start:i], keywords))
            parts.append(f'<span class="tok-com">{escape(line[i:])}</span>')
            return "".join(parts)
        # 字符串
        if ch in ('"', "'", "`"):
            if i > plain_start:
                parts.append(_highlight_words(line[plain_start:i], keywords))
            j = i + 1
            while j < n:
                if line[j] == "\\":
                    j += 2
                    continue
                if line[j] == ch:
                    j += 1
                    break
                j += 1
            parts.append(f'<span class="tok-str">{escape(line[i:j])}</span>')
            i = j
            plain_start = i
            continue
        i += 1
    if plain_start < n:
        parts.append(_highlight_words(line[plain_start:], keywords))
    return "".join(parts)


def _highlight_words(text: str, keywords: set[str]) -> str:
    if not keywords:
        return escape(text)
    out: list[str] = []
    pos = 0
    for m in re.finditer(r"\b\d+(?:\.\d+)?\b|\b[A-Za-z_]\w*\b", text):
        if m.start() > pos:
            out.append(escape(text[pos : m.start()]))
        w = m.group(0)
        if w[0].isdigit():
            out.append(f'<span class="tok-num">{escape(w)}</span>')
        elif w in keywords:
            out.append(f'<span class="tok-kw">{escape(w)}</span>')
        else:
            out.append(escape(w))
        pos = m.end()
    if pos < len(text):
        out.append(escape(text[pos:]))
    return "".join(out)


# ---------------- 主入口 ----------------


def _decode(data: bytes) -> str | None:
    for enc in ("utf-8-sig", "utf-8", "gbk", "latin-1"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    return None


def _render_file_html(file_idx: int, rel: str, lang_name: str, family: str, lines: list[str], chunks: list[Chunk]) -> str:
    parts: list[str] = []
    parts.append(
        f'<section class="code-file" id="file-{file_idx}" data-file-idx="{file_idx}" data-file="{escape(rel)}">'
        f'<div class="code-file-head"><span class="code-file-path">{escape(rel)}</span>'
        f'<span class="code-file-meta">{escape(lang_name)} · {len(lines)} 行</span></div>'
    )
    for ch in chunks:
        s = max(1, min(ch.start, len(lines) or 1))
        e = max(s, min(ch.end, len(lines) or 1))
        parts.append(
            f'<div class="code-chunk" data-file-idx="{file_idx}" data-start-line="{s}" data-end-line="{e}">'
            f'<div class="code-chunk-head"><span class="code-chunk-name">{escape(ch.name)}</span>'
            f'<span class="code-chunk-range">L{s}-L{e}</span></div>'
            '<div class="code-lines">'
        )
        for line_no in range(s, e + 1):
            txt = lines[line_no - 1] if line_no - 1 < len(lines) else ""
            highlighted = _highlight_line(txt, family) if txt else ""
            parts.append(
                f'<div class="cl" data-line="{line_no}"><span class="cl-no">{line_no}</span>'
                f'<span class="cl-tx">{highlighted}</span></div>'
            )
        parts.append("</div></div>")
    parts.append("</section>")
    return "".join(parts)


def parse_code(path: Path, ctx: ParseContext) -> ParseOutput:
    warnings: list[str] = []
    root = path if path.is_dir() else path.parent
    files: list[Path] = []
    if path.is_file():
        files = [path]
    else:
        for p in sorted(root.rglob("*"), key=lambda x: x.as_posix().lower()):
            if not p.is_file():
                continue
            try:
                rel = p.relative_to(root).as_posix()
            except ValueError:
                continue
            if rel.startswith("."):
                continue
            if not is_code_path(rel):
                continue
            files.append(p)
            if len(files) >= CODE_MAX_FILES:
                warnings.append(f"文件数超过 {CODE_MAX_FILES}，后面的文件已忽略")
                break
    if not files:
        warnings.append("文件夹里没有找到可查看的代码或文本文件")

    blocks: list[dict] = []
    file_metas: list[tuple[str, str, int]] = []
    toc_items: list[str] = []
    body_parts: list[str] = []
    total_lines = 0
    file_idx = 0
    for p in files:
        rel = p.name if path.is_file() else p.relative_to(root).as_posix()
        try:
            data = p.read_bytes()
        except OSError:
            warnings.append(f"读取失败，已跳过：{rel}")
            continue
        if len(data) > CODE_MAX_FILE_BYTES:
            warnings.append(f"文件过大（超过 {CODE_MAX_FILE_BYTES // 1024} KB），已跳过：{rel}")
            continue
        text = _decode(data)
        if text is None or "\x00" in text:
            warnings.append(f"疑似二进制文件，已跳过：{rel}")
            continue
        text = text.replace("\r\n", "\n").replace("\r", "\n")
        lines = text.split("\n")
        # 去掉文件末尾多余空行，但保留行号一致
        while len(lines) > 1 and not lines[-1].strip():
            lines.pop()
        lang_name, family = _lang_info(rel)
        chunks = _chunk_file(lines, rel)
        file_metas.append((rel, lang_name, len(lines)))
        total_lines += len(lines)
        toc_items.append(
            f'<li><a href="#file-{file_idx}">{escape(rel)}</a>'
            f'<span class="code-toc-meta">{escape(lang_name)} · {len(lines)} 行</span></li>'
        )
        body_parts.append(_render_file_html(file_idx, rel, lang_name, family, lines, chunks))
        for ci, ch in enumerate(chunks):
            first_line = next((l for l in lines[ch.start - 1 : ch.end] if l.strip()), "")
            code_text = "\n".join(lines[ch.start - 1 : ch.end])
            block_text = f"{rel} · {ch.name}（L{ch.start}-L{ch.end}）\n{code_text}".strip()
            blocks.append(
                {
                    "kind": "code_block",
                    "text": block_text,
                    "level": 2,
                    "anchor_type": "code_block",
                    "anchor_value": {
                        "file_idx": file_idx,
                        "file": rel,
                        "start_line": ch.start,
                        "end_line": ch.end,
                        "quote": clip(first_line.strip() or ch.name, 80),
                    },
                    "asset_id": None,
                    "file": rel,
                    "file_idx": file_idx,
                    "file_lang": lang_name,
                    "chunk_title": ch.name,
                    "start_line": ch.start,
                    "end_line": ch.end,
                    "is_file_start": ci == 0,
                }
            )
        file_idx += 1

    toc = (
        '<details class="code-toc" open>'
        f'<summary>项目文件（{len(file_metas)} 个文件，共 {total_lines} 行）</summary>'
        f'<ul>{"".join(toc_items)}</ul></details>'
    )
    body_html = toc + "".join(body_parts)
    return ParseOutput("code", len(file_metas), body_html, blocks, warnings, len(blocks))
