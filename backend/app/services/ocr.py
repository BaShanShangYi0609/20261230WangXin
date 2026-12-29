"""OCR 适配层：paddle → rapidocr → tesseract → stub 逐级回退。

- paddle：官方 PaddleOCR（装了才走这条；3.x / 2.x 两套接口都做了兼容）
- rapidocr：RapidOCR，本质是 PaddleOCR 的 PP-OCR 模型跑在 onnxruntime 上，pip 装完即用（当前机器走这条）
- tesseract：pytesseract + 系统 Tesseract 程序
- stub：不做识别，返回空

settings.ocr_engine：auto（按上面顺序自动挑第一个可用的）| paddle | rapidocr | tesseract | stub
recognize() 永远不抛异常，最差返回空结果 + 警告文字。
"""
from dataclasses import dataclass, field

from ..config import settings
from ..services.anchors import normalize_bbox


@dataclass
class OcrLine:
    text: str
    bbox: list[float]  # 归一化到 0~1 的 [x0, y0, x1, y1]，原点左上
    score: float = 0.0


@dataclass
class OcrResult:
    text: str = ""
    engine: str = "stub"
    lines: list[OcrLine] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def recognize(path) -> OcrResult:
    engine = (settings.ocr_engine or "auto").strip().lower()
    if engine == "stub":
        return OcrResult(engine="stub")

    order = ["paddle", "rapidocr", "tesseract"] if engine == "auto" else [engine]
    warnings: list[str] = []
    for name in order:
        try:
            if name in ("paddle", "paddleocr"):
                return _recognize_paddle(path, warnings)
            if name in ("rapidocr", "rapid", "rapidocr_onnxruntime"):
                return _recognize_rapid(path, warnings)
            if name in ("tesseract", "pytesseract"):
                return _recognize_tesseract(path, warnings)
            warnings.append(f"未知的 OCR 引擎：{engine}")
            break
        except Exception as exc:  # 没装 / 版本不对 / 识别异常都往下回退
            warnings.append(f"{name} 不可用（{exc}），尝试下一个")

    warnings.append("没有可用的 OCR 引擎，已回退 stub（未识别文字）")
    return OcrResult(engine="stub", warnings=warnings)


# ---------------- 内部实现 ----------------


def _img_wh(path) -> tuple[int, int]:
    from PIL import Image

    with Image.open(str(path)) as im:
        return im.size


def _lines_from_rapid_like(result, w: int, h: int) -> list[OcrLine]:
    """RapidOCR / PaddleOCR 的结果结构：[ [4点多边形, 文本, 置信度], ... ]"""
    lines: list[OcrLine] = []
    for item in result or []:
        try:
            box, txt, score = item[0], str(item[1]).strip(), float(item[2])
        except Exception:
            continue
        if not txt:
            continue
        xs = [float(p[0]) for p in box]
        ys = [float(p[1]) for p in box]
        bbox = normalize_bbox(min(xs), min(ys), max(xs), max(ys), w, h)
        if bbox is None:
            continue
        lines.append(OcrLine(text=txt, bbox=bbox, score=round(score, 3)))
    # 按从上到下、从左到右排一下，和阅读顺序一致
    lines.sort(key=lambda l: (round(l.bbox[1], 2), l.bbox[0]))
    return lines


_rapid_engine = None


def _recognize_rapid(path, warnings: list[str]) -> OcrResult:
    global _rapid_engine
    if _rapid_engine is None:
        from rapidocr_onnxruntime import RapidOCR

        _rapid_engine = RapidOCR()
    w, h = _img_wh(path)
    result, _elapse = _rapid_engine(str(path))
    lines = _lines_from_rapid_like(result, w, h)
    text = "\n".join(l.text for l in lines)
    return OcrResult(text=text, engine="rapidocr", lines=lines, warnings=warnings)


_paddle_engine = None


def _recognize_paddle(path, warnings: list[str]) -> OcrResult:
    global _paddle_engine
    if _paddle_engine is None:
        from paddleocr import PaddleOCR

        try:  # PaddleOCR 3.x
            _paddle_engine = PaddleOCR(use_textline_orientation=True, lang="ch")
        except TypeError:  # PaddleOCR 2.x
            _paddle_engine = PaddleOCR(use_angle_cls=True, lang="ch")
    eng = _paddle_engine
    w, h = _img_wh(path)

    if hasattr(eng, "predict"):  # 3.x：predict 返回若干结果对象，带 rec_texts / rec_boxes(或 dt_polys)
        lines: list[OcrLine] = []
        for page in eng.predict(str(path)) or []:
            data = page
            if not isinstance(data, dict):
                data = getattr(page, "json", None) or {}
                data = data.get("res", data) if isinstance(data, dict) else {}
            texts = data.get("rec_texts") or []
            boxes = data.get("rec_boxes") or data.get("dt_polys") or []
            scores = data.get("rec_scores") or []
            for i, txt in enumerate(texts):
                if i >= len(boxes):
                    break
                box = boxes[i]
                if hasattr(box, "tolist"):
                    box = box.tolist()
                xs = [float(p[0]) for p in box]
                ys = [float(p[1]) for p in box]
                bbox = normalize_bbox(min(xs), min(ys), max(xs), max(ys), w, h)
                if bbox is None or not str(txt).strip():
                    continue
                score = float(scores[i]) if i < len(scores) else 0.0
                lines.append(OcrLine(text=str(txt).strip(), bbox=bbox, score=round(score, 3)))
        lines.sort(key=lambda l: (round(l.bbox[1], 2), l.bbox[0]))
        return OcrResult(text="\n".join(l.text for l in lines), engine="paddle", lines=lines, warnings=warnings)

    # 2.x：ocr(img, cls=True) → [ [ [poly, (text, score)], ... ] ]
    raw = eng.ocr(str(path), cls=True) or []
    items = []
    for page in raw:
        for entry in page or []:
            try:
                items.append([entry[0], entry[1][0], entry[1][1]])
            except Exception:
                continue
    lines = _lines_from_rapid_like(items, w, h)
    return OcrResult(text="\n".join(l.text for l in lines), engine="paddle", lines=lines, warnings=warnings)


def _recognize_tesseract(path, warnings: list[str]) -> OcrResult:
    import pytesseract
    from PIL import Image
    from pytesseract import Output

    with Image.open(str(path)) as im:
        w, h = im.size
        data = pytesseract.image_to_data(im, lang="chi_sim+eng", output_type=Output.DICT)

    groups: dict[tuple, list[int]] = {}
    count = len(data.get("text") or [])
    for i in range(count):
        if not (data["text"][i] or "").strip():
            continue
        key = (data["block_num"][i], data["par_num"][i], data["line_num"][i])
        groups.setdefault(key, []).append(i)

    lines: list[OcrLine] = []
    for idxs in groups.values():
        idxs.sort(key=lambda i: data["left"][i])
        parts: list[str] = []
        x0, y0, x1, y1 = 10**9, 10**9, -10**9, -10**9
        for i in idxs:
            parts.append(data["text"][i].strip())
            x0 = min(x0, data["left"][i])
            y0 = min(y0, data["top"][i])
            x1 = max(x1, data["left"][i] + data["width"][i])
            y1 = max(y1, data["top"][i] + data["height"][i])
        bbox = normalize_bbox(x0, y0, x1, y1, w, h)
        if bbox is not None:
            lines.append(OcrLine(text=" ".join(parts), bbox=bbox))
    lines.sort(key=lambda l: (round(l.bbox[1], 2), l.bbox[0]))
    return OcrResult(text="\n".join(l.text for l in lines), engine="tesseract", lines=lines, warnings=warnings)
