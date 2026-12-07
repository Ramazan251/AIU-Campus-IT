"""Real Code 128 symbols and print-sized labels for individual asset units.

python-barcode supplies the symbol data and checksum. Qt paints the resulting
modules into PNG/PDF; PDF bars stay vector rectangles. No network or scanner
hardware is involved. Image/PDF functions need an existing QGuiApplication.

Primary documentation:
https://python-barcode.readthedocs.io/en/stable/supported-formats.html
https://python-barcode.readthedocs.io/en/stable/writers.html
"""

from __future__ import annotations

from functools import lru_cache
import math
import os
from pathlib import Path
import re
import tempfile
import xml.etree.ElementTree as ET

from barcode import Code128
from barcode.writer import SVGWriter
from PySide6.QtCore import QMarginsF, QPointF, QRectF, Qt
from PySide6.QtGui import (
    QColor,
    QFont,
    QFontDatabase,
    QFontMetricsF,
    QGuiApplication,
    QImage,
    QPageLayout,
    QPageSize,
    QPainter,
    QPdfWriter,
    QPen,
)

DPI = 300
MODULE_WIDTH_MM = 0.254  # Exactly three device pixels at 300 dpi.
MODULE_PIXELS = 3
QUIET_MODULES = 10
QUIET_ZONE_MM = MODULE_WIDTH_MM * QUIET_MODULES
BAR_HEIGHT_MM = 14.0
PAGE_WIDTH_MM, PAGE_HEIGHT_MM = 210.0, 297.0
LABEL_HEIGHT_MM = 50.0
NARROW_LABEL_WIDTH_MM, WIDE_LABEL_WIDTH_MM = 92.0, 188.0
LABEL_PADDING_MM = 4.0
MARGIN_X_MM, MARGIN_Y_MM = 11.0, 15.5
LABEL_GAP_MM = 4.0
ROWS_PER_PAGE = 5


def normalize_code(code: str) -> str:
    """Match the database's ASCII-only policy, preserving leading zeroes."""
    if not isinstance(code, str):
        raise ValueError("Штрихкод мәтін түрінде берілуі тиіс.")
    raw = code.strip()
    # Validate before uppercasing: e.g. the Unicode character ß must not become
    # an accepted ASCII SS code, and fullwidth lookalikes remain invalid.
    if not re.fullmatch(r"[A-Za-z0-9._/-]{3,32}", raw, flags=re.ASCII):
        raise ValueError(
            "Штрихкод 3–32 таңбадан тұруы тиіс: A–Z, 0–9, нүкте, _, / немесе -."
        )
    return raw.upper()


@lru_cache(maxsize=512)
def _modules(normalized_code: str) -> str:
    """Use the library's encoder, including start/stop and modulo-103 checksum."""
    return Code128(normalized_code).build()[0]


def _barcode_width_mm(code: str) -> float:
    return (len(_modules(code)) + 2 * QUIET_MODULES) * MODULE_WIDTH_MM


def barcode_svg(code: str) -> bytes:
    """Return a complete white-background SVG with the full readable code."""
    normalized = normalize_code(code)
    # Code 128 compresses numeric pairs, so a 32-digit symbol can be narrower
    # than its text. Fit the monospace caption without shrinking the modules.
    text_width_mm = _barcode_width_mm(normalized) - 2 * QUIET_ZONE_MM
    font_size = min(10.0, text_width_mm * 72 / 25.4 / (len(normalized) * 0.65))
    data = Code128(normalized, writer=SVGWriter()).render(
        {
            "module_width": MODULE_WIDTH_MM,
            "module_height": BAR_HEIGHT_MM,
            "quiet_zone": QUIET_ZONE_MM,
            "margin_top": QUIET_ZONE_MM,
            "margin_bottom": QUIET_ZONE_MM,
            "font_size": font_size,
            "text_distance": 2.5,
            "background": "white",
            "foreground": "black",
            "write_text": True,
        }
    )
    # QtSvg does not apply physical units consistently to x/y attributes.
    # Keep the encoder's exact bars, but express the drawing in one explicit
    # millimetre viewBox. Physical root dimensions still use millimetres.
    root = ET.fromstring(data)
    width = root.get("width").removesuffix("mm")
    height = root.get("height").removesuffix("mm")
    root.set("viewBox", f"0 0 {width} {height}")
    for node in root.iter():
        if node is root:
            continue
        if node.tag.endswith("}text"):
            node.set("font-family", "monospace")
        for key in ("x", "y", "width", "height"):
            value = node.get(key, "")
            if value.endswith("mm"):
                node.set(key, value[:-2])
        style = node.get("style", "")
        style = re.sub(
            r"font-size:([0-9.]+)pt",
            lambda match: f"font-size:{float(match.group(1)) * 25.4 / 72:.6f}",
            style,
        )
        if style:
            node.set("style", style)
    ET.register_namespace("", "http://www.w3.org/2000/svg")
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


def _require_gui_application():
    if not isinstance(QGuiApplication.instance(), QGuiApplication):
        raise RuntimeError("PNG/PDF жасау үшін алдымен Qt қолданбасын іске қосыңыз.")


def _mm(value: float) -> float:
    return value * DPI / 25.4


def _draw_modules(painter: QPainter, bits: str, x, y, module_width, height):
    """Draw uninterrupted black runs, without antialiasing barcode edges."""
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)
    painter.setPen(Qt.PenStyle.NoPen)
    start = None
    for index, bit in enumerate(bits + "0"):
        if bit == "1" and start is None:
            start = index
        elif bit == "0" and start is not None:
            painter.fillRect(
                QRectF(
                    x + start * module_width, y, (index - start) * module_width, height
                ),
                QColor("#000000"),
            )
            start = None
    painter.restore()


def barcode_image(code: str) -> QImage:
    """Return a 300-dpi PNG-ready QImage with integer-width barcode modules.

    The returned image contains the symbol, its full human-readable code and
    ten-module white quiet zones. Save it at its original size for printing.
    """
    normalized = normalize_code(code)
    _require_gui_application()
    bits = _modules(normalized)
    quiet = QUIET_MODULES * MODULE_PIXELS
    bar_height = round(_mm(BAR_HEIGHT_MM))
    text_gap, text_height = round(_mm(2)), round(_mm(4))
    width = (len(bits) + QUIET_MODULES * 2) * MODULE_PIXELS
    height = quiet * 2 + bar_height + text_gap + text_height
    image = QImage(width, height, QImage.Format.Format_RGB32)
    if image.isNull():
        raise MemoryError("Штрихкод суретін жасауға жад жеткіліксіз.")
    image.fill(QColor("#FFFFFF"))
    image.setDotsPerMeterX(round(DPI / 0.0254))
    image.setDotsPerMeterY(round(DPI / 0.0254))
    painter = QPainter(image)
    try:
        _draw_modules(painter, bits, quiet, quiet, MODULE_PIXELS, bar_height)
        font = QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont)
        font.setPixelSize(32)
        painter.setFont(font)
        painter.setPen(QColor("#000000"))
        while (
            QFontMetricsF(font, image).horizontalAdvance(normalized) > width - 2 * quiet
        ):
            font.setPixelSize(font.pixelSize() - 1)
        painter.setFont(font)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
        painter.drawText(
            QRectF(
                quiet, quiet + bar_height + text_gap, width - 2 * quiet, text_height
            ),
            Qt.AlignmentFlag.AlignCenter,
            normalized,
        )
    finally:
        painter.end()
    return image


def _font(points: float, *, bold=False, fixed=False) -> QFont:
    family = (
        QFontDatabase.SystemFont.FixedFont
        if fixed
        else QFontDatabase.SystemFont.GeneralFont
    )
    result = QFontDatabase.systemFont(family)
    result.setPointSizeF(points)
    result.setBold(bold)
    return result


def _draw_text_block(painter, text, rect, font, max_lines=1) -> bool:
    """Wrap within the block and use an explicit ellipsis instead of clipping."""
    text = " ".join(str(text).split())
    painter.setFont(font)
    painter.setPen(QColor("#000000"))
    metrics = QFontMetricsF(font, painter.device())
    line_height = metrics.lineSpacing()
    available_lines = max(1, min(max_lines, int(rect.height() / line_height)))
    remaining, lines, truncated = text, [], False
    while remaining and len(lines) < available_lines:
        if metrics.horizontalAdvance(remaining) <= rect.width():
            lines.append(remaining)
            remaining = ""
            break
        if len(lines) == available_lines - 1:
            lines.append(
                metrics.elidedText(remaining, Qt.TextElideMode.ElideRight, rect.width())
            )
            truncated = True
            break
        lo, hi = 1, len(remaining)
        while lo < hi:
            mid = (lo + hi + 1) // 2
            if metrics.horizontalAdvance(remaining[:mid]) <= rect.width():
                lo = mid
            else:
                hi = mid - 1
        cut = remaining.rfind(" ", 0, lo + 1)
        if cut <= 0:
            cut = lo
        lines.append(remaining[:cut].rstrip())
        remaining = remaining[cut:].lstrip()
    baseline = (
        rect.top() + (rect.height() - len(lines) * line_height) / 2 + metrics.ascent()
    )
    for line in lines:
        painter.drawText(QPointF(rect.left(), baseline), line)
        baseline += line_height
    return truncated


def _prepare_assets(assets) -> list[dict]:
    prepared, seen = [], set()
    for asset in assets:
        if not isinstance(asset, dict):
            raise ValueError(
                "Жапсырма деректері жабдық карточкаларының тізімі болуы тиіс."
            )
        item = dict(asset)
        code = normalize_code(item.get("barcode"))
        if code in seen:
            raise ValueError(f"Жапсырмаларда қайталанған штрихкод бар: {code}.")
        seen.add(code)
        item["barcode"] = code
        for field, title in (
            ("name", "Жабдық атауы"),
            ("inventory_no", "Инвентарлық нөмір"),
            ("location", "Орналасуы"),
        ):
            if not isinstance(item.get(field), str) or not item[field].strip():
                raise ValueError(f"{code}: «{title}» толтырылмаған.")
        prepared.append(item)
    if not prepared:
        raise ValueError("Жапсырмаға арналған жабдық таңдалмады.")
    return prepared


def _paint_label(painter, asset, x_mm, y_mm, label_width_mm) -> list[str]:
    code, bits = asset["barcode"], _modules(asset["barcode"])
    x, y, width, height = map(_mm, (x_mm, y_mm, label_width_mm, LABEL_HEIGHT_MM))
    painter.fillRect(QRectF(x, y, width, height), QColor("#FFFFFF"))
    painter.setPen(QPen(QColor("#B9B9B9"), _mm(0.12), Qt.PenStyle.DashLine))
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.drawRect(QRectF(x, y, width, height))
    inner_x, inner_width = x + _mm(LABEL_PADDING_MM), width - _mm(2 * LABEL_PADDING_MM)

    def block(text, top, block_height, font, lines=1):
        return _draw_text_block(
            painter,
            text,
            QRectF(inner_x, y + _mm(top), inner_width, _mm(block_height)),
            font,
            lines,
        )

    block("AIU · КАМПУС ЖАБДЫҒЫ", 2.0, 3.5, _font(6.8, bold=True))
    truncated = []
    if block(asset["name"], 5.9, 8.3, _font(8.5, bold=True), 2):
        truncated.append("name")
    symbol_width = _mm(_barcode_width_mm(code))
    symbol_x = round(x + (width - symbol_width) / 2)
    _draw_modules(
        painter,
        bits,
        symbol_x + QUIET_MODULES * MODULE_PIXELS,
        round(y + _mm(16.0)),
        MODULE_PIXELS,
        round(_mm(BAR_HEIGHT_MM)),
    )
    painter.setFont(_font(10, fixed=True))
    painter.setPen(QColor("#000000"))
    painter.drawText(
        QRectF(inner_x, y + _mm(30.8), inner_width, _mm(4.5)),
        Qt.AlignmentFlag.AlignCenter,
        code,
    )
    if block(f"Инв. №: {asset['inventory_no']}", 36.0, 4.0, _font(8)):
        truncated.append("inventory_no")
    if block(f"Орны: {asset['location']}", 40.0, 8.0, _font(8), 2):
        truncated.append("location")
    return truncated


def export_labels_pdf(path, assets) -> dict:
    """Atomically save all supplied unique physical-unit labels to an A4 PDF.

    Normal codes use 92×50 mm labels (2 columns, 10 per page). If any code needs
    a wider symbol, the whole job uses 188×50 mm labels (1 column, 5 per page).
    Modules and quiet zones retain their physical size, including 32-char codes.
    Print at 100% / actual size. Full field values remain in the asset database;
    labels explicitly ellipsize text that exceeds their two-line name/location.
    """
    prepared = _prepare_assets(assets)
    _require_gui_application()
    max_symbol_width = max(_barcode_width_mm(asset["barcode"]) for asset in prepared)
    columns = (
        2 if max_symbol_width <= NARROW_LABEL_WIDTH_MM - 2 * LABEL_PADDING_MM else 1
    )
    label_width = NARROW_LABEL_WIDTH_MM if columns == 2 else WIDE_LABEL_WIDTH_MM
    if max_symbol_width > label_width - 2 * LABEL_PADDING_MM:
        raise ValueError("Штрихкод жапсырма еніне сыймайды.")
    per_page = columns * ROWS_PER_PAGE
    pages = math.ceil(len(prepared) / per_page)
    destination = Path(path).expanduser().resolve()
    if destination.is_dir():
        raise IsADirectoryError(str(destination))
    destination.parent.mkdir(parents=True, exist_ok=True)
    handle, temporary_path = tempfile.mkstemp(
        prefix=".aiu-labels-", suffix=".pdf", dir=destination.parent
    )
    os.close(handle)
    truncated_fields = []
    try:
        writer = QPdfWriter(temporary_path)
        writer.setResolution(DPI)
        writer.setPageLayout(
            QPageLayout(
                QPageSize(QPageSize.PageSizeId.A4),
                QPageLayout.Orientation.Portrait,
                QMarginsF(0, 0, 0, 0),
                QPageLayout.Unit.Millimeter,
            )
        )
        writer.setTitle("AIU Campus IT · Штрихкод жапсырмалары")
        writer.setCreator("AIU Campus IT · python-barcode Code128 + Qt")
        painter = QPainter()
        try:
            if not painter.begin(writer):
                raise OSError("PDF файлын жазуға ашу мүмкін болмады.")
            painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
            for index, asset in enumerate(prepared):
                slot = index % per_page
                if index and slot == 0 and not writer.newPage():
                    raise OSError("PDF-ке жаңа бет қосылмады.")
                if slot == 0:
                    painter.fillRect(
                        QRectF(0, 0, writer.width(), writer.height()), QColor("#FFFFFF")
                    )
                row, column = divmod(slot, columns)
                clipped = _paint_label(
                    painter,
                    asset,
                    MARGIN_X_MM + column * (label_width + LABEL_GAP_MM),
                    MARGIN_Y_MM + row * (LABEL_HEIGHT_MM + LABEL_GAP_MM),
                    label_width,
                )
                if clipped:
                    truncated_fields.append(
                        {"barcode": asset["barcode"], "fields": clipped}
                    )
        finally:
            if painter.isActive():
                painter.end()
            # Release Qt's file handle before the atomic replace, also on Windows.
            del painter
            del writer
        if Path(temporary_path).stat().st_size < 100:
            raise OSError("PDF файлы толық жасалмады.")
        os.replace(temporary_path, destination)
    finally:
        if os.path.exists(temporary_path):
            os.unlink(temporary_path)
    return {
        "path": str(destination),
        "count": len(prepared),
        "pages": pages,
        "columns": columns,
        "rows_per_page": ROWS_PER_PAGE,
        "labels_per_page": per_page,
        "page_size_mm": [PAGE_WIDTH_MM, PAGE_HEIGHT_MM],
        "label_size_mm": [label_width, LABEL_HEIGHT_MM],
        "module_width_mm": MODULE_WIDTH_MM,
        "bar_height_mm": BAR_HEIGHT_MM,
        "quiet_zone_mm": QUIET_ZONE_MM,
        "print_scale_percent": 100,
        "truncated_fields": truncated_fields,
    }
