"""预览 HTML 组装：把解析器产出的正文片段包成完整页面（内联 CSS，不引外部资源）。

高亮相关的 class 都在这里定义，前端只需往元素上加 .wl-highlight / .wl-faded，
或者往页面里插一个 .bbox-hl 的定位框，不用再注入 <style>。
"""
from html import escape

from .storage import absolute_path

# 附录占位注释：/api/images/upload 往已有文档追加图片时插在它前面
APPENDIX_MARK = "<!--APPENDIX-->"

PREVIEW_CSS = """
*{box-sizing:border-box}
html,body{margin:0;padding:0}
body{background:#f2f2ef;color:#1f2328;font-family:-apple-system,BlinkMacSystemFont,"Segoe UI","Microsoft YaHei","PingFang SC",sans-serif;-webkit-text-size-adjust:100%}
.preview-body{max-width:880px;margin:0 auto;background:#fff;padding:28px 32px 72px;min-height:100vh;font-size:16px;line-height:1.8}
.preview-body.doc-pdf{overflow-x:auto}
.preview-body img{max-width:100%;height:auto}
.preview-body p{margin:0 0 12px}
.preview-body h1{font-size:26px;line-height:1.35;margin:26px 0 14px;padding-bottom:6px;border-bottom:2px solid #e3e3df}
.preview-body h2{font-size:21px;line-height:1.4;margin:22px 0 10px;padding-left:10px;border-left:4px solid #2f7a5a}
.preview-body h3{font-size:18px;line-height:1.4;margin:18px 0 8px;color:#14532d}
.preview-body h4,.preview-body h5,.preview-body h6{font-size:16px;margin:14px 0 6px}
.preview-body ul,.preview-body ol{padding-left:24px;margin:0 0 12px}
.preview-body table{border-collapse:collapse;width:100%;margin:10px 0 16px;font-size:14px}
.preview-body th,.preview-body td{border:1px solid #cfcfc9;padding:6px 8px;text-align:left;vertical-align:top}
.preview-body blockquote{margin:10px 0;padding:6px 12px;border-left:3px solid #b9b9b2;color:#555;background:#fafaf7}
/* 高亮：正文块 */
.wl-highlight{background:rgba(255,196,0,.38)!important;outline:2px solid #e8a33d;outline-offset:2px;border-radius:2px;box-shadow:0 0 0 6px rgba(255,196,0,.14)}
.wl-highlight.wl-faded{background:rgba(255,196,0,.12)!important;outline-color:rgba(232,163,61,.6);box-shadow:none}
/* 高亮：bbox 框（pdf / 图片） */
.bbox-hl{position:absolute;border:2px solid #e8a33d;background:rgba(255,196,0,.24);border-radius:3px;pointer-events:none;z-index:30;transition:opacity .4s ease}
.bbox-hl.wl-faded{opacity:.45}
/* 图片 */
.img-wrap{position:relative;display:inline-block;max-width:100%;vertical-align:top;line-height:0}
.img-wrap img{display:block;max-width:100%;height:auto}
/* 原文笔记：浅红色、小字号、楷体（与正文不同字体） */
.wl-note{color:#c95555;background:#fff3f3;font-family:"KaiTi","STKaiti","Kaiti SC","FangSong","Songti SC",serif;font-size:.84em;font-weight:400;line-height:1.65;padding:1px 6px;border-radius:3px;border-bottom:1px dashed #efb1b1;vertical-align:baseline;white-space:normal}
.wl-note-block{margin:6px 0 12px}
details.wl-note{display:block;margin:10px 0 14px;padding:7px 11px;border:1px solid #f3c8c8;border-left:3px solid #d67b7b;border-radius:7px;font-size:14px;line-height:1.75;font-family:"KaiTi","STKaiti","Kaiti SC","FangSong","Songti SC",serif;white-space:normal;-webkit-print-color-adjust:exact;print-color-adjust:exact}
details.wl-note>summary{cursor:pointer;list-style:none;font-weight:600;color:#a84141;user-select:none}
details.wl-note>summary::-webkit-details-marker{display:none}
details.wl-note>summary::before{content:"▸";display:inline-block;margin-right:5px;transition:transform .15s}
details.wl-note[open]>summary::before{transform:rotate(90deg)}
.wl-note-body{display:block;white-space:pre-wrap;word-break:break-word;margin-top:6px;padding-top:6px;border-top:1px dashed #efb1b1;color:#a84141}
/* pptx：每页是一张完整的 16:9 幻灯片，文字 / 图片 / 色块按原始坐标叠放，随宽度等比缩放 */
.preview-body.doc-pptx{max-width:1180px;padding:24px 26px 64px;background:#f2f2ef}
.slide{background:#fff;border:1px solid #d5d5cf;border-radius:12px;padding:0;margin:0 auto 26px;overflow:hidden;box-shadow:0 2px 10px rgba(0,0,0,.07)}
.slide-label{display:flex;justify-content:space-between;align-items:center;font-size:12px;color:#77817b;padding:8px 14px;background:#fafaf8;border-bottom:1px solid #ecece7}
.slide-canvas{position:relative;width:100%;overflow:hidden;line-height:1.25;color:#1f2328;container-type:inline-size;isolation:isolate}
.slide-canvas .shape{position:absolute;margin:0;padding:0;overflow:hidden;display:flex;flex-direction:column;box-sizing:border-box}
.slide-canvas .shape p{margin:0;white-space:pre-wrap;overflow-wrap:break-word;width:100%}
.slide-canvas .shape-picture{padding:0;border:0}
.slide-canvas .slide-img{display:block;width:100%;height:100%;max-width:none;object-fit:fill;border:0}
.slide-canvas .shape-bg{position:absolute;pointer-events:none;box-sizing:border-box}
.slide-canvas .shape-table{padding:0;background:rgba(255,255,255,.94)}
.slide-table{border-collapse:collapse;width:100%;height:100%;table-layout:fixed;font-size:1.55cqw;line-height:1.35}
.slide-table td{border:1px solid #b9c0bb;padding:.45cqw .65cqw;vertical-align:middle;overflow-wrap:anywhere}
.slide-canvas .shape-flow{position:relative!important;left:auto!important;top:auto!important;width:auto!important;height:auto!important;margin:10px!important}
.slide-empty{position:absolute;inset:0;display:flex;align-items:center;justify-content:center;color:#8a8a84;font-size:15px}
/* pdf：按原始 pt 坐标绝对定位，bbox 高亮与文字严格对齐 */
.pdf-page{position:relative;margin:0 auto 18px;background:#fff;border:1px solid #d5d5cf;box-shadow:0 1px 3px rgba(0,0,0,.06);overflow:hidden}
.pdf-line{position:absolute;white-space:pre;color:#111}
.pdf-line.wl-highlight{background:rgba(255,196,0,.45)!important;outline:none;box-shadow:none}
/* 追加图片的附录区 */
.appendix{max-width:880px;margin:0 auto;padding:0 32px 48px;background:#fff}
.appendix-label{font-size:12px;color:#8a8a84;margin:12px 0 8px}
/* 代码项目：文件目录 + 带行号的代码 */
.preview-body.doc-code{max-width:1180px;padding:22px 26px 72px;background:#fcfcfb}
.code-toc{margin:0 0 18px;padding:10px 14px;border:1px solid #deded8;border-radius:8px;background:#f7f7f4;font-size:13px;line-height:1.7}
.code-toc summary{cursor:pointer;font-weight:600;color:#1f2937}
.code-toc ul{margin:8px 0 0;padding-left:18px}
.code-toc li{margin:2px 0}
.code-toc a{color:#0f766e;text-decoration:none}
.code-toc a:hover{text-decoration:underline}
.code-toc-meta{margin-left:8px;color:#8a8a84;font-size:11.5px}
.code-file{margin:0 0 22px;border:1px solid #d9d9d3;border-radius:8px;overflow:hidden;background:#fff}
.code-file-head{display:flex;align-items:center;justify-content:space-between;gap:10px;padding:8px 12px;background:#eef4f1;border-bottom:1px solid #d9e2dd}
.code-file-path{font-family:Consolas,"Courier New",monospace;font-size:13px;font-weight:700;color:#0b3d2e;word-break:break-all}
.code-file-meta{font-size:11.5px;color:#5b6878;flex-shrink:0}
.code-chunk{border-top:1px solid #e7e7e1}
.code-chunk:first-of-type{border-top:0}
.code-chunk-head{display:flex;align-items:center;justify-content:space-between;gap:8px;padding:4px 12px;background:#f7f8f7;border-bottom:1px solid #ededE8;font-size:12px;color:#374151}
.code-chunk-name{font-family:Consolas,"Courier New",monospace;font-weight:600}
.code-chunk-range{color:#94a3b8;font-size:11px;flex-shrink:0}
.code-lines{overflow-x:auto;padding:6px 0;background:#fff;font-family:Consolas,"Courier New","Cascadia Mono",monospace;font-size:13px;line-height:1.55;color:#1f2937;tab-size:4}
.cl{display:flex;min-height:20px}
.cl-no{width:52px;flex-shrink:0;padding-right:12px;text-align:right;color:#a0aec0;user-select:none;border-right:1px solid #f0f0ec}
.cl-tx{flex:1;padding:0 12px;white-space:pre}
.tok-kw{color:#7c3aed;font-weight:600}
.tok-str{color:#047857}
.tok-com{color:#94a3b8;font-style:italic}
.tok-num{color:#b45309}
.code-chunk.wl-highlight{background:rgba(255,196,0,.16)!important;outline:2px solid #e8a33d;outline-offset:-2px}
@media (max-width:640px){
  .preview-body{padding:18px 16px 56px}
  .appendix{padding:0 16px 40px}
  .preview-body.doc-pptx{padding:12px 10px 48px}
  .slide{border-radius:8px;margin-bottom:14px}
  .slide-label{padding:6px 10px;font-size:11px}
}
"""


def render_preview(doc_type: str, body_html: str) -> str:
    cls = {"docx": "doc-docx", "pptx": "doc-pptx", "pdf": "doc-pdf", "image": "doc-image", "code": "doc-code"}.get(doc_type, "doc-docx")
    return (
        '<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        f"<title>预览</title><style>{PREVIEW_CSS}</style></head>"
        f'<body><div class="preview-body {cls}">{body_html}{APPENDIX_MARK}</div></body></html>'
    )


def build_image_section(asset_id: int, alt: str = "") -> str:
    """图片锚点 block：.img-wrap 是 bbox 高亮的定位父元素。"""
    return (
        '<div class="img-wrap" data-asset-id="{aid}">'
        '<img src="/api/assets/{aid}" data-asset-id="{aid}" alt="{alt}"></div>'
    ).format(aid=asset_id, alt=escape(alt or ""))


def append_image_to_preview(doc, asset_id: int, alt: str = "") -> None:
    """把一张追加图片插到已有预览的附录区（文件不存在就跳过，不算错误）。"""
    if not doc.preview_path:
        return
    p = absolute_path(doc.preview_path)
    if not p.exists():
        return
    html = p.read_text(encoding="utf-8")
    section = f'<section class="appendix"><div class="appendix-label">附图</div>{build_image_section(asset_id, alt)}</section>'
    if APPENDIX_MARK in html:
        html = html.replace(APPENDIX_MARK, section + APPENDIX_MARK, 1)
    else:
        html = html.replace("</body>", section + "</body>", 1)
    p.write_text(html, encoding="utf-8")
