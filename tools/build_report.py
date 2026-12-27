"""归档构建器：早期 AI 设计风格版《大数据综合实训报告》（首页附原任务书）。

注意：最终提交版已按学校《实训报告模板》重做，见 tools/build_report_template.py。
本脚本仅用于重建 docs/report/archive/ 下的设计风格存档稿，不再写入正式报告路径。

运行环境（本机 DSH 随附 Python，含 python-docx/Pillow/pypdf）：
    <bundled python> tools/build_report.py [--pages-json docs/report/toc_pages.json]

设计：
- 以原始任务书 DOCX 为底稿，不修改其正文/样式；追加“新页节”承载报告，报告使用独立自定义样式。
- 所有数字来自真实 artifacts/evidence 与 docs/evidence；图片来自真实运行截图。
- 第一遍生成占位目录 → document_convert 转 PDF → 读取 PDF 各页定位标题页码 → 第二遍回填静态目录。
"""

from __future__ import annotations

import argparse
import json
import re
from datetime import datetime
from pathlib import Path
from typing import Iterable, Sequence

from docx import Document
from docx.enum.section import WD_SECTION
from docx.enum.style import WD_STYLE_TYPE
from docx.enum.table import WD_ALIGN_VERTICAL, WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_LINE_SPACING, WD_TAB_ALIGNMENT, WD_TAB_LEADER
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Mm, Pt, RGBColor

ROOT = Path(__file__).resolve().parents[1]
REPORT_DIR = ROOT / "docs" / "report" / "archive"
SHOTS = ROOT / "docs" / "evidence" / "screenshots"
TASKBOOK = ROOT / "docs" / "reference" / "大数据综合实训任务书.docx"
OUT_DOCX = REPORT_DIR / "大数据综合实训报告_题号04_设计风格版.docx"

NAVY = "0B2545"
INK = "102A43"
SOFT = "334E68"
MUTED = "627D98"
TEAL = "0D9488"
TEAL_DARK = "0B5E63"
AMBER = "B45309"
LIGHT_TEAL = "EFFAF8"
LIGHT_BLUE = "EEF6FC"
ZEBRA = "F4F9FA"
LINE = "D8E6EC"
WHITE = "FFFFFF"

HEAD_FONT = "Microsoft YaHei"
# Report-only fonts: use the installed Microsoft YaHei consistently for CJK and Latin body text.
# The original taskbook runs keep their own direct formatting; we do not modify shared built-in styles.
BODY_EAST = "Microsoft YaHei"
BODY_ASCII = "Microsoft YaHei"
MONO = "Consolas"

TOC_ENTRIES: list[tuple[int, str]] = [
    (0, "摘要"),
    (0, "第1章 需求分析与选题"),
    (1, "1.1 背景与题号选择"),
    (1, "1.2 用户、输入输出与边界"),
    (1, "1.3 可检验需求与验收口径"),
    (0, "第2章 总体设计"),
    (1, "2.1 设计原则与总体架构"),
    (1, "2.2 技术选型与算法取舍"),
    (1, "2.3 数据规模、部署与风险"),
    (0, "第3章 详细设计"),
    (1, "3.1 合成数据生成模型"),
    (1, "3.2 字段、清洗规则与隔离设计"),
    (1, "3.3 数仓表与指标口径"),
    (1, "3.4 离线看板设计"),
    (1, "3.5 复杂度与异常处理"),
    (0, "第4章 系统实现与版本管理"),
    (1, "4.1 模块实现与命令行"),
    (1, "4.2 关键改动：差异、测试与解释"),
    (1, "4.3 Git 版本历史"),
    (1, "4.4 本地等效任务与进度管理"),
    (0, "第5章 运行结果与实测分析"),
    (1, "5.1 正式运行结果总览"),
    (1, "5.2 科室就诊量与季节趋势"),
    (1, "5.3 时段节律、人群结构与费用"),
    (1, "5.4 数据质量实测"),
    (0, "第6章 测试、性能与复测"),
    (1, "6.1 测试策略与结果"),
    (1, "6.2 黄金样例与独立对账"),
    (1, "6.3 引擎对比实验"),
    (1, "6.4 AI 预测失准、根因与优化复测"),
    (1, "6.5 残余风险与局限"),
    (0, "第7章 AI 协作与决策记录"),
    (1, "7.1 两种 AI 协作方案比较"),
    (1, "7.2 工具、智能体、模型与人机分工"),
    (1, "7.3 两次决策记录"),
    (1, "7.4 建议验证与反思"),
    (0, "第8章 总结与展望"),
    (0, "参考文献"),
    (0, "附录A 运行说明、依赖清单与交付物"),
    (0, "附录B 证据索引"),
]


# ----------------------------------------------------------------------------- styles / low-level helpers
def _set_rfonts(rpr, ascii_font: str, east_font: str) -> None:
    rfonts = rpr.rFonts
    if rfonts is None:
        rfonts = OxmlElement("w:rFonts")
        rpr.insert(0, rfonts)
    rfonts.set(qn("w:ascii"), ascii_font)
    rfonts.set(qn("w:hAnsi"), ascii_font)
    rfonts.set(qn("w:eastAsia"), east_font)
    rfonts.set(qn("w:cs"), ascii_font)


def style_font(style, ascii_font: str, east_font: str, size: float, bold: bool = False, color: str = INK) -> None:
    style.font.name = ascii_font
    style.font.size = Pt(size)
    style.font.bold = bold
    style.font.color.rgb = RGBColor.from_string(color)
    _set_rfonts(style.element.get_or_add_rPr(), ascii_font, east_font)


def run_font(run, ascii_font: str, east_font: str, size: float, bold: bool = False, color: str = INK, italic: bool = False) -> None:
    run.font.name = ascii_font
    run.font.size = Pt(size)
    run.font.bold = bold
    run.font.italic = italic
    run.font.color.rgb = RGBColor.from_string(color)
    _set_rfonts(run._element.get_or_add_rPr(), ascii_font, east_font)


def add_style(doc, name: str, size: float, *, bold: bool = False, color: str = INK, ascii_font: str = HEAD_FONT, east_font: str = HEAD_FONT,
              before: float = 0, after: float = 4, line: float = 1.45, keep_next: bool = False, page_break: bool = False,
              align=WD_ALIGN_PARAGRAPH.LEFT):
    st = doc.styles.add_style(name, WD_STYLE_TYPE.PARAGRAPH)
    st.base_style = doc.styles["Normal"]
    style_font(st, ascii_font, east_font, size, bold, color)
    pf = st.paragraph_format
    pf.space_before = Pt(before)
    pf.space_after = Pt(after)
    pf.line_spacing = line
    pf.keep_with_next = keep_next
    pf.page_break_before = page_break
    pf.alignment = align
    return st


def install_styles(doc) -> None:
    add_style(doc, "MF Body", 10.5, color=INK, ascii_font=BODY_ASCII, east_font=BODY_EAST, after=4, line=1.55, align=WD_ALIGN_PARAGRAPH.JUSTIFY)
    add_style(doc, "MF Bullet", 10.3, color=INK, ascii_font=BODY_ASCII, east_font=BODY_EAST, after=2.5, line=1.5, align=WD_ALIGN_PARAGRAPH.JUSTIFY)
    add_style(doc, "MF Caption", 8.8, color=MUTED, ascii_font=HEAD_FONT, east_font=HEAD_FONT, before=2, after=7, line=1.25, align=WD_ALIGN_PARAGRAPH.CENTER)
    h1 = add_style(doc, "MF Heading 1", 19, bold=True, color=NAVY, before=0, after=12, line=1.3, keep_next=True, page_break=True)
    pPr = h1.element.get_or_add_pPr()
    pBdr = OxmlElement("w:pBdr")
    bottom = OxmlElement("w:bottom")
    bottom.set(qn("w:val"), "single"); bottom.set(qn("w:sz"), "14"); bottom.set(qn("w:space"), "7"); bottom.set(qn("w:color"), TEAL)
    pBdr.append(bottom); pPr.append(pBdr)
    add_style(doc, "MF Heading 2", 13.5, bold=True, color=TEAL_DARK, before=12, after=5, line=1.35, keep_next=True)
    add_style(doc, "MF Heading 3", 11.3, bold=True, color=INK, before=8, after=3, line=1.35, keep_next=True)
    add_style(doc, "MF Table", 8.8, color=INK, ascii_font=HEAD_FONT, east_font=HEAD_FONT, after=0, line=1.18)
    add_style(doc, "MF Table Head", 8.8, bold=True, color=WHITE, ascii_font=HEAD_FONT, east_font=HEAD_FONT, after=0, line=1.18)
    add_style(doc, "MF Quote", 10.0, color=SOFT, ascii_font=BODY_ASCII, east_font=BODY_EAST, after=4, line=1.55, align=WD_ALIGN_PARAGRAPH.JUSTIFY)


def shade_paragraph(p, fill: str) -> None:
    pPr = p._p.get_or_add_pPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear"); shd.set(qn("w:color"), "auto"); shd.set(qn("w:fill"), fill)
    pPr.append(shd)


def shade_cell(cell, fill: str) -> None:
    tcPr = cell._tc.get_or_add_tcPr()
    for old in tcPr.findall(qn("w:shd")):
        tcPr.remove(old)
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear"); shd.set(qn("w:color"), "auto"); shd.set(qn("w:fill"), fill)
    tcPr.append(shd)


def set_cell_margins(cell, top: int = 55, start: int = 85, bottom: int = 55, end: int = 85) -> None:
    tcPr = cell._tc.get_or_add_tcPr()
    mar = OxmlElement("w:tcMar")
    for tag, val in (("top", top), ("start", start), ("bottom", bottom), ("end", end)):
        el = OxmlElement(f"w:{tag}")
        el.set(qn("w:w"), str(val)); el.set(qn("w:type"), "dxa"); mar.append(el)
    tcPr.append(mar)


def set_table_borders(table, color: str = LINE, size: int = 4, inside: bool = True) -> None:
    tblPr = table._tbl.tblPr
    for old in tblPr.findall(qn("w:tblBorders")):
        tblPr.remove(old)
    borders = OxmlElement("w:tblBorders")
    edges = ["top", "left", "bottom", "right"] + (["insideH", "insideV"] if inside else [])
    for edge in edges:
        el = OxmlElement(f"w:{edge}")
        el.set(qn("w:val"), "single"); el.set(qn("w:sz"), str(size)); el.set(qn("w:space"), "0"); el.set(qn("w:color"), color)
        borders.append(el)
    tblPr.append(borders)


def mark_header_row(row) -> None:
    trPr = row._tr.get_or_add_trPr()
    el = OxmlElement("w:tblHeader")
    el.set(qn("w:val"), "true")
    trPr.append(el)


def prevent_row_split(row) -> None:
    trPr = row._tr.get_or_add_trPr()
    el = OxmlElement("w:cantSplit")
    el.set(qn("w:val"), "true")
    trPr.append(el)


RICH_RE = re.compile(r"(\*\*.+?\*\*|`.+?`)")


def add_rich(p, text: str, *, size: float = 10.5, ascii_font: str = BODY_ASCII, east_font: str = BODY_EAST, color: str = INK) -> None:
    for piece in RICH_RE.split(text):
        if not piece:
            continue
        if piece.startswith("**") and piece.endswith("**"):
            r = p.add_run(piece[2:-2])
            run_font(r, HEAD_FONT, HEAD_FONT, size, True, color)
        elif piece.startswith("`") and piece.endswith("`"):
            r = p.add_run(piece[1:-1])
            run_font(r, MONO, HEAD_FONT, size - 1.0, False, TEAL_DARK)
        else:
            r = p.add_run(piece)
            run_font(r, ascii_font, east_font, size, False, color)


class ReportWriter:
    def __init__(self, doc, pages: dict[str, str]):
        self.doc = doc
        self.pages = pages
        self.table_no = 0
        self.fig_no = 0
        self.chapter = 0

    # --- blocks
    def h1(self, title: str) -> None:
        self.doc.add_paragraph(title, style="MF Heading 1")
        if re.match(r"^第(\d+)章", title):
            self.chapter = int(re.match(r"^第(\d+)章", title).group(1))
            self.table_no = 0
            self.fig_no = 0

    def h2(self, title: str) -> None:
        self.doc.add_paragraph(title, style="MF Heading 2")

    def h3(self, title: str) -> None:
        self.doc.add_paragraph(title, style="MF Heading 3")

    def p(self, text: str, *, indent: bool = True, after: float = 4, before: float = 0, size: float = 10.5, color: str = INK, align=WD_ALIGN_PARAGRAPH.JUSTIFY):
        p = self.doc.add_paragraph(style="MF Body")
        p.paragraph_format.first_line_indent = Pt(size * 2) if indent else Pt(0)
        p.paragraph_format.space_after = Pt(after)
        p.paragraph_format.space_before = Pt(before)
        p.paragraph_format.alignment = align
        add_rich(p, text, size=size, color=color)
        return p

    def bullet(self, text: str, *, level: int = 0, after: float = 2.5) -> None:
        p = self.doc.add_paragraph(style="MF Bullet")
        p.paragraph_format.left_indent = Cm(0.74 + 0.58 * level)
        p.paragraph_format.first_line_indent = Cm(-0.42)
        p.paragraph_format.space_after = Pt(after)
        mark = "• " if level == 0 else "– "
        r = p.add_run(mark)
        run_font(r, HEAD_FONT, HEAD_FONT, 10.3, True, TEAL_DARK if level == 0 else MUTED)
        add_rich(p, text, size=10.3)

    def spacer(self, pt: float = 4) -> None:
        p = self.doc.add_paragraph()
        p.paragraph_format.space_before = Pt(0)
        p.paragraph_format.space_after = Pt(0)
        p.paragraph_format.line_spacing = Pt(pt)

    def caption(self, kind: str, text: str) -> None:
        if kind == "table":
            self.table_no += 1
            label = f"表 {self.chapter}-{self.table_no}　{text}"
        else:
            self.fig_no += 1
            label = f"图 {self.chapter}-{self.fig_no}　{text}"
        p = self.doc.add_paragraph(style="MF Caption")
        r = p.add_run(label)
        run_font(r, HEAD_FONT, HEAD_FONT, 8.8, False, MUTED)

    def table(self, headers: Sequence[str], rows: Iterable[Sequence[str]], widths: Sequence[float], caption: str | None = None,
              *, font_size: float = 8.7, header_fill: str = NAVY, right_cols: set[int] | None = None, center_cols: set[int] | None = None,
              first_col_bold: bool = False, row_colors: dict[int, str] | None = None) -> None:
        rows = [list(map(str, row)) for row in rows]
        if caption:
            self.caption("table", caption)
        right_cols = right_cols or set()
        center_cols = center_cols or set()
        row_colors = row_colors or {}
        table = self.doc.add_table(rows=1 + len(rows), cols=len(headers))
        table.alignment = WD_TABLE_ALIGNMENT.CENTER
        table.autofit = False
        set_table_borders(table)
        # header
        hrow = table.rows[0]
        mark_header_row(hrow)
        for j, text in enumerate(headers):
            cell = hrow.cells[j]
            cell.width = Cm(widths[j])
            shade_cell(cell, header_fill)
            set_cell_margins(cell)
            cell.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
            p = cell.paragraphs[0]
            p.style = self.doc.styles["MF Table Head"]
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER if j in center_cols or j in right_cols else WD_ALIGN_PARAGRAPH.LEFT
            r = p.add_run(text.replace("**", "").replace("`", ""))
            run_font(r, HEAD_FONT, HEAD_FONT, font_size, True, WHITE)
        for i, row in enumerate(rows):
            trow = table.rows[i + 1]
            prevent_row_split(trow)
            for j, text in enumerate(row):
                cell = trow.cells[j]
                cell.width = Cm(widths[j])
                fill = row_colors.get(i, ZEBRA if i % 2 == 1 else WHITE)
                if fill != WHITE:
                    shade_cell(cell, fill)
                set_cell_margins(cell)
                cell.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
                p = cell.paragraphs[0]
                p.style = self.doc.styles["MF Table"]
                p.alignment = WD_ALIGN_PARAGRAPH.RIGHT if j in right_cols else (WD_ALIGN_PARAGRAPH.CENTER if j in center_cols else WD_ALIGN_PARAGRAPH.LEFT)
                bold = first_col_bold and j == 0
                r = p.add_run(text.replace("**", "").replace("`", ""))
                run_font(r, HEAD_FONT, HEAD_FONT, font_size, bold, INK if not bold else NAVY)
        self.spacer(3)

    def figure(self, filename: str, caption: str, width_cm: float = 16.2) -> None:
        path = SHOTS / filename
        p = self.doc.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p.paragraph_format.space_before = Pt(4)
        p.paragraph_format.space_after = Pt(1)
        p.paragraph_format.keep_with_next = True
        p.add_run().add_picture(str(path), width=Cm(width_cm))
        self.caption("figure", caption)

    def callout(self, title: str, text: str, *, fill: str = LIGHT_TEAL, accent: str = TEAL, title_color: str = TEAL_DARK) -> None:
        table = self.doc.add_table(rows=1, cols=1)
        table.alignment = WD_TABLE_ALIGNMENT.CENTER
        table.autofit = False
        cell = table.cell(0, 0)
        cell.width = Cm(16.4)
        shade_cell(cell, fill)
        set_cell_margins(cell, 110, 150, 110, 150)
        tcPr = cell._tc.get_or_add_tcPr()
        borders = OxmlElement("w:tcBorders")
        for edge, sz, col in (("top", 4, fill), ("bottom", 4, fill), ("right", 4, fill), ("left", 26, accent)):
            el = OxmlElement(f"w:{edge}")
            el.set(qn("w:val"), "single"); el.set(qn("w:sz"), str(sz)); el.set(qn("w:space"), "0"); el.set(qn("w:color"), col)
            borders.append(el)
        tcPr.append(borders)
        p = cell.paragraphs[0]
        p.paragraph_format.space_after = Pt(2)
        p.style = self.doc.styles["MF Table"]
        r = p.add_run(title)
        run_font(r, HEAD_FONT, HEAD_FONT, 10.2, True, title_color)
        p2 = cell.add_paragraph()
        p2.paragraph_format.space_after = Pt(0)
        p2.paragraph_format.line_spacing = 1.5
        p2.style = self.doc.styles["MF Table"]
        add_rich(p2, text, size=9.8, color=SOFT)
        self.spacer(5)

    def code_block(self, text: str, *, fill: str = "F4F8FA", accent: str = TEAL, size: float = 8.2) -> None:
        table = self.doc.add_table(rows=1, cols=1)
        table.alignment = WD_TABLE_ALIGNMENT.CENTER
        table.autofit = False
        cell = table.cell(0, 0)
        cell.width = Cm(16.4)
        shade_cell(cell, fill)
        set_cell_margins(cell, 90, 130, 90, 130)
        tcPr = cell._tc.get_or_add_tcPr()
        borders = OxmlElement("w:tcBorders")
        for edge, sz in (("top", 4), ("bottom", 4), ("right", 4), ("left", 20)):
            el = OxmlElement(f"w:{edge}")
            el.set(qn("w:val"), "single"); el.set(qn("w:sz"), str(sz)); el.set(qn("w:space"), "0"); el.set(qn("w:color"), accent if edge == "left" else fill)
            borders.append(el)
        tcPr.append(borders)
        p = cell.paragraphs[0]
        p.paragraph_format.space_after = Pt(0)
        p.paragraph_format.line_spacing = 1.12
        p.style = self.doc.styles["MF Table"]
        lines = text.strip("\n").splitlines()
        for idx, line in enumerate(lines):
            r = p.add_run(line)
            color = INK
            if line.startswith("+") and not line.startswith("+++"):
                color = "0B766F"
            elif line.startswith("-") and not line.startswith("---"):
                color = "B42318"
            run_font(r, MONO, HEAD_FONT, size, color=color)
            if idx < len(lines) - 1:
                r.add_break()
        self.spacer(5)


# ----------------------------------------------------------------------------- document chrome
def add_field(paragraph, instr: str, placeholder: str = "1", *, size: float = 8.5, color: str = MUTED) -> None:
    def add_char(kind: str):
        r = paragraph.add_run()
        run_font(r, HEAD_FONT, HEAD_FONT, size, False, color)
        el = OxmlElement("w:fldChar")
        el.set(qn("w:fldCharType"), kind)
        r._r.append(el)

    add_char("begin")
    r = paragraph.add_run()
    run_font(r, HEAD_FONT, HEAD_FONT, size, False, color)
    it = OxmlElement("w:instrText")
    it.set(qn("xml:space"), "preserve")
    it.text = f" {instr} "
    r._r.append(it)
    add_char("separate")
    r = paragraph.add_run(placeholder)
    run_font(r, HEAD_FONT, HEAD_FONT, size, False, color)
    add_char("end")


def bottom_rule(paragraph, color: str = TEAL, size: int = 18) -> None:
    pPr = paragraph._p.get_or_add_pPr()
    pBdr = OxmlElement("w:pBdr")
    bottom = OxmlElement("w:bottom")
    bottom.set(qn("w:val"), "single"); bottom.set(qn("w:sz"), str(size)); bottom.set(qn("w:space"), "4"); bottom.set(qn("w:color"), color)
    pBdr.append(bottom); pPr.append(pBdr)


def configure_report_section(doc) -> None:
    sec = doc.add_section(WD_SECTION.NEW_PAGE)
    sec.page_width = Mm(210)
    sec.page_height = Mm(297)
    sec.top_margin = Cm(2.25)
    sec.bottom_margin = Cm(2.05)
    sec.left_margin = Cm(2.15)
    sec.right_margin = Cm(2.15)
    sec.header_distance = Cm(1.0)
    sec.footer_distance = Cm(0.95)
    sec.different_first_page_header_footer = True
    # The original taskbook section uses a strict line grid (docGrid lines, linePitch=312) and start=0.
    # Those properties were cloned into the new section; remove them for the report only so our
    # paragraph spacing is honored and page numbering can restart at the cover.
    for tag in ("w:docGrid", "w:pgNumType"):
        for old in sec._sectPr.findall(qn(tag)):
            sec._sectPr.remove(old)
    # Page numbering restarts at report cover.
    pgNumType = OxmlElement("w:pgNumType")
    pgNumType.set(qn("w:start"), "1")
    sec._sectPr.append(pgNumType)
    # Normal header / footer; first-page header/footer stay empty.
    header = sec.header
    header.is_linked_to_previous = False
    hp = header.paragraphs[0]
    hp.text = ""
    hp.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    r = hp.add_run("MedFlow Insight  ·  大数据综合实训报告  ·  题号 04")
    run_font(r, HEAD_FONT, HEAD_FONT, 8.4, False, MUTED)
    bottom_rule(hp, LINE, 4)
    footer = sec.footer
    footer.is_linked_to_previous = False
    fp = footer.paragraphs[0]
    fp.text = ""
    fp.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r = fp.add_run("—  ")
    run_font(r, HEAD_FONT, HEAD_FONT, 8.5, False, MUTED)
    add_field(fp, "PAGE", "1")
    r = fp.add_run("  —")
    run_font(r, HEAD_FONT, HEAD_FONT, 8.5, False, MUTED)
    # Explicitly clear first-page parts.
    for part in (sec.first_page_header, sec.first_page_footer):
        part.is_linked_to_previous = False
        for p in part.paragraphs:
            p.text = ""
            pPr = p._p.pPr
            if pPr is not None:
                p._p.remove(pPr)


def add_cover(doc) -> None:
    def centered(text: str, size: float, color: str, bold: bool = False, before: float = 0, after: float = 0, font: str = HEAD_FONT) -> object:
        p = doc.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p.paragraph_format.space_before = Pt(before)
        p.paragraph_format.space_after = Pt(after)
        r = p.add_run(text)
        run_font(r, font, font, size, bold, color)
        return p

    centered("MEDFLOW INSIGHT  ·  CLINICAL ANALYTICS", 10.5, TEAL, True, before=40, after=10)
    rule = centered(" ", 4, TEAL, before=0, after=0)
    bottom_rule(rule, TEAL, 22)
    centered("大数据综合实训报告", 31, NAVY, True, before=46, after=10)
    centered("题号 04 · 基于医疗大数据的临床分析系统", 17, TEAL_DARK, True, before=0, after=8)
    centered("MEDFLOW INSIGHT  v1.0.0", 11.5, MUTED, True, before=0, after=34)

    # Info table without borders.
    table = doc.add_table(rows=0, cols=2)
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    table.autofit = False
    info = [
        ("学　　院", "信息工程"),
        ("专　　业", "数据科学与大数据技术"),
        ("班　　级", "23数据科学与大数据技术1班"),
        ("学生姓名", "____________________（请本人填写）"),
        ("学　　号", "____________________"),
        ("指导教师", "____________________"),
        ("完成日期", "2026 年 12 月 27 日"),
    ]
    for k, v in info:
        cells = table.add_row().cells
        cells[0].width = Cm(4.0); cells[1].width = Cm(9.2)
        for c in cells:
            set_cell_margins(c, 70, 90, 70, 90)
            c.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
        p = cells[0].paragraphs[0]; p.alignment = WD_ALIGN_PARAGRAPH.RIGHT; p.style = doc.styles["MF Table"]
        r = p.add_run(k + "："); run_font(r, HEAD_FONT, HEAD_FONT, 11.2, True, SOFT)
        p = cells[1].paragraphs[0]; p.style = doc.styles["MF Table"]
        r = p.add_run(v); run_font(r, HEAD_FONT, HEAD_FONT, 11.2, k in ("学　　院", "专　　业", "班　　级", "完成日期"), NAVY if k in ("学　　院", "专　　业", "班　　级", "完成日期") else MUTED)
    # no borders explicitly
    tblPr = table._tbl.tblPr
    borders = OxmlElement("w:tblBorders")
    for edge in ("top", "left", "bottom", "right", "insideH", "insideV"):
        el = OxmlElement(f"w:{edge}"); el.set(qn("w:val"), "nil"); borders.append(el)
    tblPr.append(borders)

    centered("交付版本：v1.0.0（Git 标签 v1.0.0）  ·  运行时零第三方依赖  ·  完全离线可复现", 9.5, MUTED, before=46, after=4)
    p = centered("合成数据教学项目 · 不含任何真实患者信息 · 不得用于真实临床决策或流行病学推断", 9.2, AMBER, before=4, after=0)
    centered("报告由 AI 根据真实执行记录辅助起草；封面个人信息、本人解释与答辩表述须由学生本人核对确认。", 8.6, MUTED, before=18, after=0)


def add_toc(doc, pages: dict[str, str]) -> None:
    doc.add_paragraph("目  录", style="MF Heading 1")
    doc.add_paragraph().paragraph_format.space_after = Pt(0)
    for level, title in TOC_ENTRIES:
        p = doc.add_paragraph()
        pf = p.paragraph_format
        pf.tab_stops.add_tab_stop(Cm(16.55), WD_TAB_ALIGNMENT.RIGHT, WD_TAB_LEADER.DOTS)
        pf.space_before = Pt(5.2 if level == 0 else 0)
        pf.space_after = Pt(1.0)
        pf.line_spacing = 1.15
        pf.left_indent = Cm(0 if level == 0 else 0.72)
        r = p.add_run(title)
        run_font(r, HEAD_FONT, HEAD_FONT, 11.2 if level == 0 else 10.2, level == 0, NAVY if level == 0 else SOFT)
        r = p.add_run("\t" + str(pages.get(title, "··")))
        run_font(r, HEAD_FONT, HEAD_FONT, 10.2, level == 0, NAVY if level == 0 else SOFT)
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(16)
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r = p.add_run("原始任务书已按要求附于本报告首页；目录页码对应交付 PDF 的报告页序号（报告封面为第 1 页）。")
    run_font(r, HEAD_FONT, HEAD_FONT, 8.6, False, MUTED)


# ----------------------------------------------------------------------------- content: front matter + chapters 1-4
def add_abstract(w: ReportWriter) -> None:
    w.h1("摘要")
    def ap(text: str) -> None:
        p = w.p(text, size=10.1, after=3.2)
        p.paragraph_format.line_spacing = 1.42

    ap("本报告依据江西水利电力大学《实习（实训）任务书》题号 04“基于医疗大数据的临床分析系统”完成，核心验收是用合成记录展示科室就诊量。项目独立交付了可运行、可复核的单机离线分析系统 MedFlow Insight v1.0.0：以确定性合成器生成 12 个临床科室、365 天的门急诊记录，经流式清洗与隔离形成 SQLite 单文件数仓，再通过可审计 SQL 构建科室、月度、日、小时、年龄段、性别与医保等分析集市，并以自包含 HTML/SVG 呈现临床看板。")
    ap("系统仅使用 Python 3.11+ 标准库，运行时零第三方依赖。按设计注入重复、别名/空白、必填缺失、未知科室、非法日期时间、枚举错误、负费用/越界费用等缺陷；采用 E01–E07 硬规则、年龄/性别/医保软质量归“未知”、**先校验后按 visit_id 保留最早有效记录**。统一指标口径为：就诊量仅统计通过技术清洗、去重且 **status='已完成'** 的就诊；已取消、退号、未到诊保留于事实表用于审计，但不计入就诊量与费用。")
    ap("正式实测 seed=20251012、1,000,000 行：技术隔离 27,512 行（2.7512%），技术有效 972,488 行，业务排除 58,634 行，最终计入就诊量 **913,854 人次**；覆盖 12 个科室、365 个活跃日，日均 2,503.7 人次，次均费用 ¥322.44。科室就诊量第一为呼吸内科 107,239 人次（11.73%），心血管内科 96,989（10.61%）、儿科 93,762（10.26%）次之；峰值月 12 月 89,302 人次，谷值月 6 月 67,950 人次，峰谷差 +31.4%。合成数据呈现的冬春高位、夏季回落与部分科室季节峰值仅用于验证分析链路。")
    ap("质量与性能均由实测支撑：四条对账不变量全部成立，37 项自动化测试全部通过（含 37 行人工黄金夹具与独立重写 oracle 对 12,000 行样本的对账）。最终版生成耗时 4.8187 s、ETL 26.5962 s、端到端 32.0227 s，数仓 211.46 MB。引擎对比中 pandas 原型 5.416 s / 峰值 670.25 MB，SQLite 生产全流程 27.5622 s / 峰值 348.70 MB，两者结果逐项一致；基于离线零依赖、低内存与完整审计取舍，生产采用 SQLite。")
    ap("项目真实使用 DeepSeek Harness 工具型编码智能体与 deepseek-flash 大模型，比较“对话问答式”与“工具型智能体”两种协作方案，保留设计阶段 DR-01、实现/测试阶段 DR-02 两次决策记录。AI 预测 200 万行 ETL 为 52–57 s，首次复测实测 76.8183 s，仅命中 7/10；通过分阶段测量与 EXPLAIN 定位到集市聚合误走二级索引回表，显式 NOT INDEXED 后降至 55.9164 s（−27.21%），原预测仍如实记为失准。报告同时给出关键改动 diff、测试与本人解释稿，并显著声明所有数据为合成、不得用于真实临床或流行病学结论。")
    p = w.doc.add_paragraph()
    p.paragraph_format.space_before = Pt(10)
    p.paragraph_format.space_after = Pt(4)
    r = p.add_run("关键词：")
    run_font(r, HEAD_FONT, HEAD_FONT, 10.5, True, TEAL_DARK)
    r = p.add_run("医疗大数据；临床分析；科室就诊量；合成数据；SQLite；数据质量；离线看板；AI 协作")
    run_font(r, HEAD_FONT, HEAD_FONT, 10.5, False, INK)


def add_chapter1(w: ReportWriter) -> None:
    w.h1("第1章 需求分析与选题")
    w.h2("1.1 背景与题号选择")
    w.p("《实习（实训）任务书》要求独立交付一个可运行、可复核的大数据项目：学生负责定义问题、选择架构、编写和审查关键代码、验证结果，并能说明 AI 建议的适用条件与风险。任务书给出 7 个方向，其中题号 04 为“基于医疗大数据的临床分析系统”，可验收成果示例为“用合成记录展示科室就诊量”。本项目选择题号 04，聚焦医院运营分析中最基础也最容易口径失真的问题：**各科室实际完成了多少就诊量？结构、趋势与高峰怎样？原始数据哪些不可信、为什么？**")
    w.p("医疗数据天然敏感。任务书明确要求涉及个人或敏感信息时使用合成或获准且脱敏的数据。本项目不接入任何真实 HIS/EMR、不采集真实患者信息，全部记录由自研 MedFlow Synth v1 确定性合成；这既满足隐私要求，也使固定 seed 的哈希、缺陷计数与预期结果可复现，便于教师现场指定版本复跑与改条件测试。")
    w.p("选题没有停留在“画一张科室柱状图”。如果没有明确清洗与业务口径，直接 COUNT(*) 会把重复记录、取消号、退号、未到诊都算成服务量。系统因此同时交付：可审计的数据质量账本、可解释的就诊量口径、离线临床看板与完整工程证据，使“展示科室就诊量”这一验收目标具备可验证、可对账、可追溯的工程基础。")
    w.h2("1.2 用户、输入输出与边界")
    w.table(["模拟用户", "核心诉求", "系统对应输出"], [
        ["医院运营分析人员", "快速查看各科室完成就诊量、份额、月度趋势、季节峰值、时段与费用概况", "离线临床看板、科室/月度/热力/时段/年龄结构图、科室运营明细表"],
        ["数据治理人员", "脏数据被哪条规则隔离？各类拦截多少？清洗后口径能否对账？", "E01–E07 拒绝统计、软质量计数、quarantine_visit 原始记录、四条对账不变量"],
        ["课程指导教师", "在离线本机复跑指定版本，核对数据、代码、测试、AI 记录与报告", "一条命令重建、固定 seed/SHA-256、37 项测试、Git 历史、运行 JSON、完整报告"],
    ], [3.1, 6.5, 6.7], "用户角色、诉求与系统输出", font_size=8.6)
    w.p("**输入**：MedFlow Synth v1 生成的 12 列原始 CSV（默认 100 万行）及同名元数据 JSON（seed、行数、字节、SHA-256、注入分支统计）。**输出**：SQLite 数仓（事实表、隔离表、运行账本、9 个分析集市）、9 个 UTF-8-SIG 指标表、自包含 HTML 看板、质量与性能 JSON、测试记录、设计与过程文档、实训报告。")
    w.p("**边界与非目标**：不做真实诊断、处方、疾病预测或医院绩效排名；不把合成规律外推真实流行病学；不承诺分布式集群吞吐；SQLite 方案定位为单机、离线的教学级批处理分析系统。报告所有“呼吸内科第一、12 月高峰”等结论均限定于本项目合成数据。")
    w.h2("1.3 可检验需求与验收口径")
    w.table(["编号", "可检验需求", "验收/证据"], [
        ["REQ-F-01", "同 seed/rows 输出字节级一致；同 seed 哈希相同、异 seed 不同", "test_generator；1M SHA-256 bf202a78…f5cff"],
        ["REQ-F-02", "仅接受 12 规范科室，仅做空白清理与受限别名归一", "黄金样例、边界测试、19,648 行归一计数"],
        ["REQ-F-03", "E01–E07 按优先级隔离，保留源行号/原始记录/原因，不进事实表", "黄金样例 13 个拒绝行逐行断言"],
        ["REQ-F-04", "年龄/性别/医保异常为软质量，归未知且不丢记录", "G004/G005 夹具与 1M 实际账本"],
        ["REQ-F-05", "先校验后按 visit_id 保留最早有效记录；无效首行不占槽", "G033 第36/37行、G019 第20/35行、oracle 对账"],
        ["REQ-F-06", "就诊量只统计 status='已完成'；取消/退号/未到诊不进集市", "关键改动 2e06b2a、双口径对账与回归"],
        ["REQ-F-07", "12 行科室集市按量降序/名称升序稳定排名；总量=完成事实", "SQL 断言、独立 oracle、四方对账"],
        ["REQ-F-08", "月度/月×科/日/小时/年龄/性别/医保指标齐全且可对账", "端到端测试与正式 CSV 行数"],
        ["REQ-F-09", "SQLite 表齐全、9 个 CSV UTF-8-SIG 可分享", "test_csv_exports、正式 artifacts/tables"],
        ["REQ-F-10", "单 HTML 自包含，无外链/脚本/CDN；核心展示科室量", "HTML 扫描、真实 Chrome 多张截图"],
        ["REQ-F-11", "CLI generate/etl/dashboard/all；幂等重建、原子发布", "CLI 测试、idempotent 字节比较"],
        ["REQ-NFR-01", "运行时仅 CPython 标准库，完全离线可跑", "无 venv 系统解释器实跑；requirements 空依赖"],
        ["REQ-NFR-02", "100 万行分钟级完成，性能/质量可量化", "all 32.0227 s；run_metrics.json、CSV/JSON 证据"],
        ["REQ-NFR-03", "raw=clean+rejected；clean=completed+excluded；Σ原因=rejected；Σ科室=completed", "管线强校验 + 测试 + 看板拒绝渲染"],
    ], [2.1, 7.0, 7.2], "可检验功能与非功能需求追踪", font_size=8.2)
    w.callout("验收口径（全项目唯一）", "计入科室就诊量 = 通过硬规则 E01–E06、按 visit_id 保留最早有效记录，且 status='已完成' 的就诊数。已取消、退号、未到诊属于合法业务状态，保留在事实表用于审计但不计入就诊量与费用；年龄、性别、医保异常归入“未知”，不降低科室就诊量完整性。所有集市、CSV、看板与报告引用同一口径，并由独立 oracle 核对。")


def add_chapter2(w: ReportWriter) -> None:
    w.h1("第2章 总体设计")
    w.h2("2.1 设计原则与总体架构")
    w.p("系统遵循五项原则：**口径唯一**（规则常量集中在 constants.py，所有集市统一 WHERE is_completed=1）；**可复现**（固定 seed、版本化生成器、输入 SHA-256、重跑幂等）；**可审计**（隔离原始记录、软质量计数、运行账本、四条不变量）；**离线自包含**（零第三方运行时依赖、单 HTML 无外链）；**实测驱动**（性能、质量、AI 建议均以运行数据校验，保留失败证据）。")
    w.p("总体采用分层批处理架构。数据自上而下单向流动，展示层只读预聚合集市，不自行定义业务口径；清洗层不依赖数据库或看板；证据层记录每次运行。")
    w.table(["层级", "核心模块/产物", "主要职责"], [
        ["合成层", "medflow/generator.py → visits_raw.csv + meta", "按科室画像、月度季节、星期/总体效应、年龄/费用/状态分布生成合成记录；注入 19 类可数缺陷；输出 SHA-256/元数据"],
        ["清洗层", "VisitCleaner（cleaning.py）", "逐行 E01–E07 硬规则、受限科室归一、Decimal 费用转整数分、软质量归未知、先校验后去重保留最早"],
        ["存储层", "SQLite：fact_visit / quarantine_visit / etl_run", "事实表保存技术有效全集（含未完成状态）；隔离表保存原始行与原因；账本保存版本/输入哈希/计数/耗时；原子替换发布"],
        ["集市层", "sql/marts.sql → mart_*", "以声明式 CTE、窗口函数、分组聚合生成科室/KPI/月/日/小时/年龄/性别/医保集市；强制顺序扫描优化"],
        ["展示与导出层", "dashboard.py + analytics.py", "内联 CSS/手写 SVG 自包含看板；UTF-8-SIG CSV 金额分转元仅展示；不访问外网"],
        ["证据层", "artifacts/evidence/*.json、docs/evidence、Git", "阶段耗时、吞吐、表行数、质量账本、基准/复测、测试原始输出、截图、决策记录与版本历史"],
    ], [2.3, 4.6, 9.4], "分层架构与模块职责", font_size=8.4)
    w.p("数据主链路为：`MedFlow Synth v1 → 原始 CSV → 流式清洗/隔离 → SQLite 事实与账本 → 9 个分析集市 → CSV/离线看板与证据`。该结构使“合成—清洗—聚合—展示”各层可独立测试与替换：例如未来若数据达到亿级，可用 DuckDB/Spark 替换存储与聚合引擎，而清洗规则、指标定义、独立 oracle 与对账契约保持。")
    w.h2("2.2 技术选型与算法取舍")
    w.p("选型首先受真实环境约束：本机访问 PyPI 三个镜像均不可达，`ensurepip` 在沙箱临时目录清理时报 WinError 5，未预装 DuckDB/pytest/matplotlib；已预装 CPython 3.13.1、SQLite 3.45.3、pandas 3.0.3、numpy 2.5.0。项目没有绕过约束安装来路不明包，而是把“零第三方运行时依赖、完全离线”上升为架构要求。")
    w.table(["候选方案", "优点", "风险/代价", "结论"], [
        ["DuckDB 列式 OLAP", "向量化分析性能好、SQL 生态现代", "本机不可得且无法离线安装；交付引入不可复现依赖", "不采用，列为未来可选加速引擎"],
        ["pandas 全内存向量化", "短小、C 级向量化快；实测原型 5.416 s", "需第三方包；峰值 670.25 MB 约为 SQLite 1.92 倍；逐行审计/完整落库导出需另写", "仅作对比原型，不进生产运行时"],
        ["标准库流式 + SQLite", "零依赖离线、单文件、事务/索引/SQL/窗口函数；实测峰值 348.70 MB、全流程 27.5622 s", "Python 行级清洗较慢、写入并发弱；需注意查询计划", "**采用为主路径**，适用于单机教学规模"],
        ["Spark/Hadoop 分布式", "大数据生态标准、可横向扩展", "课程机无集群，部署运维重，与 100 万行规模不匹配", "不采用；报告明确非分布式/实时系统"],
    ], [3.0, 4.2, 5.7, 3.4], "分析引擎与处理架构选型", font_size=8.4)
    w.p("算法取舍：① **批处理而非实时**：固定观察窗的运营复盘可重跑、易对账，分钟级延迟可接受；② **先技术校验再业务排除**：取消/退号不是“脏格式”，否则技术拒绝率会被业务口径污染；③ **去重保留最早有效记录**：确定性、可解释，且无效首行不占槽；④ **金额整数分 + Decimal**：避免浮点累计误差；⑤ **预聚合集市 + 确定性 SVG**：看板无需运行时计算、前端框架、CDN 或服务。")
    w.h2("2.3 数据规模、部署与风险")
    w.p("观察窗 2025-01-01 至 2025-12-31 共 365 天；12 个临床科室；三类就诊（门诊/急诊/互联网复诊）、四种状态（已完成/已取消/退号/未到诊）。默认原始 1,000,000 行约 98.4 MB，实测干净事实 972,488 行、已完成 913,854 行，SQLite 数仓 211.46 MB。部署仅需 CPython ≥3.11，Windows/Linux/macOS 单机均可，无需管理员、联网或数据库服务；默认目录 data/raw、build、artifacts 与 docs 职责清晰。")
    w.table(["风险", "可能影响", "设计应对与实测"], [
        ["外网不可用/依赖装不上", "项目无法复现", "运行时零第三方依赖；实际遇阻后改道；系统解释器直接实跑"],
        ["脏数据或规则顺序错误", "就诊量被污染", "黄金样例逐行预期、独立 oracle、四条不变量、规则优先级文档化"],
        ["取消/退号被算成服务量", "高估运营成果约 6.42%", "关键改动仅已完成计数，双口径对账与回归测试，账本单列业务排除"],
        ["性能随规模超线性", "大样本复跑超时", "预登记预测→实测→EXPLAIN→NOT INDEXED→复测；2M ETL −27.21%，失败证据保留"],
        ["AI 幻觉/过度自信/报告失真", "代码或证据不可信", "所有数字来自真实运行 JSON/CSV/数据库/提交；保留失准记录；不伪造 GitHub/聊天截图"],
        ["真实医疗隐私与伦理", "泄露或误用", "100% 合成、假标识、无姓名证件；显著声明不得临床决策或外推真实流行病学"],
    ], [3.5, 4.2, 8.6], "主要风险与应对", font_size=8.4)


def add_chapter3(w: ReportWriter) -> None:
    w.h1("第3章 详细设计")
    w.h2("3.1 合成数据生成模型")
    w.p("MedFlow Synth v1 使用 `random.Random(seed)`；默认 seed=20251012、rows=1,000,000。每行生成 visit_id（V+9位行号）、patient_id（P+8位随机十六进制假标识，不对应任何自然人）、就诊日期/时间、科室、类型、状态、年龄、性别、医保类型、合成诊断编码与费用。时间为先按累积权重抽样；输出后重新读取文件计算 SHA-256 写入元数据。")
    w.bullet("**日期分布**：每天权重 = 星期因子（周一1.12、周二1.08、周三1.04、周四1.00、周五0.96、周六0.58、周日0.48）× 总体月份因子（1月1.08 … 6月0.91、7月0.92 … 12月1.12），365 天累积权重二分抽样。")
    w.bullet("**科室分布**：12 个科室配置基础权重（合计1.000）、年龄均值/标准差/上下限、次均费用均值/标准差、女性比例、合成诊断编码列表与月度季节因子。先算“基础权重 × 当月季节因子”再归一；如呼吸内科1月1.42/7月0.72，儿科12月1.32/7月0.78，皮肤科7月1.34/1月0.86。全年实测份额因此不等于基础权重。")
    w.bullet("**状态与类型**：已完成94.0%、已取消2.5%、退号2.0%、未到诊1.5%；门诊88%、急诊8%、互联网复诊4%。未完成记录原始费用0。已完成费用 = max(20, Gauss(均值,标准差)) × 类型因子（门诊1.0、急诊1.30、互联网复诊0.55），保留两位小数。")
    w.bullet("**人口学与时段**：年龄高斯取整后按科室上下限截断；门诊时段上午双峰（8–10点），急诊24小时均匀，互联网复诊8–21点。费用、年龄、季节等均为教学参数，不是真实医院统计或流行病学模型。")
    w.table(["缺陷类别", "注入概率", "预期清洗处理"], [
        ["整行重复（复制上一条有效原始记录）", "1.00%", "E07 保留最早有效；正式运行实际隔离 10,046"],
        ["科室首尾/内部空白、全角空格", "1.20%", "去所有 Unicode 空白后有效；计入科室归一 11,797"],
        ["科室受限同义别名（如心内科→心血管内科）", "0.80%", "别名表白名单归一后有效；7,851"],
        ["必填字段随机缺失（8列之一）", "0.60%", "E01；与缺失费用分支合计对应实际 E01=6,720"],
        ["未知科室（待分配/测试科室/其他）", "0.20%", "E02；实际 1,989"],
        ["非法日历日期 / 日期超出观察窗", "0.35% / 0.10%", "E03；实际合计 4,378"],
        ["时间非法 / 就诊类型或状态枚举非法", "0.08% / 各0.10%", "E04 实际816；E05 实际2,020"],
        ["负费用/缺失费用/越界费用（>10万）", "0.12% / 0.08% / 0.04%", "缺失费用按优先级 E01；负/越界 E06 实际合计1,543"],
        ["年龄缺失或非法 / 性别缺失或非法 / 医保缺失或非法", "0.60%/0.30%；0.40%/0.10%；0.40%/0.20%", "软质量：不丢弃记录，归“未知”，ETL 账本单列；诊断异常同理归“未分类”"],
    ], [6.0, 3.0, 7.3], "MedFlow Synth v1 缺陷注入设计与实际去向", font_size=8.3)
    w.p("说明：注入分支计数来自生成器元数据，最终质量统计以 ETL 账本为准。因规则优先级与数值语义，个别分支不会一一等于最终拒绝数，例如缺失费用按 E01 处理；负费用分支作用于零费用记录时产生 `-0.00`，数值等于0被接受，故实际 E06=1,543 小于“负/越界”分支合计1,595。该差异在报告中如实披露而非隐去。")
    w.h2("3.2 字段、清洗规则与隔离设计")
    w.table(["原始列", "含义/示例", "清洗与去向"], [
        ["visit_id", "就诊号 V000000001", "trim+大写；业务唯一键；有效记录重复 E07"],
        ["patient_id", "合成假标识 PA3B1799D", "trim+大写，非空；不包含姓名/证件/联系方式"],
        ["department", "心血管内科 / 心内科 / 带空白", "去全部 Unicode 空白→12规范名或别名表；否则 E02"],
        ["visit_date", "2025-02-07", "严格 YYYY-MM-DD 真实日历日；仅接受 2025-01-01…2025-12-31"],
        ["visit_time", "08:14", "HH:MM[:SS] 合法范围；归一 HH:MM:SS"],
        ["visit_type", "门诊", "仅 {门诊,急诊,互联网复诊}"],
        ["status", "已完成", "仅 {已完成,已取消,退号,未到诊}；is_completed 仅“已完成”置1"],
        ["age", "52", "整数 0–120；缺失/非法→NULL、年龄未知；组：0–14、15–34、35–59、≥60"],
        ["gender", "男/女", "其他/空→未知（软质量计数）"],
        ["insurance_type", "城镇职工", "{城镇职工,城乡居民,自费,商业保险}；其他/空→未知"],
        ["diagnosis_code", "I10", "trim+大写；空/超长/非法字符→未分类（软回退）"],
        ["fee", "470.80", "有限 Decimal，[0,100000]元；×100 ROUND_HALF_UP 转整数分；否则 E01/E06"],
    ], [2.6, 4.1, 9.6], "原始字段字典与清洗去向", font_size=8.3)
    w.table(["优先级", "码", "硬规则条件", "处理与原因示例"], [
        ["1", "E01", "列数≠12；或必填 [visit_id,patient_id,department,visit_date,visit_time,visit_type,status,fee] 任一为空/纯空白", "隔离；`缺失必填字段: fee`（缺失费用在此命中）"],
        ["2", "E02", "科室去Unicode空白后不在12规范名且不在受限别名表", "隔离；`科室无法映射: '待分配'`；不做模糊/ML猜测"],
        ["3", "E03", "日期不匹配 YYYY-MM-DD、非真实日历日、或不在2025观察窗", "隔离；2月30日、2024-12-31、2026-01-01等"],
        ["4", "E04", "时间不匹配 HH:MM[:SS] 或时>23/分>59/秒>59", "隔离；25:10、08:75、8点30等"],
        ["5", "E05", "visit_type 不在3枚举或 status 不在4枚举", "隔离；如 visit_type=住院、status=已归档"],
        ["6", "E06", "fee 非有限十进制数、<0 或 >100000元", "隔离；abc/NaN/Infinity、-12.50、100000.01等"],
        ["7", "E07", "已通过E01–E06的记录，其规范化 visit_id 已出现过", "隔离并记录首次有效行号；`重复就诊号 V…，首次有效记录位于第 N 行`"],
    ], [1.1, 1.1, 6.7, 7.5], "硬规则优先级、拒绝码与处理", font_size=8.25)
    w.p("**先校验后占槽**是去重设计关键：E01–E06 失败行不写入首次有效表。若同一 visit_id 先出现一条缺费用等无效行、后出现有效行，后者应被接受；若最早有效记录是“已取消”，后续同 ID 的“已完成”仍属 E07，不能覆盖前者。隔离表保存 `source_row, visit_id_raw, reject_code, reject_detail, raw_record`，原始12列以 JSON 数组保存，可逐条回溯。软质量字段不丢记录，但 `etl_run` 单独记录缺失/非法行数（正式运行见5.4）。")
    w.h2("3.3 数仓表与指标口径")
    w.table(["表/集市", "粒度与主要列", "构建算法/口径"], [
        ["fact_visit", "技术有效记录全集；is_completed标记未完成状态", "主键visit_id、source_row唯一、fee_cents≥0、is_completed∈{0,1}；未完成记录保留用于审计"],
        ["quarantine_visit / etl_run", "隔离行与单行运行账本", "源行号、拒绝码/原因/原始JSON；输入哈希/字节/seed/生成器版本/各项计数/耗时"],
        ["mart_kpis", "单行：总就诊量、科室数、活跃日、日均、收入、次均、最高科室/峰值月", "CTE + 标量子查询；仅 is_completed=1"],
        ["mart_department_visits", "12行：排名、科室、量、份额%、总费用分、次均费用分、峰值月/量", "GROUP BY department；ROW_NUMBER 排名；PARTITION BY department 取月峰值"],
        ["mart_monthly_visits / mart_monthly_department", "12个月；月×科室144格", "substr(visit_date,1,7)；窗口 SUM(COUNT(*)) 求份额；服务趋势与热力图"],
        ["mart_daily_visits / mart_hourly_visits", "365天；0–23小时（导出补齐零值）", "按日期；CAST(substr(visit_time,1,2)) 小时；份额与活跃日均量"],
        ["mart_age_groups / mart_gender_visits / mart_insurance_visits", "5年龄段（含未知）；性别；医保含次均费用", "WITH groups LEFT JOIN observed 保证空组显示；GROUP BY + 窗口份额"],
        ["etl_reject_stats", "E01–E07 拒绝计数", "GROUP BY reject_code；导出补齐零计数规则、份额按原始行"],
    ], [4.4, 5.8, 6.2], "SQLite 事实/审计表与分析集市设计", font_size=8.2)
    w.p("**指标口径**：份额% = 组量 ÷ 总完成量 ×100，保留两位；日均 = 总就诊量 ÷ 有记录天数；次均费用 = 完成就诊费用总分 ÷ 完成量（分取整）；总收入仅汇总完成就诊。金额一律整数分入库，在 CSV 导出时格式化为两位小数元，不在计算链路使用浮点元。年龄分组左闭右开：14岁属少年儿童、15岁青年、35岁中年、60岁老年；120岁有效，121岁及以上归未知。")
    w.h2("3.4 离线看板设计")
    w.p("看板由 Python 仅读取 SQLite 集市确定性生成单个 HTML：CSS 内联、图形为服务端生成内联 SVG，无 JavaScript/CDN/网络字体/外部图片；任何离线电脑双击即可打开。所有动态文本经 HTML 转义，数值只由查询结果格式化。信息层级从决策到证据：深海军蓝页头（观察窗/口径/seed/构建时间）→ 5 个 KPI 卡片 → 科室就诊量排行（核心验收）与月度趋势 → 科室×月份热力图 → 全天节律与年龄结构 → 数据治理账本 → 科室运营明细 → 口径与合成数据声明页脚。")
    w.bullet("**视觉编码**：青绿主数据色、琥珀强调质量损失；排名条形长度线性映射就诊量；月度折线/面积标数值，峰值点琥珀色；热力图按单科—月份频数全局归一，浅底深字/深底白字保证对比；所有图形同时标注文本数值，颜色不是唯一信息通道。")
    w.bullet("**数据治理账本**：直接展示原始→有效→完成三阶段、技术隔离/业务排除两个损失分支、7条硬规则拦截横条、软质量归一计数、四条对账勾；数字来自 `etl_run` 与拒绝表，不硬编码。看板在渲染前重新核对不变量，失败即拒绝生成。")
    w.h2("3.5 复杂度与异常处理")
    w.p("生成每行 O(log365 + log24) 二分抽样与 O(1) 计算、顺序 I/O，空间 O(1)。清洗每行 O(1) 判定；去重字典保存唯一有效 visit_id→首次行号 O(U) 内存（百万级约百 MB 内），批次缓冲 O(B=10,000)，不把原始全表载入内存。SQLite `executemany` 摊薄语句开销，索引在批量写入后建立，减少边插边维护。")
    w.p("**查询计划取舍**：集市为一次性全表聚合，但二级索引只覆盖 department/is_completed 或 visit_date/is_completed，不含 SUM/AVG 所需 fee_cents 等列。最初 SQLite 为按科室/日聚合选择 `SCAN fact_visit USING INDEX …` 并逐行回表，2M 时索引与集市阶段增长到 1M 的 4.293 倍。最终 marts.sql 所有 `FROM fact_visit` 聚合显式 `NOT INDEXED` 强制顺序扫描，索引留给过滤型查询；2M ETL 降至 −27.21%，口径/结果不变，代价是 1M 时该阶段略慢约 2.5%。该实测驱动修改在第6章详述。")
    w.p("**异常处理**：输入缺失/为空/表头不符给出中文定位并非零退出；SQLite 先写 `.building` 临时库，成功后 `os.replace` 原子发布，异常不覆盖旧可用数仓；四条对账任一失败立即抛错；看板遇不变量失败拒绝渲染；CLI 统一 `[错误] 类型: 原因`；数据异常写入隔离表而不静默吞掉。")


def add_chapter4(w: ReportWriter) -> None:
    w.h1("第4章 系统实现与版本管理")
    w.h2("4.1 模块实现与命令行")
    w.table(["模块", "实现要点"], [
        ["constants.py", "科室画像、别名白名单、枚举、拒绝码/标签、年龄组、字段头：口径唯一来源"],
        ["generator.py", "RNG 固定种子；累积权重二分；缺陷注入分支；流式写 CSV；SHA-256 元数据"],
        ["cleaning.py", "NamedTuple CleanedVisit/CleanOutcome；E01–E07；Decimal 分；软质量 flags；VisitCleaner 有状态去重"],
        ["pipeline.py", "临时库 PRAGMA、分批 executemany、延迟索引、执行 marts.sql、质量字典、原子发布、run_metrics"],
        ["analytics.py / sql/marts.sql", "预聚合 CTE/窗口函数；金额展示转换；UTF-8-SIG CSV；补齐小时零值与空年龄组"],
        ["dashboard.py / assets/dashboard.css", "只读数仓；SVG 折线平滑/条形/热力/小时柱；HTML 转义；不变量守卫；无外链"],
        ["cli.py / __main__.py", "argparse 子命令；UTF-8 输出；证据补充 generation/pipeline/all/dashboard；退出码规范"],
        ["experiments/", "benchmark_engines.py 独立子进程对比；scaling_retest.py 预登记复测与命中检查"],
        ["tests/", "unittest 37项；黄金夹具、独立 oracle、端到端、CLI、看板；项目内临时目录"],
    ], [4.4, 12.0], "生产模块与实现要点", font_size=8.4)
    w.table(["子命令", "典型用法", "作用"], [
        ["generate", "`python -m medflow generate --rows 1000000 --seed 20251012 --out data/raw/visits_raw.csv`", "生成原始 CSV+meta；打印耗时/大小/SHA"],
        ["etl", "`python -m medflow etl --input data/raw/visits_raw.csv --db build/medflow.sqlite3 --artifacts artifacts`", "清洗/隔离/数仓/集市/CSV/质量与运行证据"],
        ["dashboard", "`python -m medflow dashboard --db build/medflow.sqlite3 --out artifacts/dashboard/index.html`", "从数仓生成自包含离线看板"],
        ["all", "`python -m medflow all`", "一键 generate→etl→dashboard，写端到端指标；默认约32秒"],
    ], [2.1, 8.4, 5.9], "命令行接口", font_size=8.1)
    w.p("正式复跑（最终优化版）终端输出如下，完整度量在 `artifacts/evidence/run_metrics.json`：")
    w.code_block("""[生成] medflow-synth-v1 · seed=20251012 · rows=1,000,000 → data\\raw\\visits_raw.csv
[生成] 耗时 4.819s | 大小 98,405,737 字节 | SHA-256 bf202a781d8b8c6604edfdd7b8e6699ff713d062db0af85708490a59e32f5cff
[ETL] 原始记录 1,000,000 | 技术拒绝 27,512 (2.75%) | 有效 972,488
[ETL] 已完成就诊 913,854 | 业务排除(取消/退号/未到诊) 58,634 | 科室 12
[ETL] 总耗时 26.596s | 原始吞吐 37,599 行/s | 数仓 211.46 MB
[看板] 已生成 artifacts\\dashboard\\index.html（104,032 字节，含 12 个科室 × 12 个月）
[完成] 生成 4.819s + 管线 26.596s；端到端 32.023s""", size=7.9)
    w.h2("4.2 关键改动：差异、测试与解释")
    w.p("关键改动位于提交 `2e06b2a`（标签 `m3-core`），相对初版基线 `61cf90c`（`m3-baseline`）共 9 个文件变更、840 行新增、2 行删除；生产逻辑实质只有 `medflow/cleaning.py` 一处语义开关，其余主要是把口径固化为可执行测试的黄金样例、独立 oracle 与回归。")
    w.code_block("""diff --git a/medflow/cleaning.py b/medflow/cleaning.py
@@ class VisitCleaner.clean() 构造 CleanedVisit
             diagnosis_code=diagnosis_code,
             fee_cents=fee_cents,
             source_row=source_row,
-            # 初版口径：通过硬规则的记录都作为可计数就诊（尚未区分业务完成状态）。
-            is_completed=1,
+            is_completed=1 if status == COMPLETED_STATUS else 0,
         )""", size=8.0)
    w.table(["口径", "技术有效 clean", "计入就诊量", "说明"], [
        ["初版 61cf90c", "972,488", "972,488", "所有技术有效记录，包含已取消/退号/未到诊；日均/费用/各科室量均高估"],
        ["关键改动 2e06b2a（最终）", "972,488", "913,854", "仅已完成；业务排除58,634（已取消24,419、退号19,567、未到诊14,648）"],
        ["影响", "不变", "−58,634", "初版相对正确完成量高估约 +6.42%（58,634/913,854）；费用与日均随之虚高"],
    ], [4.1, 2.7, 2.7, 6.9], "关键改动前后口径对比（正式 100 万行）", font_size=8.4, right_cols={1, 2})
    w.p("**为什么是一处关键改动**：`fact_visit.is_completed` 是全部集市 SQL 的统一过滤列，置1会把合法但未完成的业务状态当作实际服务量；把它改为按 status 判定，使所有科室、月度、时段、年龄、费用指标同源修正。未完成记录不被删除，而是以 is_completed=0 保留供审计；ETL 账本将技术隔离 27,512 与业务排除 58,634 分开报告，避免把合法业务状态误读为脏数据。选择在入库标记而不是每个报表分别加过滤，防止某张图表口径分叉。")
    w.p("**测试证据**：`docs/evidence/test_record.txt` 记录 37/37 通过。关键新增用例包括：手工黄金样例期望 12 科室完成量（clean24/completed20/excluded4/fee625,550分）；G019 最早有效为已取消，后同 ID 已完成仍 E07；G033 先无效（E01）不占槽、后有效被接受；独立 oracle 在 12,000 行 seed=909 与生产 SQLite 全量计数一致。")
    w.callout("供本人复核的答辩解释稿（提交前须本人理解确认）", "“我负责的关键改动是就诊量口径修正。初版把通过技术清洗的记录都计入服务量，取消、退号、未到诊也会被算成完成就诊。我在 VisitCleaner.clean 构造 CleanedVisit 时，把 is_completed 从恒为1改为仅当 status 等于‘已完成’才置1。技术有效性仍由 E01–E06 判断，重复 E07 保留最早有效记录；未完成记录保留在 fact_visit，只是所有集市 WHERE is_completed=1 不再统计它们。对账上 raw=clean+rejected 不变，clean=completed+excluded 中 excluded 从0变为58,634。手工黄金样例、独立 oracle 与全量实跑验证正确值913,854而非972,488，避免高估约6.42%。”", fill="EEF6FC", accent="3B82F6", title_color="1D5F9E")
    w.h2("4.3 Git 版本历史")
    w.p("项目以 Git 管理全部源码、SQL、测试、文档与证据；`docs/reference` 中的原任务书仅作参考副本。提交作者使用本机仓库局部配置 mine，时间戳为 2026-12-27 实际系统时间，未回填为任务书 10 月计划窗口。以下为关键提交及标签（后续文档/发布提交可继续以 `git log --decorate --oneline --all` 复核）：")
    w.table(["提交", "实际时间", "说明", "标签/意义"], [
        ["b6440f2", "19:01:31", "chore: 初始化仓库与立项基线", "m1-kickoff"],
        ["24dd89e", "19:04:06", "docs: 完成总体设计与详细设计（M2）", "m2-design"],
        ["47f5872", "19:10:58", "feat(data): MedFlow Synth v1 确定性合成器", "M3 起点"],
        ["61cf90c", "19:11:04", "feat: 流式清洗/SQLite 数仓/集市/看板初版", "m3-baseline（关键改动前）"],
        ["2e06b2a", "19:11:07", "fix: 关键改动仅已完成计数 + 840行回归", "m3-core"],
        ["af9b382", "19:27:24", "perf: 集市 NOT INDEXED 优化 + 对比/复测实验", "最终代码优化"],
        ["v1.0.0", "发布提交", "文档、报告、证据与发布核对", "最终交付标签"],
    ], [2.1, 2.2, 7.3, 4.8], "Git 提交与里程碑标签", font_size=8.4)
    w.figure("08_git_version_history.png", "真实 Git 历史与关键改动证据页（由 git log/git show 渲染；截图时点为优化提交后、文档发布提交前）", 16.0)
    w.h2("4.4 本地等效任务与进度管理")
    w.p("任务书允许校内平台或本地离线方案、无需购买服务或公开仓库。本次未使用真实 GitHub，而采用 Git + 仓库内结构化 Issue/Milestone 台账作为等效工具：`project-management/board.json` 机器可读，`BOARD.md` 与 `docs/05-进度与里程碑.md` 人读，覆盖 14 项任务与 M1–M4。看板页由真实台账与 Git 实时渲染。需如实说明：任务书计划窗口为 10 月 12–23 日，本机系统日期为 2026-12-27，项目在该晚集中实施，Git 时间真实，未伪造分散 10 天的过程。")
    w.figure("07_project_board.png", "项目进度与里程碑证据页（真实 board.json 渲染：4/4 里程碑、14/14 Issues Done）", 15.6)


# ----------------------------------------------------------------------------- content: chapters 5-8, references, appendices
def add_chapter5(w: ReportWriter) -> None:
    w.h1("第5章 运行结果与实测分析")
    w.h2("5.1 正式运行结果总览")
    w.p("在最终代码（含查询计划优化 `af9b382`）上执行 `python -m medflow all`，输入固定 seed=20251012、1,000,000 行。生成阶段耗时 4.8187 s，写出 98,405,737 字节原始 CSV，吞吐 207,526.1 行/s，SHA-256 为 `bf202a781d8b8c6604edfdd7b8e6699ff713d062db0af85708490a59e32f5cff`。ETL 阶段 26.5962 s，端到端 32.0227 s；数据库 211,460,096 字节（211.46 MB）；离线看板 104,032 字节。下表为直接从 SQLite 集市读取的关键指标。")
    w.table(["指标", "实测值", "口径/说明"], [
        ["原始合成记录", "1,000,000 行", "12列、365天、12科室；同seed字节可复现"],
        ["技术隔离 / 拒绝率", "27,512 行 / 2.7512%", "E01–E07 硬规则按优先级隔离，保留原始JSON"],
        ["技术有效 clean", "972,488 行 / 97.2488%", "通过E01–E06且首次出现的有效记录"],
        ["业务排除", "58,634 行", "已取消24,419、退号19,567、未到诊14,648；仍保留在事实表"],
        ["完成就诊量（核心）", "913,854 人次", "status='已完成'且is_completed=1；占原始91.3854%、占有效93.9707%"],
        ["覆盖科室 / 活跃日", "12 个 / 365 天", "全部规范科室均有完成记录"],
        ["日均就诊量", "2,503.7 人次/日", "913,854 ÷ 365"],
        ["费用", "总收入 ¥294,658,543.51；次均 ¥322.44", "合成费用，整数分汇总；仅完成就诊"],
        ["最高科室", "呼吸内科 107,239（11.73%）", "TOP3 合计份额 32.60%"],
        ["峰值月 / 谷值月", "12月89,302 / 6月67,950", "峰谷差 +31.4%；Q4最高245,663"],
        ["测试", "37 / 37 通过，1.886 s", "最终记录见 docs/evidence/test_record.txt"],
    ], [3.5, 5.6, 7.3], "正式 100 万行运行关键指标（最终版）", font_size=8.5)
    w.p("关键观察：原始到计入就诊量之间有三重可解释的“漏斗”：技术规则剔除非法格式/重复，业务口径剔除合法但未实际完成的预约/退号/爽约，软质量只归入未知不丢量。科室完成量、月度合计、年龄合计等从多个独立方向复核均等于 913,854，说明各集市并非各自为政。")
    w.figure("02_dashboard_kpi_core.png", "最终离线看板核心视图：KPI、科室就诊量排行、月度趋势（2026-12-27 19:22:00 正式运行实截）", 16.2)
    w.h2("5.2 科室就诊量与季节趋势")
    w.p("“用合成记录展示科室就诊量”是题号04的验收示例，也是看板第一视觉重点。12个科室按完成量降序、并列按名称码位升序稳定排列。呼吸内科以 107,239 人次居首，心血管内科 96,989、儿科 93,762 紧随其后；耳鼻喉科 54,686 人次最少。该排序来自合成器基础权重与季节因子的共同作用，不能解读为真实医院专科实力。")
    w.table(["排名", "科室", "完成就诊量", "份额", "次均费用", "峰值月 / 峰值量"], [
        ["1", "呼吸内科", "107,239", "11.73%", "¥266.31", "12月 / 12,822"],
        ["2", "心血管内科", "96,989", "10.61%", "¥382.28", "12月 / 10,325"],
        ["3", "儿科", "93,762", "10.26%", "¥186.14", "12月 / 10,693"],
        ["4", "消化内科", "85,532", "9.36%", "¥317.22", "12月 / 7,708"],
        ["5", "骨科", "76,934", "8.42%", "¥522.75", "12月 / 7,966"],
        ["6", "妇产科", "71,762", "7.85%", "¥367.33", "12月 / 6,467"],
        ["7", "神经内科", "71,667", "7.84%", "¥357.17", "12月 / 6,394"],
        ["8", "内分泌科", "67,170", "7.35%", "¥236.50", "12月 / 6,109"],
        ["9", "皮肤科", "65,192", "7.13%", "¥165.95", "7月 / 7,128"],
        ["10", "普通外科", "62,869", "6.88%", "¥642.76", "12月 / 5,609"],
        ["11", "眼科", "60,052", "6.57%", "¥225.99", "7月 / 6,160"],
        ["12", "耳鼻喉科", "54,686", "5.98%", "¥211.70", "12月 / 5,759"],
        ["合计", "12个科室", "913,854", "100.00%", "¥322.44", "全年峰值 12月 / 89,302"],
    ], [1.35, 3.0, 2.75, 1.85, 2.5, 4.35], "各科室完成就诊量、份额、次均费用与季节峰值（合成数据）", font_size=8.5, right_cols={2, 3, 4}, center_cols={0}, row_colors={len(list(range(12))): "E8F6F3"})
    w.p("月度趋势显示：1月85,230（9.33%）为次高，2月71,506后3–5月约7.3–7.6万，6月降至全年最低67,950（7.44%），7–9月回升至7.2–7.5万，10–11月约7.7–7.9万，12月升至全年最高89,302（9.77%）。季度合计 Q1 232,612、Q2 215,643、Q3 219,936、Q4 245,663，Q4最高；最高月比最低月多31.4%。呼吸内科、儿科、心血管等峰值在12月，皮肤科与眼科峰值在7月，热力图可逐科室定位。")
    w.figure("03_dashboard_heatmap.png", "科室 × 月份就诊量热力图：每格为该科室当月完成就诊人次，颜色越深量越高", 16.2)
    w.p("解释边界：这些季节形态是生成器显式设置的季节因子与总体月份因子的结果，用于检验系统能否从数据中发现并展示结构，不是对真实呼吸道疾病、儿童就诊或皮肤病流行的预测。")
    w.h2("5.3 时段节律、人群结构与费用")
    w.p("完成就诊按小时分布呈明显门诊节律：09:00–10:00 为峰值 182,334 人次（占19.95%），10–11时150,435（16.46%），08–09时133,949（14.66%），11–12时85,609（9.37%）；上午08–11时（含8、9、10、11四个小时段）合计占全天 60.44%。14时出现下午小高峰94,577（10.35%）。夜间仅少量急诊/互联网复诊记录，条形很矮但非缺失。")
    w.p("人群结构：中年（35–59岁）387,541人次占42.41%最多，青年（15–34岁）225,548占24.68%，老年（≥60岁）199,556占21.84%，少年儿童（0–14岁）92,831占10.16%；年龄未知8,378占0.92%，正是软质量规则将缺失/非法年龄归入未知但保留就诊量的结果。性别构成为女490,393（53.66%）、男418,841（45.83%）、未知4,620（0.51%）。医保：城镇职工380,414（41.63%）、城乡居民364,034（39.84%）、自费136,292（14.91%）、商业保险27,340（2.99%）、未知5,774（0.63%）；各组次均费用约¥322，差异很小，是合成费用参数与类型分布所致，不具真实支付政策含义。")
    w.figure("04_dashboard_rhythm_age.png", "全天就诊节律（按小时）与就诊人群年龄/性别/医保结构（合成数据）", 16.2)
    w.h2("5.4 数据质量实测")
    w.p("数据治理账本把“哪些行被隔离、依据哪条规则、各种软异常多少”全部量化。正式 1,000,000 行硬规则拦截 27,512 行，拒绝率 2.7512%。E07 重复就诊号 10,046（1.0046%）最多，说明合成器注入的整行重复均被捕获；E01 必填缺失 6,720；E03 日期问题4,378（非法日历日3,415 + 窗外963）；其余规则数百至两千。各规则计数与隔离表 GROUP BY 完全一致，和等于拒绝总数。")
    w.table(["拒绝码", "规则含义", "隔离行数", "占原始比例"], [
        ["E01", "必填字段缺失", "6,720", "0.6720%"],
        ["E02", "科室无法映射", "1,989", "0.1989%"],
        ["E03", "日期非法或超出观察窗", "4,378", "0.4378%"],
        ["E04", "时间格式/范围非法", "816", "0.0816%"],
        ["E05", "就诊类型或状态不在枚举内", "2,020", "0.2020%"],
        ["E06", "费用非法或越界", "1,543", "0.1543%"],
        ["E07", "重复就诊号（保留最早有效记录）", "10,046", "1.0046%"],
        ["合计", "硬规则隔离", "27,512", "2.7512%"],
    ], [1.6, 7.1, 3.4, 3.8], "正式运行硬规则拦截统计", font_size=8.6, right_cols={2, 3}, center_cols={0}, row_colors={7: "FFF3DF"})
    w.table(["软质量/业务项", "缺失", "非法/其他", "归入未知或排除", "说明"], [
        ["年龄", "6,028", "2,887", "8,915→年龄未知", "仍计入就诊量；占0.92%"],
        ["性别", "3,905", "992", "4,897→性别未知", "仍计入就诊量；占0.51%"],
        ["医保类型", "4,101", "2,064", "6,165→医保未知", "仍计入就诊量；占0.63%"],
        ["诊断编码", "—", "—", "0→未分类", "生成器未注入诊断脏值；逻辑保留"],
        ["科室名称", "—", "—", "19,648 行归一", "别名7,851 + 空白11,797，有效不隔离"],
        ["业务状态（已完成口径）", "—", "—", "58,634 行排除", "已取消24,419 / 退号19,567 / 未到诊14,648"],
    ], [3.5, 1.6, 1.9, 3.7, 5.3], "软质量归入未知与业务排除实测（均不丢技术有效事实）", font_size=8.4)
    w.figure("05_dashboard_quality.png", "数据治理账本：1,000,000→972,488→913,854 三阶段、技术隔离与业务排除、7条硬规则、软质量与四条对账不变量", 16.4)
    w.figure("06_dashboard_table_footer.png", "科室运营明细表与看板页脚：金额、峰值月、口径说明、合成数据声明与版本", 16.0)


def add_chapter6(w: ReportWriter) -> None:
    w.h1("第6章 测试、性能与复测")
    w.h2("6.1 测试策略与结果")
    w.p("最终测试命令 `python -m unittest discover -s tests -v` 在 Windows 11、CPython 3.13.1、SQLite 3.45.3 上真实执行，结果 **Ran 37 tests in 1.886s — OK，退出码0**。完整原始记录在 `docs/evidence/test_record.txt` 并渲染为测试执行截图。测试按风险分层：生成确定性→规则与边界→独立 oracle→端到端/幂等→CLI与看板契约。")
    w.table(["测试模块", "用例数", "结果", "覆盖重点"], [
        ["test_generator.py", "4", "✅ 全过", "同seed字节/哈希一致、异seed不同；表头/行数；窗外仅刻意注入值；缺陷分支确有发生；非法参数/覆盖守卫"],
        ["test_cleaning.py · 黄金样例", "8", "✅ 全过", "37行夹具逐行拒绝码/行号/计数；clean24 completed20；手工科室量；别名空白/时间/金额；软质量；首次有效；先无效后有效"],
        ["test_cleaning.py · 边界", "8", "✅ 全过", "日期/时间/费用上下界与精度；必填与枚举；年龄左闭右开；诊断软回退；重复键大小写空白"],
        ["test_pipeline.py", "7", "✅ 全过", "8000行集成指标/不变量；账本与DB/JSON一致；隔离原始JSON；事实/集市语义；次级集市对账；9 CSV BOM/行数；幂等原子重建"],
        ["test_reference.py", "2", "✅ 全过", "oracle命中人工期望；生产管线对12,000行seed=909与独立oracle所有统计一致"],
        ["test_dashboard.py", "5", "✅ 全过", "无http/https/script/link/@import外链且≥50KB；8区块/12科室/所有数值渲染；质量计数与4勾；确定性；缺库报错"],
        ["test_cli.py", "3", "✅ 全过", "help/version；all端到端1600行与证据/重跑SHA；缺输入/缺库非零退出中文错误"],
        ["合计", "37", "✅ 37/37", "耗时1.886 s，退出码0"],
    ], [4.4, 1.4, 1.7, 8.9], "自动化测试模块、数量与结果", font_size=8.3, center_cols={1, 2})
    w.figure("10_test_execution_record.png", "自动化测试真实执行记录页（由 docs/evidence/test_record.txt 原始子进程输出渲染）", 15.2)
    w.h2("6.2 黄金样例与独立对账")
    w.p("为避免“用被测代码证明被测代码”，项目同时使用两份独立验证：① `tests/fixtures/golden_raw.csv` 是人工构造的 37 条数据行，期望由人工/规范推导，不调用生产聚合 SQL；② `tests/reference_oracle.py` 不导入 medflow 的清洗/管线/分析模块，按详细设计独立重写规则，先对黄金样例命中人工期望，再对随机合成样本与生产实现逐项对账。")
    w.table(["验证对象", "原始", "隔离分布", "有效", "完成", "排除", "结论"], [
        ["人工黄金夹具37条", "37", "E01=3,E02=1,E03=2,E04=1,E05=2,E06=2,E07=2（合计13）", "24", "20", "4", "单元测试与 oracle 均命中手算/手写期望"],
        ["独立 oracle × 生产，12,000行 seed=909", "12,000", "7类拒绝计数、状态分布逐项相等", "相等", "相等", "相等", "12科室完成量与清洗状态分布全部相等"],
        ["独立 pandas 原型 × SQLite 生产，1,000,000行", "1,000,000", "7类拒绝计数相等", "972,488", "913,854", "58,634", "raw/clean/rejected/completed/excluded/各科室/状态 全一致"],
    ], [4.2, 1.4, 4.5, 1.35, 1.35, 1.3, 2.7], "人工黄金样例、独立 oracle 与向量化原型对账结果", font_size=8.0)
    w.p("黄金样例特别覆盖容易写错的边界：G033 第36行缺费用 E01、第37行同 ID 有效被接受，证明无效首行不占槽；G019 第20行已取消是有效记录，第35行改成已完成同 ID 仍 E07，证明保留最早有效而非看业务状态择优；G004/G005 软质量异常仍被计入；费用 `0.005→1分`、`12.345→1235分`；日期 `2025-01-01/12-31` 接受而 `2025-02-29` 拒绝；时间 `23:59:59` 接受 `24:00` 拒绝；金额上限 `100000.00` 接受 `100000.01` 与 `1e999` 拒绝。")
    w.h2("6.3 引擎对比实验")
    w.p("DR-01 需要比较 SQLite 流式与 pandas 向量化两种协作/架构方案的实测代价。`experiments/benchmark_engines.py` 启动两个独立子进程，在相同 1,000,000 行原始 CSV 上执行；pandas 原型独立重写同口径向量化清洗/去重/内存分组，SQLite 使用生产 `run_pipeline` 全流程。峰值工作集由 Windows `GetProcessMemoryInfo` 报告，含解释器与依赖。")
    w.table(["方案（独立子进程）", "处理范围", "核心耗时", "峰值工作集", "结果一致性"], [
        ["pandas 3.0.3 / numpy 2.5.0 内存原型", "读取→向量化清洗/去重→内存分组；不含落库、索引、导出及其他集市", "5.4160 s", "670.25 MB", "与生产所有统计逐项一致"],
        ["标准库流式 + SQLite 生产全流程（最终）", "读取→逐行清洗/去重→SQLite落库/索引/9集市/账本→9 CSV导出", "27.5622 s", "348.70 MB", "基准"],
    ], [4.4, 5.2, 1.8, 2.0, 3.0], "SQLite 生产管线与 pandas 原型实测对比（1,000,000 行）", font_size=8.2, right_cols={2, 3})
    w.p("解读必须公平：pandas 原型约快 5.1 倍（5.416/27.562≈0.197），但它只做较窄的读取/清洗/分组，且需要第三方依赖、峰值内存约为 SQLite 的 1.92 倍；SQLite 虽慢，却零依赖、完全离线、峰值更低并同时完成持久化与全部导出审计。按本项目交付优先级仍选 SQLite，而非简单按最快选型。若未来数据量更大或交互查询更多，可在保留口径/测试/oracle 的前提下评估 DuckDB 等列式引擎。")
    w.h2("6.4 AI 预测失准、根因与优化复测")
    w.p("这是本报告最重要的实证反思。AI 在默认 1M 实测后预登记：同 seed 将规模改为 2M，线性系统应使生成约10–11 s、ETL约52–57 s、端到端约63–69 s，库415–450 MB，质量比例基本不变，仍12科室、第一呼吸内科、峰值12月。预测先写入 `docs/evidence/prediction_before_retest.json` 后未修改；`experiments/scaling_retest.py` 在隔离的 build/scaling 目录实际运行 250k/500k/2M。")
    w.table(["规模（seed同）", "版本", "生成 s", "ETL s", "端到端 s", "完成就诊", "库 MB", "清洗通过率"], [
        ["250,000", "最终优化版", "1.2263", "5.2161", "6.6704", "228,508", "52.75", "97.2700%"],
        ["500,000", "最终优化版", "2.4747", "10.9241", "13.7555", "457,138", "105.66", "97.2742%"],
        ["1,000,000", "最终优化版", "4.8187", "26.5962", "32.0227", "913,854", "211.46", "97.2488%"],
        ["2,000,000", "优化前（原始复测）", "9.8717", "76.8183", "87.9852", "1,827,648", "423.08", "97.2405%"],
        ["2,000,000", "最终优化版", "9.9061", "55.9164", "67.1069", "1,827,648", "423.08", "97.2405%"],
    ], [2.15, 2.9, 1.5, 1.55, 1.7, 2.05, 1.45, 2.2], "变更规模复测：优化前失败记录与最终优化版结果", font_size=8.0, right_cols={2, 3, 4, 5, 6, 7})
    w.p("**第一次复测失准**：优化前代码命中7/10。生成9.8717 s略低于预测下限10–11 s；ETL 76.8183 s远超52–57 s；端到端87.9852 s超63–69 s。但质量/结果预测全部命中：完成保留率91.3824%、排除占有效6.0243%、库423.08 MB、12科室、第一呼吸内科、峰值12月。2M/1M 的抽取清洗仅1.993×（线性），`indexes_and_marts` 却4.293×，问题被分阶段证据精确定位到索引与集市阶段。")
    w.p("**根因**：在2M库副本逐项剖析，`mart_department_visits` 13.552 s、`mart_daily_visits` 9.584 s、`mart_monthly_department` 7.561 s，远高于每小时集市约1.9 s。`EXPLAIN QUERY PLAN` 显示按科室聚合选择 `SCAN fact_visit USING INDEX idx_fact_dept_completed`、按日聚合选择日期索引。两个二级索引只含 department/is_completed 或 visit_date/is_completed，不含 `SUM(fee_cents)`、`AVG(fee_cents)` 所需列，SQLite 遂逐行回表随机读；规模增大后缓存与随机访问压力使阶段超线性。AI 原先“整体线性”的直觉忽略了数据库查询计划。")
    w.p("**修正与复测**：提交 `af9b382` 对所有 `FROM fact_visit` 的集市聚合显式 `NOT INDEXED`，强制顺序全表扫描；索引仍保留给后续按科室/日期过滤的交互查询。同一2M条件复测 ETL 76.8183→55.9164 s（−27.21%），索引与集市阶段−44.24%，端到端87.9852→67.1069 s。2M/1M耗时比恢复为生成2.056×、抽取2.010×、索引集市2.213×、ETL2.102×、端到端2.096×，接近线性。结果与此前完全相同：完成1,827,648、排除117,162、12科室、四条不变量通过；2M 文件前1M字节与基线文件相同，前缀SHA一致。")
    w.p("**最终预登记命中9/10**：仅生成9.9061 s比预测下限10.0 s低0.94%，实际更快，对结果无影响。优化也有规模代价：1M时ETL比旧路径慢约2.5%（25.943→26.596 s），最终版本选择在大中规模更稳健的顺序扫描。原始预测与7/10失败证据永久保留于 `docs/evidence/scaling_retest_before_optimization.json`，最终汇总为 `artifacts/evidence/scaling_retest.json` 与 `optimization_retest.json`；不修改预测、不隐藏偏差。")
    w.callout("实测驱动的工程结论", "AI 建议、容量推测与代码都必须接受可证伪检验：先写预测区间，再实测；失准后不调预测，而用分阶段耗时与执行计划找根因，修改后再以同条件复测，并确认口径/结果未变。该过程比“一次预测全中”更能体现真实工程与 AI 素养。", fill="FFF8EC", accent="F59E0B", title_color=AMBER)
    w.h2("6.5 残余风险与局限")
    w.bullet("**单机定位**：SQLite 批处理不等同于分布式大数据平台；未做多进程并发写、高可用、亿级吞吐测试。")
    w.bullet("**平台覆盖**：仅在 Windows 11 + CPython 3.13.1 实测；代码仅标准库，但 Linux/macOS 未实跑，答辩环境首次复跑建议预留一分钟。")
    w.bullet("**数据与结论边界**：全部合成，不含真实患者；季节/科室/费用关系是参数，不可做真实临床、流行病或医院绩效结论。")
    w.bullet("**生成器细节**：负费用分支在零费用记录产生 `-0.00` 被按零接受，实际E06小于分支计数，已披露；不影响负费用拦截主逻辑。")
    w.bullet("**AI 风险**：模型可能自信给出错误判断；本报告保留失准与修正，学生仍须独立复核关键改动。")


def add_chapter7(w: ReportWriter) -> None:
    w.h1("第7章 AI 协作与决策记录")
    w.h2("7.1 两种 AI 协作方案比较")
    w.table(["维度", "方案A：网页对话式问答（未采用）", "方案B：DSH工具型编码智能体（实际采用）"], [
        ["工具形态", "通用聊天网页，只输出文本/代码；无本地文件与执行权限", "DeepSeek Harness Web GUI 会话，可读写工作区、运行PowerShell/Python/Git、渲染文档"],
        ["智能体", "无工具自治；人充当执行器，复制粘贴、手动建库跑测", "有状态编码智能体，能读取—修改—运行—观察—迭代，完成多阶段长任务"],
        ["大模型选择", "需选通用对话/推理模型；本项目未实际接入，不虚构具体型号", "环境实际提供 **deepseek-flash**；面向代码与工具调用，长会话保持需求/结果上下文"],
        ["设计/实现协作", "模型提片段，人手工整合；往返慢，方案与实现易脱节", "AI直接读任务书、探测环境、写设计与代码；人类给选题/目标/验收与授权"],
        ["证据与验证", "依赖人工保存对话，代码可能未真实运行", "Git/测试原始输出/JSON/截图落盘；但须用独立 oracle、实测、失败复盘防自证"],
        ["主要风险/适用", "幻觉API、版本不匹配、复制错误；适合问答/小脚本", "工具误操作、预测过度自信、测试迁就实现、隐私；适合可授权本地工作区的端到端工程"],
        ["结论", "不采用为主方案，吸收其“先解释再采纳”到验证环节", "**采用**；实际完成立项→设计→实现→测试→性能优化→报告全流程"],
    ], [2.5, 6.1, 7.8], "两种 AI 协作方案比较", font_size=8.2)
    w.h2("7.2 工具、智能体、模型与人机分工")
    w.p("实际使用工具为 DeepSeek Harness（DSH）Web GUI 会话中的工具型编码智能体，实际模型由环境标识为 **deepseek-flash**。AI 承担：解析任务书、提出架构与规则、编写全部生产代码/SQL/测试/文档草稿、执行实验、修复测试设施性错误、定位性能问题、生成离线看板/截图/报告草稿。人类使用者承担：下达“选择题号4并完成”的任务、给出任务书与本机环境、授权文件操作、后续核对个人信息与本人答辩责任。")
    w.p("**诚实边界**：本次没有人手写核心业务代码，也没有真实 GitHub Issue/PR 交互或人工逐行 Code Review 记录。因此报告不声称“人类独立编写”；关键改动章节提供真实 diff、测试与解释稿，但**学生本人必须在提交前阅读代码、能独立解释并在教师现场改条件时操作复测**，并在封面填写真实姓名/学号/指导教师。摘要与封面已显著说明报告由 AI 根据实际记录辅助起草。")
    w.h2("7.3 两次决策记录")
    w.p("**DR-01 · 设计阶段（M1→M2）：离线约束下的分析引擎与持久化架构。** 触发问题：如何在不可联网课程机上存储并聚合百万级脏记录且可审计？AI 候选 DuckDB 列式、pandas 全内存、标准库流式+SQLite。环境证据：PyPI 三镜像不可达、ensurepip 失败、无DuckDB；本机有SQLite/pandas。风险：DuckDB不可得、pandas峰值高且依赖第三方、SQLite写入较慢。验证：独立子进程同数据对比，pandas原型 5.4160 s / 670.25 MB，SQLite生产全流程 27.5622 s / 348.70 MB，所有计数/12科室逐项一致。决策：采用 SQLite，接受原型较慢，换取零依赖、半内存、单文件审计与完整输出；未来亿级可替换引擎而保留口径/测试。")
    w.p("**DR-02 · 实现/测试阶段（M3）：先硬校验后按 visit_id 保留最早有效、取消/退号等业务排除、独立 oracle 验证。** 触发问题：重复ID与无效首行如何处理？未完成状态算不算量？AI 建议：先 E01–E06 校验再对有效记录按 visit_id 保留最早；已取消/退号/未到诊为合法业务状态不进技术隔离但不计完成量；人工黄金样例+独立重写 oracle 防自证。风险反例：先去重会让 G033 无效首行占槽误杀有效行；后者覆盖会让 G019 已完成覆盖已取消；直接 COUNT(*) 高估。验证：黄金样例 raw37→拒13→有效24→完成20/排除4，G033 36行E01/37行接受、G019 20行保留已取消/35行E07；oracle 对12,000行 seed=909 全一致；关键改动后37项回归通过。决策：接受三项建议，`is_completed` 仅完成状态置1，双口径对账保留。")
    w.h2("7.4 建议验证与反思")
    w.p("本项目把“AI 建议如何验证”制度化：先记录模型假设与预测，再让可执行事实反驳或支持。DR-02 的“先校验后去重”先给出可证伪反例（G033/G019），再以人工夹具命中；性能建议先登记2M区间，再实测发现7/10命中、ETL远超预期；不把失败藏起来，通过EXPLAIN与分阶段剖析发现索引回表，修正为 `NOT INDEXED` 后同条件复测9/10命中、ETL−27.21%、结果不变。另一些初始倾向被拒绝：DuckDB为标准但不可离线安装；pandas更快但不符合零依赖低内存完整审计目标；“实时大数据”表述被实际单机32秒批处理边界替代。")
    w.figure("09_ai_collaboration_records.png", "AI 协作与两次决策记录证据页：实际工具/模型、DR-01/DR-02、预测→失准→根因→优化复测（由项目内真实记录渲染，非伪造聊天界面）", 16.2)
    w.p("反思：AI 提高了编码、测试与文档产出速度，但也会过度自信。本次最有价值的不是“AI 一次写对”，而是保留真实失败、可复现实验与修正链；同时人类参与度偏低是客观事实，学生须通过阅读关键改动、亲手重跑与现场解释补足个人能力证据。不能把 AI 生成的报告直接当作本人独立理解的证明。")


def add_chapter8(w: ReportWriter) -> None:
    w.h1("第8章 总结与展望")
    w.p("本项目完成题号04“基于医疗大数据的临床分析系统”全部核心与工程交付：以合成数据验证了从生成、清洗、隔离、去重、数仓建模、指标集市到离线看板与实训报告的完整链路。最终100万行合成记录中，系统可解释地识别27,512行技术问题、58,634行未完成业务记录，得到913,854人次完成就诊量，12科室均完整呈现且四方对账一致。37项自动化测试、黄金样例、独立oracle、引擎基准与变更复测共同支撑结果可信度。")
    w.p("工程收获主要有三点：第一，**口径比代码更先决**——一行 is_completed 语义决定全部下游服务量，若没有业务规则与回归测试，“能跑”的初版仍可能高估6.42%。第二，**零依赖离线也能交付完整体验**——标准库流式+SQLite+手写SVG在百萬规模下约32秒完成端到端，适合课程机复现；pandas虽快但并非所有场景的最优选择。第三，**性能必须以实测和查询计划为准**——AI线性预测失准后定位索引回表并优化，2M ETL降低27.21%，且不改变任何计数。")
    w.p("展望：① 在保留清洗规则/集市契约/独立oracle的前提下，引入DuckDB等列式引擎进行亿级基准或分区增量；② 增加科室/月度筛选、导出、可访问性更强的交互看板；③ 增加PII检测/合规评审接口，使框架未来可承接获准脱敏真实数据；④ 强化人工代码审查与结对答辩，学生本人独立完成一次改动并现场展示diff、测试与复测。所有未来扩展仍应坚持合成/合规数据边界、公开口径与可复核证据。")


def add_references(w: ReportWriter) -> None:
    w.h1("参考文献")
    refs = [
        "江西水利电力大学. 实习（实训）任务书[Z]. 2026-10-12 至 2026-10-23. 原件副本：docs/reference/大数据综合实训任务书.docx.",
        "Python Software Foundation. Python 3.13 Documentation: sqlite3 — DB-API 2.0 interface for SQLite databases[EB/OL]. https://docs.python.org/3/library/sqlite3.html.",
        "Python Software Foundation. decimal — Decimal fixed point and floating point arithmetic[EB/OL]. https://docs.python.org/3/library/decimal.html.",
        "Python Software Foundation. csv — CSV File Reading and Writing[EB/OL]. https://docs.python.org/3/library/csv.html.",
        "Python Software Foundation. unittest — Unit testing framework[EB/OL]. https://docs.python.org/3/library/unittest.html.",
        "SQLite Consortium. SQLite Documentation: Window Functions[EB/OL]. https://www.sqlite.org/windowfunctions.html.",
        "SQLite Consortium. SQLite Documentation: WITH clause (CTE)[EB/OL]. https://www.sqlite.org/lang_with.html.",
        "SQLite Consortium. SQLite Documentation: Query Optimizer Overview; Indexed By and NOT INDEXED[EB/OL]. https://www.sqlite.org/optoverview.html ; https://www.sqlite.org/lang_indexedby.html.",
        "SQLite Consortium. SQLite Documentation: PRAGMA statements[EB/OL]. https://www.sqlite.org/pragma.html.",
        "pandas Development Team. pandas 3.0 Documentation: pandas.read_csv, pandas.to_datetime[EB/OL]. https://pandas.pydata.org/docs/.",
        "python-docx contributors. python-docx Documentation[EB/OL]. https://python-docx.readthedocs.io/.",
    ]
    for i, ref in enumerate(refs, start=1):
        p = w.doc.add_paragraph(style="MF Body")
        p.paragraph_format.left_indent = Cm(0.82)
        p.paragraph_format.first_line_indent = Cm(-0.82)
        p.paragraph_format.space_after = Pt(4)
        p.paragraph_format.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
        r = p.add_run(f"[{i}]　{ref}")
        run_font(r, HEAD_FONT if i == 1 else BODY_ASCII, BODY_EAST, 9.4, False, INK)
    w.p("说明：上述标准和官方文档仅作为概念与API依据；除任务书为用户提供外，生产代码、SQL、SVG/CSS、测试夹具均由本项目原创，不复制第三方源码。", size=9.2, color=MUTED, before=6)


def add_appendix_a(w: ReportWriter) -> None:
    w.h1("附录A 运行说明、依赖清单与交付物")
    w.h2("A.1 环境与一条命令复现")
    w.p("要求 CPython≥3.11（实测3.13.1）与随标准库提供的SQLite（实测3.45.3）；Windows/Linux/macOS单机离线均可。运行时不需要pip、虚拟环境、第三方包、数据库服务或网络。在仓库根目录执行：")
    w.code_block("""cd medflow-insight
$env:PYTHONUTF8 = "1"          # PowerShell 推荐；CLI自身也会以UTF-8输出
python -m medflow all          # 生成1,000,000行 → ETL → 离线看板 → 证据，实测约32秒
python -m unittest discover -s tests -v   # 37项测试，实测约1.9秒""", size=8.3)
    w.p("也可分步运行三个子命令或两个实验：")
    w.code_block("""python -m medflow generate --rows 1000000 --seed 20251012 --out data/raw/visits_raw.csv
python -m medflow etl --input data/raw/visits_raw.csv --db build/medflow.sqlite3 --artifacts artifacts
python -m medflow dashboard --db build/medflow.sqlite3 --out artifacts/dashboard/index.html
python experiments/benchmark_engines.py
python experiments/scaling_retest.py""", size=8.0)
    w.p("从干净状态复跑：确认 `git status` 干净且 `git describe --tags` 为 v1.0.0；仅删除可再生 build、data/raw、artifacts 后重跑 `all` 与测试。预期 1M SHA-256 为 `bf202a78…f5cff`、计数 raw1000000/rejected27512/clean972488/completed913854/excluded58634、四条不变量全 true、第一呼吸内科107239。耗时随机器负载波动不计时断言。")
    w.h2("A.2 依赖清单")
    w.table(["类别", "组件/版本（实测）", "用途/说明"], [
        ["运行时", "Python标准库 3.13.1（要求≥3.11）", "sqlite3,csv,json,decimal,argparse,html,math,calendar,pathlib,datetime,time,hashlib,random,collections,re,ctypes等；第三方运行时依赖 **0**"],
        ["运行时", "SQLite 3.45.3（嵌于标准库）", "单文件存储、SQL窗口/CTE、查询计划优化；公有领域"],
        ["实验可选", "pandas 3.0.3 / numpy 2.5.0", "仅DR-01对比原型；缺失不影响生产all/测试/看板"],
        ["文档可选", "python-docx 1.2.0；Pillow 12.3.0；Chrome无头模式", "仅重建报告/截图，不属于运行时依赖；requirements-dev.txt记录python-docx"],
        ["版本/工具", "Git for Windows 2.54.0.windows.1；Microsoft Word", "版本管理/差异/标签；文档查看/转换；Node/ffmpeg等系统工具不参与本项目运行"],
    ], [2.2, 5.3, 8.9], "依赖清单（生产零第三方运行时依赖）", font_size=8.3)
    w.p("复用声明：`medflow/` 全部代码、SQL、SVG/CSS、测试夹具、oracle与工具脚本为本次原创，未复制第三方项目代码；未使用真实医疗数据集；任务书副本未修改，仅作参考与报告首页附载。第三方库仅通过公开API调用，遵循各自许可；本项目原创代码采用MIT License。")
    w.h2("A.3 主要交付物清单")
    w.table(["类别", "交付物", "位置"], [
        ["源代码与版本历史", "medflow包、SQL、CSS、CLI、实验脚本、tests；真实.git历史与标签v1.0.0", "medflow/、tests/、experiments/、.git/、CHANGELOG.md"],
        ["依赖清单", "运行时零第三方依赖声明、开发可选依赖、复用引用", "requirements.txt、requirements-dev.txt、pyproject.toml、docs/08"],
        ["可分享样例", "500行合成原始CSV+meta+9个期望指标表；另有37行人工黄金夹具", "data/sample/visits_sample.csv、expected_tables/、tests/fixtures/"],
        ["运行说明", "环境、命令、产物、干净复跑、FAQ", "README.md、docs/06-运行说明.md"],
        ["两份设计文档", "总体设计（含需求追踪）；详细设计（生成/字段/规则/数仓/看板/复杂度）", "docs/01-总体设计文档.md、docs/02-详细设计文档.md"],
        ["测试记录", "原始子进程输出37/37 OK及测试策略/边界/性能/缺陷记录", "docs/evidence/test_record.txt、docs/03-测试记录.md"],
        ["进度与AI记录", "14项Issue/4里程碑台账与截图；DR-01/DR-02、方案比较、预测与失准复盘", "project-management/、docs/05、docs/04、docs/evidence/"],
        ["运行产物", "离线看板104,032字节；9个UTF-8-SIG CSV；运行/质量/基准/复测JSON", "artifacts/dashboard/index.html、artifacts/tables/、artifacts/evidence/"],
        ["实训报告", "本报告DOCX/PDF，首页附原始任务书；真实看板/测试/进度/AI截图", "docs/report/、docs/evidence/screenshots/"],
        ["关键改动说明", "真实diff、前后对比、测试与本人解释稿", "docs/07-关键改动说明.md、Git 2e06b2a"],
    ], [2.6, 6.5, 7.3], "交付物清单与定位", font_size=8.1)


def add_appendix_b(w: ReportWriter) -> None:
    w.h1("附录B 证据索引")
    w.table(["证据", "关键内容/数值", "可复核性"], [
        ["docs/reference/大数据综合实训任务书.docx", "用户提供原件副本，置于报告首页；题号04、验收示例、M1–M4、成果要求", "与桌面原件一致；未修改"],
        ["artifacts/evidence/run_metrics.json", "最终版生成4.8187s、ETL26.5962s、all32.0227s；吞吐/表行数/环境/输入SHA", "机器可读；由最终代码all再生"],
        ["artifacts/evidence/data_quality.json", "raw1000000、rejected27512、clean972488、completed913854、excluded58634；E01–E07与软质量", "与etl_run/quarantine表、看板一致"],
        ["artifacts/tables/department_visits.csv 等9个", "12科室完成量/份额/费用/峰值月；月/日/小时/年龄/性别/医保/拒绝表", "UTF-8-SIG可直接打开；与DB和oracle一致"],
        ["artifacts/dashboard/index.html", "104,032字节自包含离线看板；全部内联SVG/CSS无外链", "双击即开；截图02–06对应最终HTML实际Chrome渲染"],
        ["artifacts/evidence/benchmark_engines.json", "pandas5.416s/670.25MB vs SQLite27.5622s/348.70MB；all_results_identical=true", "独立子进程；可重跑benchmark_engines.py"],
        ["docs/evidence/prediction_before_retest.json", "先登记的2M预测区间与证伪规则，未回改", "记录时间19:20；早于最终复测"],
        ["docs/evidence/scaling_retest_before_optimization.json", "优化前2M ETL76.8183s/all87.9852s；命中7/10；抽取1.993×、索引集市4.293×", "失败原始证据永久保留，不覆盖"],
        ["artifacts/evidence/scaling_retest.json / optimization_retest.json", "最终优化版2M ETL55.9164s/all67.1069s、−27.21%、命中9/10；1M/2M结果不变", "汇总脚本可重跑；归档原始7/10仍保留"],
        ["docs/evidence/test_record.txt", "Ran 37 tests in 1.886s, OK；退出码0", "子进程真实捕获；截图10为同内容渲染"],
        ["docs/evidence/screenshots/01…06", "正式看板全页及KPI核心、热力图、节律年龄、质量账本、明细页脚", "Chrome无头实际截图+Pillow按卡片边界裁切"],
        ["docs/evidence/screenshots/07…10", "项目进度看板、Git历史与关键改动、AI协作决策记录、测试执行记录", "由真实board.json/git/记录渲染；非伪造GitHub/聊天界面"],
        ["Git历史与关键改动", "b6440f2→…→2e06b2a→af9b382→发布v1.0.0；git show 2e06b2a可看真实diff", "现场可`git log --decorate --oneline --all`、`git show`复核"],
        ["data/sample/", "500行合成样例SHA2361c124…bcbd2；原始500→拒14→有效486→完成462→排除24", "仓库内随即可读；可复跑ETL比对期望表"],
        ["GitHub等效管理", "board.json 4/4里程碑、14/14 Issues；进度日志/阻碍/下一步", "Git标签+结构化台账；无真实GitHub操作，不伪造截图"],
    ], [4.6, 7.0, 4.8], "交付证据索引（数值与文件互相对应）", font_size=8.0)
    w.p("报告完。再次声明：全部数据为教学合成，不含真实患者；报告由AI根据真实执行记录起草，学生本人核对个人信息、理解关键改动并完成现场答辩。", size=9.2, color=MUTED, before=8)


# ----------------------------------------------------------------------------- main
def build_report(pages_path: Path | None = None) -> Path:
    pages: dict[str, str] = {}
    if pages_path and pages_path.is_file():
        raw = json.loads(pages_path.read_text(encoding="utf-8"))
        pages = {k: str(v) for k, v in raw.items()}
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    doc = Document(str(TASKBOOK))
    install_styles(doc)
    configure_report_section(doc)
    cp = doc.core_properties
    cp.title = "大数据综合实训报告 · 题号04 基于医疗大数据的临床分析系统"
    cp.subject = "MedFlow Insight v1.0.0 — 合成数据临床科室就诊量分析"
    cp.author = "mine（DeepSeek Harness / deepseek-flash 辅助起草）"
    cp.keywords = "医疗大数据;临床分析;科室就诊量;合成数据;SQLite;AI协作"
    cp.comments = "首页附原始任务书；报告由AI根据真实执行记录辅助起草，学生本人须核对个人信息、关键改动解释并完成答辩。"
    cp.category = "大数据综合实训"
    w = ReportWriter(doc, pages)
    add_cover(doc)
    add_abstract(w)
    add_toc(doc, pages)
    add_chapter1(w)
    add_chapter2(w)
    add_chapter3(w)
    add_chapter4(w)
    add_chapter5(w)
    add_chapter6(w)
    add_chapter7(w)
    add_chapter8(w)
    add_references(w)
    add_appendix_a(w)
    add_appendix_b(w)
    doc.save(str(OUT_DOCX))
    print(f"[report] saved {OUT_DOCX} ({OUT_DOCX.stat().st_size:,} bytes); toc pages filled={len(pages)}")
    return OUT_DOCX


def main() -> int:
    parser = argparse.ArgumentParser(description="Build MedFlow training report DOCX")
    parser.add_argument("--pages-json", default=str(REPORT_DIR / "设计风格版_toc_pages.json"))
    args = parser.parse_args()
    build_report(Path(args.pages_json))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
