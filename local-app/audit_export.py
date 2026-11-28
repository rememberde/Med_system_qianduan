"""审计查询结果的导出：CSV / XLSX / PDF。

容器里没有 openpyxl、pandas、reportlab，只有 PyMuPDF（盖章功能已在用），
所以这里不引入新依赖：

- CSV：标准库 csv + UTF-8 BOM（Excel 直接双击不乱码）
- XLSX：标准库 zipfile + 手写 SpreadsheetML（最小可用工作簿，含表头样式与冻结首行）
- PDF：PyMuPDF Story 按 A4 横向自动分页，内嵌中文字体

对外只暴露三个 build_* 函数，均返回 bytes。
"""

import io
import json
import re
import zipfile
from csv import writer as csv_writer

MAX_CELL_CHARS = 32000  # Excel 单元格上限 32767，留余量

_XML_ILLEGAL = re.compile(
    "[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x84\x86-\x9f\ud800-\udfff]"
)


def _clean(value):
    text = "" if value is None else str(value)
    if len(text) > MAX_CELL_CHARS:
        text = text[:MAX_CELL_CHARS] + "…(截断)"
    return text


def _xml_text(value):
    text = _XML_ILLEGAL.sub("", _clean(value))
    return (
        text.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )


def _column_name(index):
    name = ""
    index += 1
    while index:
        index, remainder = divmod(index - 1, 26)
        name = chr(65 + remainder) + name
    return name


def build_csv(headers, rows, note_lines=None):
    """CSV（UTF-8 BOM）；note_lines 以 # 前缀写在表头之前，Excel 打开不影响阅读。"""
    buffer = io.StringIO()
    for line in note_lines or ():
        text = _clean(line)
        if text:
            csv_writer(buffer, lineterminator="\r\n").writerow(["# " + text])
    csv_writer(buffer, lineterminator="\r\n").writerow([_clean(h) for h in headers])
    for row in rows:
        csv_writer(buffer, lineterminator="\r\n").writerow([_clean(cell) for cell in row])
    return b"\xef\xbb\xbf" + buffer.getvalue().encode("utf-8")


def _sheet_xml(headers, rows, note_lines=None):
    notes = [_clean(line) for line in (note_lines or ()) if _clean(line)]
    header_row = len(notes) + 1
    parts = [
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>',
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">',
        '<sheetViews><sheetView workbookViewId="0">'
        '<pane ySplit="{0}" topLeftCell="A{1}" activePane="bottomLeft" state="frozen"/>'
        "</sheetView></sheetViews>".format(header_row, header_row + 1),
    ]
    widths = []
    for index, header in enumerate(headers):
        length = len(_clean(header))
        widths.append(min(52, max(10, length * 2 + 4)))
    parts.append("<cols>")
    for index, width in enumerate(widths):
        parts.append(
            '<col min="{}" max="{}" width="{}" customWidth="1"/>'.format(
                index + 1, index + 1, width
            )
        )
    parts.append("</cols><sheetData>")

    for offset, note in enumerate(notes, start=1):
        parts.append(
            '<row r="{0}"><c r="A{0}" t="inlineStr"><is><t>{1}</t></is></c></row>'.format(
                offset, _xml_text(note)
            )
        )

    parts.append('<row r="{}">'.format(header_row))
    for index, header in enumerate(headers):
        parts.append(
            '<c r="{}{}" s="1" t="inlineStr"><is><t>{}</t></is></c>'.format(
                _column_name(index), header_row, _xml_text(header)
            )
        )
    parts.append("</row>")

    for row_index, row in enumerate(rows, start=header_row + 1):
        parts.append('<row r="{}">'.format(row_index))
        for column_index, value in enumerate(row):
            ref = "{}{}".format(_column_name(column_index), row_index)
            if isinstance(value, bool) or value is None:
                parts.append('<c r="{}" t="inlineStr"><is><t>{}</t></is></c>'.format(
                    ref, _xml_text(value)
                ))
            elif isinstance(value, (int, float)):
                parts.append('<c r="{}"><v>{}</v></c>'.format(ref, value))
            else:
                parts.append('<c r="{}" t="inlineStr"><is><t>{}</t></is></c>'.format(
                    ref, _xml_text(value)
                ))
        parts.append("</row>")

    parts.append("</sheetData></worksheet>")
    return "".join(parts)


def build_xlsx(headers, rows, sheet_name="Sheet1", note_lines=None):
    """最小可用 xlsx：单表、表头加粗底色、冻结表头行。"""
    sheet_name = re.sub(r"[\[\]:*?/\\]", "_", _clean(sheet_name))[:31] or "Sheet1"
    content_types = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
        '<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
        '<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>'
        "</Types>"
    )
    root_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
        "</Relationships>"
    )
    workbook = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        '<sheets><sheet name="{}" sheetId="1" r:id="rId1"/></sheets></workbook>'.format(
            _xml_text(sheet_name)
        )
    )
    workbook_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>'
        '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>'
        "</Relationships>"
    )
    styles = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        '<fonts count="2"><font><sz val="10"/><name val="Microsoft YaHei"/></font>'
        '<font><b/><sz val="10"/><name val="Microsoft YaHei"/></font></fonts>'
        '<fills count="3"><fill><patternFill patternType="none"/></fill>'
        '<fill><patternFill patternType="gray125"/></fill>'
        '<fill><patternFill patternType="solid"><fgColor rgb="FFE8EEF7"/>'
        '<bgColor indexed="64"/></patternFill></fill></fills>'
        '<borders count="1"><border><left/><right/><top/><bottom/><diagonal/></border></borders>'
        '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
        '<cellXfs count="2"><xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>'
        '<xf numFmtId="0" fontId="1" fillId="2" borderId="0" xfId="0" applyFont="1" applyFill="1"/>'
        "</cellXfs></styleSheet>"
    )

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", content_types)
        archive.writestr("_rels/.rels", root_rels)
        archive.writestr("xl/workbook.xml", workbook)
        archive.writestr("xl/_rels/workbook.xml.rels", workbook_rels)
        archive.writestr("xl/styles.xml", styles)
        archive.writestr(
            "xl/worksheets/sheet1.xml", _sheet_xml(headers, rows, note_lines)
        )
    return buffer.getvalue()


_PDF_CSS = """
body { font-family: sans-serif; font-size: 8px; color: #1f2937; }
h1 { font-size: 15px; margin: 0 0 4px 0; color: #0f172a; }
.meta { font-size: 8px; color: #4b5563; margin: 0 0 8px 0; }
table { border-collapse: collapse; width: 100%; }
th { background: #e8eef7; font-size: 8px; text-align: left; padding: 3px 4px; border: 0.5px solid #9aa8bd; }
td { font-size: 7.6px; padding: 2.5px 4px; border: 0.5px solid #c7d0dd; vertical-align: top; }
tr:nth-child(even) td { background: #f6f8fb; }
"""


def build_pdf(title, meta_lines, headers, rows, landscape=True):
    """PDF：A4 横向、自动分页、内嵌中文字体。"""
    import fitz

    def cell(value):
        return "<td>{}</td>".format(_xml_text(value).replace("\n", "<br/>"))

    html_parts = [
        "<html><body>",
        "<h1>{}</h1>".format(_xml_text(title)),
        "".join('<p class="meta">{}</p>'.format(_xml_text(line)) for line in meta_lines),
        "<table><thead><tr>{}</tr></thead><tbody>".format(
            "".join("<th>{}</th>".format(_xml_text(header)) for header in headers)
        ),
    ]
    for row in rows:
        html_parts.append("<tr>{}</tr>".format("".join(cell(value) for value in row)))
    html_parts.append("</tbody></table></body></html>")
    html = "".join(html_parts)

    page_rect = fitz.Rect(0, 0, 842, 595) if landscape else fitz.paper_rect("a4")
    margin = 28
    text_rect = fitz.Rect(
        margin, margin, page_rect.width - margin, page_rect.height - margin
    )

    buffer = io.BytesIO()
    story = fitz.Story(html=html, user_css=_PDF_CSS)
    writer = fitz.DocumentWriter(buffer)
    pages = 0
    while True:
        device = writer.begin_page(page_rect)
        more, _filled = story.place(text_rect)
        story.draw(device)
        writer.end_page()
        pages += 1
        if not more or pages >= 400:
            break
    writer.close()
    data = buffer.getvalue()

    # 嵌入字体子集，避免动辄几 MB
    try:
        doc = fitz.open("pdf", data)
        doc.subset_fonts()
        trimmed = io.BytesIO()
        doc.save(trimmed, garbage=3, deflate=True)
        doc.close()
        data = trimmed.getvalue()
    except Exception:
        pass
    return data


def dump_json(value):
    """审计前后值的紧凑展示。"""
    if value is None:
        return ""
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except Exception:
            return value
    try:
        return json.dumps(value, ensure_ascii=False, sort_keys=True)
    except Exception:
        return str(value)
