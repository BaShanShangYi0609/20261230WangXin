"""把「原文笔记」注入到预览 HTML 里（服务端渲染时动态插入，原预览文件保持不动）。

笔记定位规则：
1. 在正文文本节点里精确找到 quote → 拆开文本节点，把 <span class="wl-note"> 紧跟在选中文字后面；
2. 找不到精确文本但能按去空白匹配（例如换行/空白不同）→ 追加到该文本所在块元素末尾；
3. 还找不到（quote 为空或跨元素）→ 用去空白后的前 16 个字兜底找块；
4. 实在找不到 → 附在正文末尾的独立段落。
"""
import re

from bs4 import BeautifulSoup, NavigableString

_SPACE_RE = re.compile(r"\s+")
_SKIP_PARENTS = {"script", "style", "noscript"}


def _norm(s: str) -> str:
    return _SPACE_RE.sub("", s or "")


def _is_note_string(node) -> bool:
    parent = getattr(node, "parent", None)
    if parent is None:
        return False
    classes = parent.get("class") if hasattr(parent, "get") else None
    return bool(classes and "wl-note" in classes)


def _text_nodes(body):
    for node in body.find_all(string=True):
        parent = getattr(node, "parent", None)
        if parent is None or parent.name in _SKIP_PARENTS:
            continue
        if _is_note_string(node) or node.find_parent(class_="wl-note") is not None:
            continue
        yield node


def _make_note_span(soup, note):
    box = soup.new_tag("details")
    box["class"] = "wl-note"
    box["data-note-id"] = str(note.id)
    summary = soup.new_tag("summary")
    section = (getattr(note, "section_title", "") or "").strip()
    summary.string = f"✎ 笔记 · {section[:32]}" if section else "✎ 笔记"
    box.append(summary)
    body = soup.new_tag("span")
    body["class"] = "wl-note-body"
    # 用 ✎ 前缀区分 AI / 手动笔记的视觉提示
    body.string = f"✎ {(note.content or '').strip()}"
    box.append(body)
    return box


def _block_parent(node):
    """往上找最近的块级元素（找不到就返回父节点）。"""
    block_names = {"p", "li", "td", "th", "h1", "h2", "h3", "h4", "h5", "h6", "blockquote", "div", "section"}
    cur = getattr(node, "parent", None)
    while cur is not None and cur.name not in ("body", "html", "[document]"):
        if cur.name in block_names:
            return cur
        cur = getattr(cur, "parent", None)
    return getattr(node, "parent", None)


def _insert_after_quote(soup, node, idx: int, length: int, span) -> bool:
    raw = str(node)
    end = idx + length
    before = raw[:end]
    after = raw[end:]
    if before and not before.endswith((" ", "\n", "\t")):
        before += " "
    new_node = NavigableString(before)
    node.replace_with(new_node)
    new_node.insert_after(span)
    if after:
        span.insert_after(NavigableString(after))
    return True


def _append_to_block(node, span) -> bool:
    block = _block_parent(node)
    if block is None or block.name in ("body", "html"):
        return False
    block.insert_after(span)
    return True


def inject_notes_into_html(html_text: str, notes: list) -> str:
    """返回注入笔记后的 HTML；没有笔记返回原文。notes 需要有 id / quote / content 属性。"""
    notes = [n for n in (notes or []) if (getattr(n, "content", "") or "").strip()]
    if not notes or not html_text:
        return html_text
    soup = BeautifulSoup(html_text, "html.parser")
    body = soup.body or soup
    for note in notes:
        span = _make_note_span(soup, note)
        q = (note.quote or "").strip()
        placed = False
        if q:
            # 1) 精确子串：拆文本节点，紧跟选中文字
            for node in _text_nodes(body):
                raw = str(node)
                idx = raw.find(q)
                if idx >= 0:
                    # 笔记是独立的折叠块，插在命中段落之后，避免把 <details> 塞进 <p> 破坏正文。
                    block = _block_parent(node)
                    if block is not None and block.name not in ("body", "html"):
                        block.insert_after(span)
                        placed = True
                    break
            # 2) 去空白后整体命中：追加到该块末尾
            if not placed:
                nq = _norm(q)
                if len(nq) >= 2:
                    for node in _text_nodes(body):
                        if nq in _norm(str(node)):
                            placed = _append_to_block(node, span)
                            break
            # 3) 跨元素（如 PDF 逐行 span、代码逐行）：用前 16 字兜底
            if not placed:
                needle = _norm(q)[:16]
                if len(needle) >= 2:
                    for node in _text_nodes(body):
                        if needle in _norm(str(node)):
                            placed = _append_to_block(node, span)
                            break
        if not placed:
            p = soup.new_tag("p")
            p["class"] = "wl-note-block"
            p.append(span)
            body.append(p)
    return str(soup)
