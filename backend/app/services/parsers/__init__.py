"""解析器注册表：doc_type → 解析函数。"""
from .code_parser import parse_code
from .docx_parser import parse_docx
from .image_parser import parse_image
from .pdf_parser import parse_pdf
from .pptx_parser import parse_pptx

PARSERS = {
    "docx": parse_docx,
    "pptx": parse_pptx,
    "pdf": parse_pdf,
    "image": parse_image,
    "code": parse_code,
}
