"""Write a single-sheet packaging ranking with its original JPEG/PNG pictures."""

import math
import os
from pathlib import Path
import re
import struct
import tempfile
import unicodedata
from xml.sax.saxutils import escape, quoteattr
from zipfile import ZIP_DEFLATED, ZipFile

HEADERS = ("模拟名次", "包装编号", "包装图", "产品名称", "包装款式", "模拟首选票数",
           "模拟总票数", "首选占比", "综合评价", "优点", "问题", "改进建议")
WIDTHS = (12, 12, 28, 35, 31, 17, 17, 16, 34, 36, 36, 40)
NOTE_FIELDS = ("summary", "pros", "issues", "advice")
SHEET_NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
OFFICE_RELS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PACKAGE_NS = "http://schemas.openxmlformats.org/package/2006"
DRAWING_NS = "http://schemas.openxmlformats.org/drawingml/2006"
MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml"
ILLEGAL_XML = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]")


def check_text(value):
    if not isinstance(value, str) or ILLEGAL_XML.search(value) or len(value) > 32767:
        raise ValueError("报告文本应为有效文字，且每格最多 32767 个字符。")
    return value


def string_cell(ref, text, style=0):
    return (f'<c r="{ref}" s="{style}" t="inlineStr"><is><t xml:space="preserve">'
            f'{escape(check_text(text))}</t></is></c>')


def formula_cell(ref, expression, cached_value, style=0):
    return f'<c r="{ref}" s="{style}"><f>{expression}</f><v>{cached_value}</v></c>'


def image_size(data):
    """Return format, width and height from PNG IHDR or a JPEG start-of-frame."""
    if data.startswith(b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR") and len(data) >= 33:
        width, height = struct.unpack_from(">II", data, 16)
        if width and height:
            return "png", width, height
    if data.startswith(b"\xff\xd8"):
        offset = 2
        while offset + 4 <= len(data) and data[offset] == 255:
            while offset < len(data) and data[offset] == 255:
                offset += 1
            if offset + 3 > len(data):
                break
            marker = data[offset]
            offset += 1
            size = int.from_bytes(data[offset:offset + 2], "big")
            if size < 2 or offset + size > len(data) or marker in (0xD9, 0xDA):
                break
            if marker in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9,
                          0xCA, 0xCB, 0xCD, 0xCE, 0xCF) and size >= 8:
                height, width = struct.unpack_from(">HH", data, offset + 3)
                if width and height:
                    return "jpg", width, height
            offset += size
    raise ValueError("包装图必须是尺寸可读取的 PNG 或 JPEG。")


def row_height(text_cells):
    lines = 1
    for col, text in text_cells.items():
        wrapped = 0
        for line in text.splitlines() or [""]:
            units = sum(2 if unicodedata.east_asian_width(c) in ("W", "F") else 1 for c in line)
            wrapped += max(1, math.ceil(units / (WIDTHS[ord(col) - 65] - 3)))
        lines = max(lines, wrapped)
    return min(409, max(127.5, 9 + lines * 18))


def picture_anchor(number, row_index, description, width, height, height_pt):
    # Excel units: Arial 12 normal font = 9 px per digit, 1 px = 9525 EMUs.
    box_width = WIDTHS[2] * 9
    box_height = height_pt / 0.75
    scale = min((box_width - 12) / width, 158 / height)
    width, height = width * scale, height * scale
    left, top = (box_width - width) / 2, (box_height - height) / 2

    def marker(tag, x, y):
        return (f'<xdr:{tag}><xdr:col>2</xdr:col><xdr:colOff>{round(x * 9525)}</xdr:colOff>'
                f'<xdr:row>{row_index}</xdr:row><xdr:rowOff>{round(y * 9525)}</xdr:rowOff></xdr:{tag}>')

    return (f'<xdr:twoCellAnchor>{marker("from", left, top)}{marker("to", left + width, top + height)}'
            f'<xdr:pic><xdr:nvPicPr><xdr:cNvPr id="{number}" name="包装图 {number}" '
            f'descr={quoteattr(description)}/><xdr:cNvPicPr><a:picLocks noChangeAspect="1"/>'
            f'</xdr:cNvPicPr></xdr:nvPicPr><xdr:blipFill><a:blip r:embed="rId{number}"/>'
            '<a:stretch><a:fillRect/></a:stretch></xdr:blipFill><xdr:spPr><a:prstGeom prst="rect">'
            '<a:avLst/></a:prstGeom></xdr:spPr></xdr:pic><xdr:clientData/></xdr:twoCellAnchor>')


def relationships(entries):
    items = (f'<Relationship Id="rId{i}" Type="{OFFICE_RELS}/{kind}" Target="{target}"/>'
             for i, (kind, target) in enumerate(entries, 1))
    return f'<Relationships xmlns="{PACKAGE_NS}/relationships">' + "".join(items) + '</Relationships>'


def add_workbook_parts(archive):
    overrides = (("workbook.xml", f"{MIME}.sheet.main+xml"),
                 ("worksheets/sheet1.xml", f"{MIME}.worksheet+xml"),
                 ("styles.xml", f"{MIME}.styles+xml"),
                 ("drawings/drawing1.xml", "application/vnd.openxmlformats-officedocument.drawing+xml"))
    archive.writestr("[Content_Types].xml", f'<Types xmlns="{PACKAGE_NS}/content-types">'
                     '<Default Extension="xml" ContentType="application/xml"/>'
                     '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                     '<Default Extension="png" ContentType="image/png"/><Default Extension="jpg" ContentType="image/jpeg"/>'
                     + "".join(f'<Override PartName="/xl/{path}" ContentType="{mime}"/>' for path, mime in overrides)
                     + '</Types>')
    archive.writestr("_rels/.rels", relationships([("officeDocument", "xl/workbook.xml")]))
    archive.writestr("xl/workbook.xml", f'<workbook xmlns="{SHEET_NS}" xmlns:r="{OFFICE_RELS}">'
                     '<sheets><sheet name="包装排名" sheetId="1" r:id="rId1"/></sheets>'
                     '<calcPr calcId="191029" fullCalcOnLoad="1"/></workbook>')
    archive.writestr("xl/_rels/workbook.xml.rels", relationships([("worksheet", "worksheets/sheet1.xml"),
                                                                  ("styles", "styles.xml")]))
    archive.writestr("xl/worksheets/_rels/sheet1.xml.rels", relationships([("drawing", "../drawings/drawing1.xml")]))
    align = '<alignment horizontal="center" vertical="center" wrapText="1"/>'
    styles = (f'<styleSheet xmlns="{SHEET_NS}"><fonts count="2">'
              '<font><sz val="12"/><color rgb="FF242A38"/><name val="Arial"/></font>'
              '<font><b/><sz val="11"/><color rgb="FFFFFFFF"/><name val="等线"/></font></fonts>'
              '<fills count="3"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/>'
              '</fill><fill><patternFill patternType="solid"><fgColor rgb="FF344568"/>'
              '<bgColor indexed="64"/></patternFill></fill></fills><borders count="1"><border/></borders>'
              '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
              '<cellXfs count="3">'
              + "".join(f'<xf numFmtId="{fmt}" fontId="{font}" fillId="{fill}" borderId="0" xfId="0" '
                        f'applyFont="1" applyFill="1" applyNumberFormat="1" applyAlignment="1">{align}</xf>'
                        for fmt, font, fill in [(0, 0, 0), (0, 1, 2), (10, 0, 0)])
              + '</cellXfs><cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/>'
                '</cellStyles></styleSheet>')
    archive.writestr("xl/styles.xml", styles)


def write_report(path, candidates, counts, notes):
    """Create a workbook from an audited tally and per-candidate notes for this run."""
    ids = [candidate["id"] for candidate in candidates]
    if not ids or len(set(ids)) != len(ids) or set(ids) != counts.keys() or set(ids) != notes.keys():
        raise ValueError("包装编号重复或与票数、评价不一致。")
    if any(type(n) is not int or n < 0 for n in counts.values()) or sum(counts.values()) == 0:
        raise ValueError("票数必须为非负整数且总票数大于零。")
    total = sum(counts.values())
    ordered = sorted(candidates, key=lambda c: (-counts[c["id"]], c["id"]))
    end = len(ordered) + 1
    header = "".join(string_cell(f"{chr(65 + i)}1", h, 1) for i, h in enumerate(HEADERS))
    rows = [f'<row r="1" ht="40" customHeight="1">{header}</row>']
    anchors, image_links = [], []
    path = Path(path)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as temp:
        temporary_path = Path(temp.name)
    try:
        with ZipFile(temporary_path, "w", ZIP_DEFLATED) as archive:
            add_workbook_parts(archive)
            for number, candidate in enumerate(ordered, 1):
                r = number + 1
                key = candidate["id"]
                n = counts[key]
                texts = {"B": key, "C": "", "D": candidate["name"], "E": candidate["style"]}
                texts.update({c: notes[key][field] for c, field in zip("IJKL", NOTE_FIELDS)})
                cells = {c: string_cell(f"{c}{r}", value) for c, value in texts.items()}
                ht = row_height(texts)
                rank = 1 + sum(other > n for other in counts.values())
                cells["A"] = formula_cell(f"A{r}", f"RANK(F{r},$F$2:$F${end},0)", rank)
                cells["F"] = f'<c r="F{r}" s="0"><v>{n}</v></c>'
                cells["G"] = formula_cell(f"G{r}", f"SUM($F$2:$F${end})", total)
                cells["H"] = formula_cell(f"H{r}", f"F{r}/G{r}", n / total, 2)
                rows.append(f'<row r="{r}" ht="{ht}" customHeight="1">' + "".join(cells[c] for c in "ABCDEFGHIJKL") + '</row>')

                data = Path(candidate["image"]).read_bytes()
                extension, width, height = image_size(data)
                media = f"media/image{number}.{extension}"
                archive.writestr(f"xl/{media}", data)
                image_links.append(("image", f"../{media}"))
                caption = f'{key} · {candidate["name"]} · {candidate["style"]}'
                anchors.append(picture_anchor(number, number, caption, width, height, ht))

            columns = "".join(f'<col min="{i}" max="{i}" width="{w}" customWidth="1"/>'
                              for i, w in enumerate(WIDTHS, 1))
            archive.writestr("xl/worksheets/sheet1.xml",
                             f'<worksheet xmlns="{SHEET_NS}" xmlns:r="{OFFICE_RELS}"><dimension ref="A1:L{end}"/>'
                             '<sheetViews><sheetView workbookViewId="0" showGridLines="0"><pane ySplit="1" '
                             'topLeftCell="A2" activePane="bottomLeft" state="frozen"/></sheetView></sheetViews>'
                             f'<sheetFormatPr defaultRowHeight="18"/><cols>{columns}</cols><sheetData>{"".join(rows)}'
                             f'</sheetData><autoFilter ref="A1:L{end}"/><drawing r:id="rId1"/></worksheet>')
            archive.writestr("xl/drawings/drawing1.xml",
                             f'<xdr:wsDr xmlns:xdr="{DRAWING_NS}/spreadsheetDrawing" xmlns:a="{DRAWING_NS}/main" '
                             f'xmlns:r="{OFFICE_RELS}">{"".join(anchors)}</xdr:wsDr>')
            archive.writestr("xl/drawings/_rels/drawing1.xml.rels", relationships(image_links))
        os.replace(temporary_path, path)
    finally:
        temporary_path.unlink(missing_ok=True)
