"""Markdown → 教材 HTML / 打印视图 渲染。

前端预览（/api/render/markdown）、导出 HTML（/api/export）、浏览器打印（/api/textbooks/{id}/print）
三处共用这一套，保证屏幕预览、导出文件、打印 PDF 看到的是同一个排版。

排版思路：「高中生物书」—— 白纸 + 宋体正文、首行缩进两字；章标题居中带双线，节标题带绿色竖条，
知识点是小绿底标题条，图注居中灰色小字，小结是普通列表。
"""
import html
import re
from pathlib import Path

import markdown

from .html_sanitizer import sanitize_html_fragment

# 模型偶尔把整篇内容包在 ```markdown 围栏里，这里剥掉最外层围栏
_WHOLE_FENCE_RE = re.compile(r"^\s*```[a-zA-Z0-9_-]*[ \t]*\n(.*)\n```\s*$", re.S)

TEMPLATES = ("biology", "plain", "tree")

_COMMON_CSS = """
*{box-sizing:border-box}
html,body{margin:0;padding:0}
body{background:#f1efe9;color:#1f2937;-webkit-text-size-adjust:100%}
/* 笔记：浅红色、小字号、楷体（与正文不同字体），教材内联 <span class="wl-note"> 与原文注入的笔记共用 */
.wl-note{color:#c95555;background:#fff3f3;font-family:"KaiTi","STKaiti","Kaiti SC","FangSong","Songti SC",serif;font-size:.84em;font-weight:400;line-height:1.65;padding:1px 6px;border-radius:3px;border-bottom:1px dashed #efb1b1;-webkit-print-color-adjust:exact;print-color-adjust:exact}
.wl-note-block{margin:6px 0 12px}
details.wl-note{display:block;margin:12px 0 16px;padding:7px 11px;border:1px solid #f3c8c8;border-left:3px solid #d67b7b;border-radius:7px;font-size:13px;line-height:1.7;font-family:"KaiTi","STKaiti","Kaiti SC","FangSong","Songti SC",serif;-webkit-print-color-adjust:exact;print-color-adjust:exact}
details.wl-note>summary{cursor:pointer;list-style:none;font-weight:600;color:#a84141;user-select:none}
details.wl-note>summary::-webkit-details-marker{display:none}
details.wl-note>summary::before{content:"▸";display:inline-block;margin-right:5px;transition:transform .15s}
details.wl-note[open]>summary::before{transform:rotate(90deg)}
.wl-note-body{display:block;white-space:pre-wrap;word-break:break-word;margin-top:6px;padding-top:6px;border-top:1px dashed #efb1b1;color:#a84141}
"""

_BIOLOGY_CSS = """
.paper{max-width:820px;margin:24px auto;background:#fff;padding:44px 56px 64px;box-shadow:0 2px 14px rgba(0,0,0,.08);border-radius:4px}
.tb{font-family:"Songti SC","SimSun","Noto Serif SC",Georgia,serif;font-size:16.5px;line-height:1.95;color:#1c2430;word-wrap:break-word}
.tb h1{font-family:"Microsoft YaHei","PingFang SC","Noto Sans SC",sans-serif;font-size:27px;line-height:1.4;color:#0f5132;text-align:center;letter-spacing:.06em;margin:0 0 26px;padding-bottom:14px;border-bottom:3px solid #0f5132;position:relative}
.tb h1::after{content:"";display:block;position:absolute;left:50%;bottom:-3px;width:96px;height:3px;background:#d9a441;transform:translateX(-50%)}
.tb h2{font-family:"Microsoft YaHei","PingFang SC","Noto Sans SC",sans-serif;font-size:21px;line-height:1.5;color:#14532d;margin:34px 0 14px;padding:2px 0 6px 12px;border-left:6px solid #16a34a;border-bottom:1px dashed #b7d7c2}
.tb h3{font-family:"Microsoft YaHei","PingFang SC","Noto Sans SC",sans-serif;font-size:17.5px;line-height:1.6;color:#0b3d2e;margin:24px 0 10px;padding:3px 12px;background:#ecfdf3;border:1px solid #b8e6c9;border-radius:6px;display:table}
.tb h4{font-family:"Microsoft YaHei",sans-serif;font-size:16px;color:#0b3d2e;margin:18px 0 8px}
.tb p{margin:0 0 12px;text-indent:2em;text-align:justify}
.tb blockquote{margin:6px 0 16px;padding:0;border:0;text-align:center;text-indent:0;font-family:"Microsoft YaHei","PingFang SC",sans-serif;font-size:13.5px;line-height:1.7;color:#5b6878}
.tb blockquote p{text-indent:0;margin:0}
.tb blockquote blockquote{margin:4px 0}
.tb ul,.tb ol{margin:0 0 14px;padding-left:1.7em}
.tb li{margin:3px 0;text-align:justify}
.tb li p{text-indent:0;margin:0}
.tb table{border-collapse:collapse;width:100%;margin:10px 0 18px;font-size:14.5px;font-family:"Microsoft YaHei",sans-serif}
.tb th,.tb td{border:1px solid #9fb8aa;padding:6px 10px;text-align:left;vertical-align:top}
.tb th{background:#e9f6ee;color:#14532d}
.tb code{font-family:Consolas,"Courier New",monospace;background:#f3f4f6;padding:1px 5px;border-radius:4px;font-size:.9em}
.tb pre{background:#0f172a;color:#e2e8f0;padding:12px 14px;border-radius:8px;overflow-x:auto;font-size:13px;line-height:1.6;text-indent:0}
.tb pre code{background:transparent;padding:0;color:inherit}
.tb hr{border:0;border-top:1px solid #d6ded9;margin:26px 0}
.tb img{max-width:100%;height:auto}
.tb strong{color:#0b3d2e}
.tb details.wl-note{margin:10px 0 14px}
.tb .mermaid{margin:16px 0 18px;padding:10px 6px;text-align:center;overflow-x:auto;background:#fbfdfb;border:1px solid #d9e8dd;border-radius:8px}
.tb .mermaid svg{max-width:100%;height:auto}
.tb .mermaid:not([data-processed]){white-space:pre;text-align:left;font-family:Consolas,monospace;font-size:12.5px;color:#475569}
@media (max-width:640px){
  .paper{margin:0;padding:22px 18px 40px;border-radius:0;box-shadow:none}
  .tb{font-size:16px}
  .tb h1{font-size:23px}
  .tb h2{font-size:19px}
  .tb h3{font-size:16.5px}
}
"""

_PLAIN_CSS = """
.paper{max-width:820px;margin:24px auto;background:#fff;padding:40px 52px 56px}
.tb{font-family:-apple-system,BlinkMacSystemFont,"Segoe UI","Microsoft YaHei",sans-serif;font-size:15.5px;line-height:1.85;color:#1f2937;word-wrap:break-word}
.tb h1{font-size:25px;margin:0 0 18px;padding-bottom:8px;border-bottom:1px solid #d1d5db}
.tb h2{font-size:20px;margin:26px 0 10px}
.tb h3{font-size:17px;margin:20px 0 8px}
.tb p{margin:0 0 12px}
.tb blockquote{margin:8px 0 14px;padding:4px 12px;border-left:3px solid #cbd5e1;color:#6b7280}
.tb ul,.tb ol{padding-left:1.6em;margin:0 0 12px}
.tb code{font-family:Consolas,monospace;background:#f3f4f6;padding:1px 5px;border-radius:4px}
.tb pre{background:#0f172a;color:#e2e8f0;padding:12px 14px;border-radius:8px;overflow-x:auto;font-size:13px}
.tb pre code{background:transparent;padding:0}
.tb table{border-collapse:collapse;width:100%;margin:10px 0 16px;font-size:14px}
.tb th,.tb td{border:1px solid #cbd5e1;padding:6px 10px;text-align:left}
.tb img{max-width:100%}
@media (max-width:640px){.paper{margin:0;padding:20px 16px 36px}}
"""

# 「知识树」模板：Markdown 嵌套无序列表 → 左根右枝的层级树（缩进 + 竖向引导线 + 多维标签）
_TREE_CSS = """
.paper{max-width:880px;margin:24px auto;background:#fff;padding:40px 52px 64px;box-shadow:0 2px 14px rgba(0,0,0,.08);border-radius:6px}
.tb{font-family:"Microsoft YaHei","PingFang SC","Noto Sans SC",-apple-system,sans-serif;font-size:15.5px;line-height:1.75;color:#1f2937;word-wrap:break-word}
.tb h1{font-size:26px;line-height:1.4;color:#0f5132;text-align:center;letter-spacing:.04em;margin:0 0 22px;padding-bottom:14px;border-bottom:2px solid #0f5132}
.tb h2{font-size:19px;color:#14532d;margin:22px 0 10px;padding-left:10px;border-left:4px solid #16a34a}
.tb h3{font-size:16.5px;color:#14532d;margin:16px 0 8px}
.tb p{margin:0 0 10px}
.tb blockquote{margin:8px 0 14px;padding:4px 12px;border-left:3px solid #b7d7c2;color:#5b6878;font-size:13.5px}
.tb ul{list-style:none;margin:0;padding-left:0}
.tb ol{margin:0 0 10px;padding-left:1.6em}
.tb ul ul{margin-left:6px;padding-left:24px;border-left:2px solid #d5e9dc}
.tb ul ul ul{border-left-color:#e3eef0}
.tb li{position:relative;margin:3px 0;padding-left:0}
.tb ul ul > li::before{content:"";position:absolute;left:-18px;top:.72em;width:7px;height:7px;border-radius:50%;background:#22a05a}
.tb ul ul ul > li::before{width:5px;height:5px;background:#7fb3a0;left:-17px}
.tb ul ul ul ul > li::before{background:#c2a15a;border-radius:0;transform:rotate(45deg)}
.tb > ul > li{font-size:16.5px;font-weight:700;color:#0f5132;margin-top:16px}
.tb > ul > li > ul{margin-top:6px}
.tb > ul > li > ul > li{font-size:15px;font-weight:600;color:#14532d}
.tb > ul > li > ul > li > ul > li{font-size:14.6px;font-weight:400;color:#1f2937}
.tb strong{color:#b45309;font-weight:700}
.tb code{font-family:Consolas,"Courier New",monospace;background:#f3f4f6;padding:1px 5px;border-radius:4px;font-size:.9em}
.tb hr{border:0;border-top:1px solid #d6ded9;margin:20px 0}
.tb table{border-collapse:collapse;width:100%;margin:10px 0 16px;font-size:14px}
.tb th,.tb td{border:1px solid #c9dccf;padding:6px 10px;text-align:left;vertical-align:top}
.tb th{background:#e9f6ee;color:#14532d}
.tb img{max-width:100%}
@media (max-width:640px){
  .paper{margin:0;padding:20px 16px 40px;border-radius:0;box-shadow:none}
  .tb{font-size:15px}
  .tb h1{font-size:22px}
  .tb > ul > li{font-size:15.5px}
  .tb ul ul{padding-left:18px}
  .tb ul ul > li::before{left:-14px}
  .tb ul ul ul > li::before{left:-13px}
}
"""

# 打印：A4、去掉纸张阴影、章节另起一页、标题不落在页尾
_PRINT_CSS = """
@page{size:A4;margin:18mm 16mm}
@media print{
  body{background:#fff}
  .paper{box-shadow:none;margin:0;max-width:none;padding:0;border-radius:0}
  .no-print{display:none!important}
  .tb{font-size:12pt;line-height:1.85}
  .tb h1{font-size:20pt;margin-top:0}
  .tb h1 ~ h1{break-before:page;page-break-before:always}
  .tb h2{font-size:15pt;break-after:avoid;page-break-after:avoid}
  .tb h3{font-size:12.5pt;display:block;break-after:avoid;page-break-after:avoid}
  .tb blockquote,.tb table,.tb pre,.tb .mermaid{break-inside:avoid;page-break-inside:avoid}
  .tb .mermaid{border:0;padding:0;overflow:visible}
  .tb pre{white-space:pre-wrap;word-break:break-word}
  .tb p{orphans:3;widows:3}
}
"""


def clean_markdown(text: str) -> str:
    """去掉整篇包在 ``` 围栏里的情况；其余内容原样返回。"""
    t = (text or "").strip()
    m = _WHOLE_FENCE_RE.match(t)
    if m and "```" not in m.group(1):
        return m.group(1).strip()
    return t


def md_to_fragment(md_text: str) -> str:
    """Markdown 正文 → 净化后的 HTML 片段（不包 <html>）。"""
    return sanitize_html_fragment(
        markdown.markdown(
            clean_markdown(md_text),
            extensions=["extra", "sane_lists", "nl2br"],
            output_format="html",
        )
    )


def render_paper(markdown_text: str, title: str = "教材", template: str = "biology", inline_mermaid: bool = False) -> str:
    """完整 HTML 页面（内联 CSS），给 iframe 预览和导出 HTML 用。

    正文里有 ```mermaid 代码块时：把 mermaid.min.js 的脚本挂上，页面加载后把代码块渲染成 SVG。
    - 预览 / 打印视图：引用 /static/mermaid.min.js（后端静态目录）
    - 导出文件（inline_mermaid=True）：把整个 mermaid.min.js 内联进 HTML，离线双击也能画出来
    """
    tpl = template if template in TEMPLATES else "biology"
    if tpl == "biology":
        body_css = _BIOLOGY_CSS
    elif tpl == "tree":
        body_css = _TREE_CSS
    else:
        body_css = _PLAIN_CSS
    css = _COMMON_CSS + body_css + _PRINT_CSS
    frag = md_to_fragment(markdown_text)
    safe_title = html.escape(title or "教材")
    scripts = _mermaid_scripts(inline_mermaid) if "language-mermaid" in frag else ""
    return (
        '<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        f"<title>{safe_title}</title><style>{css}</style></head>"
        f'<body><div class="paper"><article class="tb tb-{tpl}">{frag}</article></div>{scripts}</body></html>'
    )


# 把 <pre><code class="language-mermaid"> 换成 <div class="mermaid"> 后交给 mermaid.js 渲染
_MERMAID_INIT_JS = """
(function(){
  if(!window.mermaid) return;
  var codes = document.querySelectorAll('pre > code.language-mermaid');
  for (var i = 0; i < codes.length; i++) {
    var pre = codes[i].parentElement;
    var div = document.createElement('div');
    div.className = 'mermaid';
    div.textContent = codes[i].textContent;
    pre.replaceWith(div);
  }
  try {
    window.mermaid.initialize({ startOnLoad: false, securityLevel: 'strict', theme: 'neutral' });
    window.mermaid.run({ querySelector: '.mermaid' });
  } catch (e) {}
})();
"""

_mermaid_js_cache: str | None = None


def _mermaid_js_source() -> str:
    """读取 backend/app/static/mermaid.min.js 的内容（只读一次，缓存起来）。"""
    global _mermaid_js_cache
    if _mermaid_js_cache is None:
        path = Path(__file__).resolve().parent.parent / "static" / "mermaid.min.js"
        _mermaid_js_cache = path.read_text(encoding="utf-8") if path.exists() else ""
    return _mermaid_js_cache


def _mermaid_scripts(inline: bool) -> str:
    if inline:
        src = _mermaid_js_source()
        if src:
            # 防止 JS 里出现 </script 提前截断标签
            safe = src.replace("</script", "<\\/script")
            return f"<script>{safe}</script><script>{_MERMAID_INIT_JS}</script>"
        # 本地没放 mermaid.min.js 就退回 CDN（需要联网）
        return (
            '<script src="https://cdn.jsdelivr.net/npm/mermaid@11/dist/mermaid.min.js"></script>'
            f"<script>{_MERMAID_INIT_JS}</script>"
        )
    return f'<script src="/static/mermaid.min.js"></script><script>{_MERMAID_INIT_JS}</script>'


_PRINT_BAR = (
    '<div class="no-print" style="position:fixed;top:14px;right:16px;z-index:9;display:flex;gap:8px">'
    '<button onclick="window.print()" style="cursor:pointer;border:0;border-radius:8px;padding:8px 14px;'
    'font-size:14px;background:#14532d;color:#fff">打印 / 另存为 PDF</button></div>'
)

_AUTOPRINT_SCRIPT = (
    "<script>"
    "(function(){if(new URLSearchParams(location.search).get('autoprint')==='1'){"
    "window.addEventListener('load',function(){setTimeout(function(){window.print()},500)})}"
    "})();"
    "</script>"
)


def render_print_view(markdown_text: str, title: str = "教材", template: str = "biology") -> str:
    """打印视图：论文样式 + 右上角打印按钮 + autoprint=1 时自动弹打印对话框。"""
    page = render_paper(markdown_text, title, template)
    return page.replace("<body>", "<body>" + _PRINT_BAR, 1).replace("</body>", _AUTOPRINT_SCRIPT + "</body>", 1)
