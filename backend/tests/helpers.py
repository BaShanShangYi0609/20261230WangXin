"""测试夹具生成：docx / pptx / 最小 PDF / png，全部运行时现造，不往仓库塞二进制。"""
from pathlib import Path


def make_docx(path: Path) -> Path:
    from docx import Document

    d = Document()
    d.add_heading("第1章 细胞的基本结构", level=1)
    d.add_heading("第1节 细胞膜", level=2)
    d.add_paragraph("细胞膜主要由磷脂和蛋白质组成。")
    d.add_heading("第2章 细胞的代谢", level=1)
    d.add_paragraph("细胞呼吸是分解有机物释放能量的过程。")
    d.save(str(path))
    return path


def make_docx_single_chapter(path: Path) -> Path:
    from docx import Document

    d = Document()
    d.add_paragraph("开头一段")
    d.add_heading("第一章 总论", level=1)
    d.add_paragraph("正文内容")
    d.save(str(path))
    return path


def make_pptx(path: Path) -> Path:
    from pptx import Presentation

    prs = Presentation()
    s1 = prs.slides.add_slide(prs.slide_layouts[1])  # 标题和内容：shape 0 标题，shape 1 正文
    s1.shapes.title.text = "光合作用"
    s1.placeholders[1].text = "光反应发生在类囊体薄膜\n暗反应发生在叶绿体基质"
    s2 = prs.slides.add_slide(prs.slide_layouts[5])  # 仅标题
    s2.shapes.title.text = "细胞呼吸"
    prs.save(str(path))
    return path


def make_pdf(path: Path, pages) -> Path:
    """pages: [[(x, y_from_top, font_size, text), ...], ...]，只用内置 Helvetica（仅英文/数字）。"""
    n = len(pages)
    page_nums = [4 + 2 * i for i in range(n)]
    content_nums = [5 + 2 * i for i in range(n)]
    objects: dict[int, bytes] = {}

    objects[1] = b"<< /Type /Catalog /Pages 2 0 R >>"
    kids = " ".join(f"{num} 0 R" for num in page_nums)
    objects[2] = f"<< /Type /Pages /Kids [{kids}] /Count {n} >>".encode("ascii")
    objects[3] = b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>"

    for i, lines in enumerate(pages):
        pnum, cnum = page_nums[i], content_nums[i]
        objects[pnum] = (
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] "
            f"/Resources << /Font << /F1 3 0 R >> >> /Contents {cnum} 0 R >>"
        ).encode("ascii")
        parts = [b"BT"]
        for (x, y_top, size, text) in lines:
            y = 842 - y_top
            esc = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
            parts.append(f"/F1 {size} Tf 1 0 0 1 {x} {y} Tm ({esc}) Tj".encode("latin-1"))
        parts.append(b"ET")
        stream = b"\n".join(parts)
        objects[cnum] = b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream"

    out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets: dict[int, int] = {}
    for num in sorted(objects):
        offsets[num] = len(out)
        out += f"{num} 0 obj\n".encode("ascii") + objects[num] + b"\nendobj\n"

    xref_pos = len(out)
    max_num = max(objects) + 1
    out += f"xref\n0 {max_num}\n".encode("ascii")
    out += b"0000000000 65535 f \n"
    for num in range(1, max_num):
        out += f"{offsets[num]:010d} 00000 n \n".encode("ascii")
    out += f"trailer\n<< /Size {max_num} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode("ascii")
    path.write_bytes(bytes(out))
    return path


def make_png(path: Path, width: int = 320, height: int = 200) -> Path:
    from PIL import Image

    Image.new("RGB", (width, height), (245, 240, 225)).save(str(path))
    return path


def upload(client, path: Path, name: str | None = None):
    with open(path, "rb") as fh:
        return client.post(
            "/api/documents/upload",
            files={"file": (name or Path(path).name, fh, "application/octet-stream")},
        )
