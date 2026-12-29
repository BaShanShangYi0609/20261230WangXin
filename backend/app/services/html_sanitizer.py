"""Markdown 生成 HTML 的白名单净化（预览、打印、HTML 导出共用）。

Markdown 允许内嵌原始 HTML，而 python-markdown 会原样保留 <script>、事件属性等。
这里只保留排版所需的标签/属性和安全链接；笔记用的 span.wl-note 会保留。
"""
import re
from urllib.parse import urlsplit

from bs4 import BeautifulSoup, Comment, Doctype, ProcessingInstruction

_ALLOWED_TAGS = {
    "h1", "h2", "h3", "h4", "h5", "h6", "p", "br", "hr",
    "blockquote", "ul", "ol", "li", "dl", "dt", "dd",
    "pre", "code", "strong", "em", "b", "i", "del", "ins", "mark", "small", "sup", "sub", "abbr",
    "span", "div", "section", "figure", "figcaption", "details", "summary",
    "table", "caption", "thead", "tbody", "tfoot", "tr", "th", "td",
    "a", "img",
}

# 这些标签连同内容一起丢弃，不能只拆标签（style/iframe 等的内容仍有风险）。
_DROP_TAGS = {
    "script", "style", "iframe", "frame", "frameset", "object", "embed", "applet",
    "svg", "math", "template", "noscript", "form", "input", "button", "textarea",
    "select", "option", "meta", "link", "base", "audio", "video", "source", "track", "canvas",
}
_ALLOWED_CLASSES = {"wl-note", "mermaid", "footnote", "footnote-ref", "footnote-backref"}
_LANGUAGE_CLASS_RE = re.compile(r"^language-[a-z0-9_+-]+$", re.I)
_SAFE_ID_RE = re.compile(r"^[A-Za-z0-9_.:-]{1,128}$")
_SAFE_SIZE_RE = re.compile(r"^\d{1,4}(?:\.\d{1,2})?(?:%|px)?$", re.I)


def _safe_url(value: str, *, image: bool) -> str | None:
    # 浏览器会忽略 URL 里的制表符/换行，检查前先去掉控制字符和首尾空白。
    cleaned = "".join(ch for ch in value if ord(ch) >= 32 and ord(ch) != 127).strip()
    if not cleaned:
        return None
    try:
        scheme = urlsplit(cleaned).scheme.lower()
    except ValueError:
        return None
    if scheme:
        allowed = {"http", "https"} if image else {"http", "https", "mailto"}
        return cleaned if scheme in allowed else None
    # 无 scheme：站内路径、锚点、相对地址。
    return cleaned


def _clean_class(value: str) -> str | None:
    tokens = [t for t in value.split() if t in _ALLOWED_CLASSES or _LANGUAGE_CLASS_RE.fullmatch(t)]
    return " ".join(tokens) or None


def _clean_attr(tag: str, attr: str, value: object) -> str | None:
    if isinstance(value, list):
        value = " ".join(str(v) for v in value)
    text = str(value)
    if attr == "class":
        return _clean_class(text)
    if attr == "title" or attr == "alt":
        return text
    if attr == "href":
        return _safe_url(text, image=False) if tag == "a" else None
    if attr == "src":
        return _safe_url(text, image=True) if tag == "img" else None
    if attr == "id":
        return text if _SAFE_ID_RE.fullmatch(text) else None
    if attr in ("colspan", "rowspan"):
        return text if text.isdigit() and 1 <= int(text) <= 100 else None
    if attr in ("width", "height"):
        return text if _SAFE_SIZE_RE.fullmatch(text) else None
    if attr == "align":
        return text.lower() if text.lower() in {"left", "center", "right", "justify"} else None
    if attr == "start":
        return text if re.fullmatch(r"-?\d{1,6}", text) else None
    if attr == "open":
        return ""
    return None


def _allowed_attr(tag: str, attr: str) -> bool:
    if attr in {"title", "class"}:
        return True
    if attr == "id":
        return tag in {"a", "li", "h1", "h2", "h3", "h4", "h5", "h6", "div", "span", "section"}
    if attr == "href":
        return tag == "a"
    if attr == "src":
        return tag == "img"
    if attr in {"alt", "width", "height"}:
        return tag == "img"
    if attr in {"colspan", "rowspan", "align"}:
        return tag in {"th", "td"}
    if attr == "start":
        return tag == "ol"
    if attr == "open":
        return tag == "details"
    return False


def sanitize_html_fragment(fragment: str) -> str:
    """净化一段 HTML 片段；保留 python-markdown 的排版结构和笔记 span。"""
    if not fragment:
        return fragment
    soup = BeautifulSoup(fragment, "html.parser")
    for string in list(soup.find_all(string=True)):
        if isinstance(string, (Comment, Doctype, ProcessingInstruction)):
            string.extract()
    for tag in list(soup.find_all(True)):
        if getattr(tag, "decomposed", False):
            continue
        name = (tag.name or "").lower()
        if name in _DROP_TAGS:
            tag.decompose()
            continue
        if name not in _ALLOWED_TAGS:
            tag.unwrap()
            continue
        cleaned: dict[str, str] = {}
        for attr, value in list(tag.attrs.items()):
            attr_name = str(attr).lower()
            if not _allowed_attr(name, attr_name):
                continue
            safe_value = _clean_attr(name, attr_name, value)
            if safe_value is not None:
                cleaned[attr_name] = safe_value
        tag.attrs = cleaned
    return str(soup)
