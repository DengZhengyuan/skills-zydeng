"""Single-column bilingual weekly digest. All coordinates are PDF points from top left."""
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from urllib.parse import quote
import io
import os
import re
import tempfile

import pymupdf
import reportlab
from reportlab.graphics.barcode import qrencoder
from reportlab.lib.pagesizes import A4
from reportlab.lib.colors import white, black
from reportlab.pdfbase import pdfmetrics as fm
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen.canvas import Canvas

from catalog import norm
from weekly import GROUPS, validate_abstract

W, H = A4
PT = 72 / 72.27  # TeX pt to PDF bp
INNER, OUTER, TOP, BOTTOM = 80*PT, 49*PT, 58*PT, H-57*PT
F = W-INNER-OUTER
ZH, EN = (11.5*PT, 19*PT), (10*PT, 13*PT)
SUPER = "⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻⁼⁽⁾"
SUB = "₀₁₂₃₄₅₆₇₈₉₊₋₌₍₎"
BASICS = "0123456789+-=()"


@lru_cache(None)
def fonts():
    mac = Path("/System/Library/Fonts/Supplemental")
    bundled = Path(reportlab.__file__).parent/"fonts"
    for tag, suffix, alt in (("txt", "", "Vera.ttf"), ("bold", " Bold", "VeraBd.ttf"),
                             ("it", " Italic", "VeraIt.ttf")):
        path = mac/f"Times New Roman{suffix}.ttf"
        fm.registerFont(TTFont(tag, str(path if path.is_file() else bundled/alt)))
    if (mac/"Songti.ttc").is_file():
        for tag, idx, weight in (("zh", 6, "Regular"), ("zhb", 1, "Bold")):
            font = TTFont(tag, str(mac/"Songti.ttc"), subfontIndex=idx)
            if font.face.name != ("STSongti-SC-"+weight).encode():
                raise ValueError("本机宋体字库顺序已变更，请核对 Songti SC 字重")
            fm.registerFont(font)
    else:
        fm.registerFont(TTFont("zh", io.BytesIO(pymupdf.Font("china-s").buffer)))
    symbols = mac/"Arial Unicode.ttf"
    if symbols.is_file():
        fm.registerFont(TTFont("symbols", str(symbols)))


@lru_cache(4096)
def glyph(ch, face):
    names = fm.getRegisteredFontNames()
    cn = "zhb" if face == "bold" and "zhb" in names else "zh"
    if ch in SUPER+SUB:
        if "symbols" in names and fm.getFont("symbols").face.charToGlyph.get(ord(ch)):
            return "symbols", ch, 0
        chars, rise = (SUPER, 1) if ch in SUPER else (SUB, -1)
        return face, BASICS[chars.index(ch)], rise
    for tag in (face, cn, "symbols"):
        if tag in names and fm.getFont(tag).face.charToGlyph.get(ord(ch)):
            return tag, ch, 0
    raise ValueError("字体缺字 "+ch+"，请按原义改用标准等价符号或更换字体")


@lru_cache(8192)
def runs(text, face):
    items = []
    for token in re.findall(r"_\{[a-zA-Z0-9.+-]+\}|.", text):
        if token.startswith("_{"):
            items.append([face, -1, token[2:-1]])
            continue
        ch = token
        if ch in "\u00ad\u200b\u200d\ufeff":
            continue
        tag, value, rise = glyph(" " if ch.isspace() else ch, face)
        if items and items[-1][:2] == [tag, rise]:
            items[-1][2] += value
        else:
            items.append([tag, rise, value])
    return items


@lru_cache(20000)
def width(text, size, face="txt"):
    return sum(fm.stringWidth(s, tag, size*(.72 if rise else 1))
               for tag, rise, s in runs(text, face))


# Keep quantities and common compound units together, including raised/lowered signs.
TOKEN = re.compile(
    r"[a-zA-Z]+_\{[a-zA-Z0-9.+-]+\}|Group [ABCD][+⁺]?|(?:[−-]?\d+(?:[.]\d+)? 至 )?[−-]?\d+(?:[.]\d+)? *(?:mAh g⁻¹|m² g⁻¹|kg/m³|m/s|[μµnm]m|°C|GPa|wt%|%|C\b|次)"
    r"|[A-Za-z0-9À-žα-ωΑ-Ωµ⁰-₎¹²³%°+−]+(?:[./-][A-Za-z0-9À-žα-ωΑ-Ωµ⁰-₎¹²³%°+−]+)*|."
)
NO_START = "，。！？、：；）】》〉”’」』％,.;:!?)]%…"
NO_END = "（【《〈“‘「『(["


def wrap(text, measure, size, face="txt", balance=False, names=False):
    """Break at word and Han boundaries, preserving common scientific tokens."""
    words = []
    text = ' '.join(text.split())
    tokens = TOKEN.findall(text)
    if names:
        # Break a list after each delimiter, never between initials and surname.
        authors = re.split(r"(?<=[,，、;；])", text)
        if all(width(a.strip(), size, face) <= measure for a in authors):
            tokens = authors
    for tok in tokens:
        if not tok:
            continue
        if words and (tok[0] in NO_START or words[-1][-1] in NO_END):
            words[-1] += tok
        else:
            words.append(tok)
    units = []
    for word in words:
        units.extend([word] if width(word.strip(), size, face) <= measure else list(word))
    measured = [(text, width(text, size, face)) for text in units]

    def fit(limit):
        lines, line, used = [], [], 0.
        for word, w in measured:
            if line and word.strip() and used+w > limit+.001:
                lines.append(''.join(line).strip())
                line, used = [], 0.
            if line or word.strip():
                line.append(word)
                used += w
        if line:
            lines.append(''.join(line).strip())
        return lines

    lines = fit(measure)
    if balance and len(lines) > 1:
        # Minimise the longest line without adding another line to the heading.
        lo, hi = max(w for word,w in measured), measure
        for _ in range(10):
            mid = (lo+hi)/2
            if len(fit(mid)) > len(lines):
                lo = mid
            else:
                hi = mid
        lines = fit(hi)
    return lines


def paragraph_lines(para, key, size):
    lines = wrap(para, F, size)
    if len(lines) == 1:
        return lines
    tail = width(lines[-1], size)
    if key == "english" and tail < F*.2:
        # Do not leave one English word on a line by itself.
        for measure in (F*.99, F*.98, F*.97, F*.96, F*.94, F*.92, F*.84, F*.76):
            trial = wrap(para, measure, size)
            if len(trial) == len(lines) and width(trial[-1], size) >= F*.23:
                return trial
    elif key != "english" and tail < 5*size:
        # A fraction of a point of tracking avoids a one-character last line.
        trial = wrap(para, F+4, size)
        if len(trial) < len(lines) and all(width(line,size)-F <= .14*(len(line)-1) for line in trial):
            return trial
        for measure in (F-size, F-size*2, F-size*3):
            trial = wrap(para, measure, size)
            if len(trial) == len(lines) and width(trial[-1], size) >= 5*size:
                return trial
    return lines


@dataclass
class Row:
    field: str
    text: str
    size: float
    lead: float
    gap: float = 0
    head: str = ""
    justify: bool = False
    start: bool = False
    end: bool = False

    def height(self):
        return self.gap + self.lead + (23 if self.head else 0)


def content(p):
    rows = []
    for key, (size, lead), gap, head in (
        ("english", EN, 0, "Abstract / 摘要"),
        ("body", ZH, 3*PT, ""),
        ("rec", ZH, 15*PT, "推荐理由"),
        # Earlier issues may contain a reading question. It flows like normal text.
        ("note", ZH, 3*PT, ""),
    ):
        paras = [para for para in (p.get(key) or "").splitlines() if para.strip()]
        for j, para in enumerate(paras):
            lines = paragraph_lines(para, key, size)
            for k, line in enumerate(lines):
                last = k == len(lines)-1
                rows.append(Row(key, line, size, lead, (6*PT if j else gap) if k == 0 else 0,
                                head if not j and not k else "", not last, k == 0, last))
    return rows


def paginate(rows, first_y):
    pages = []
    while rows:
        top = first_y if not pages else TOP+51
        rest = BOTTOM-top
        n = 0
        while n < len(rows) and rows[n].height() <= rest+.01:
            rest -= rows[n].height()
            n += 1
        if not n:
            raise ValueError("页首题录过长，请检查作者及单位字段")
        if n < len(rows):
            # A continuation should carry a readable unit, not a stranded line.
            if rows[n].field == "note" or (rows[n].field == "rec" and not rows[n].head):
                n = next((i for i in range(n-1, 0, -1) if rows[i].field=="rec" and rows[i].head), n)
            if n > 2 and len(rows)-n < 3:
                n = max(1, len(rows)-3)
            if n > 2 and not rows[n].start and rows[n].end:
                n -= 1
            if n > 1 and rows[n-1].start and not rows[n-1].end:
                n -= 1
        pages.append((top, rows[:n]))
        rows = rows[n:]
    return pages


def reference(p):
    """Measure the citation and its links before assigning page numbers."""
    lines = []
    titles = wrap(p["title"], F-34, 19*PT, "bold", True)
    for i, s in enumerate(titles):
        lines.append((34, TOP+16+i*26, s, 19*PT, "bold", ""))
    y = TOP+26*len(titles)+8
    for s in wrap(p["eng"], F, 12.3*PT, "bold", True):
        lines.append((0, y+10, s, 12.3*PT, "bold", ""))
        y += 16
    y += 10
    qr_y = y-4
    def field(label, value, face="txt", url="", size=10.25, lead=16, gap=4):
        nonlocal y
        lines.append((0, y+size*.85, label, 9.5*PT, "bold", ""))
        for line in wrap(value, F-132, size, face, balance=label=="作者", names=label=="作者"):
            lines.append((46, y+size*.85, line, size, face, url))
            y += lead
        y += gap
    field("作者", p["auth"], size=10.5*PT)
    field(p["unit_label"], p["unit"], url=p["inst"], size=10*PT)
    field("期刊", p["journal"]+"  ·  "+p["date_basis"]+" "+p["published"].replace("-", "."), "it")
    d = p.get("doi", "")
    if d:
        field("DOI", d, url="https://doi.org/"+quote(d, safe="/()+-.:"))
    else:
        field("原文", "原文入口    未分配 DOI", url=p["url"])
    if p.get("extra_url"):
        caption, _, address = p.get("extra_label","").partition(" ")
        field(caption or "补充材料", address.strip() or "作者补充材料", url=p["extra_url"])
    note = p.get("source_note", "")
    if not note and p["unit_label"] != "单位":
        note = "署名单位尚待核实，团队线索仅供参考。"
    if note and not note.startswith("点击 DOI"):
        field("来源", note, size=9.2*PT, lead=13, gap=2)
    return lines, qr_y, max(y, qr_y+80)


class Print:
    def __init__(self, data, dest):
        self.data = data
        self.papers = data["papers"]
        self.plans = []
        for i, p in enumerate(self.papers, 1):
            validate_abstract(p, f"第 {i:02} 篇")
            lines, code_y, end = reference(p)
            rows = content(p)
            gap = 15 if end+15+sum(r.height() for r in rows) <= BOTTOM else 7
            self.plans.append((lines, code_y, paginate(rows, end+gap)))
        self.total = 1+sum(len(plan[2]) for plan in self.plans)
        self.title = "每周文献速览   ·   第 "+str(data["number"])+" 期"
        self.date = data["date"].replace("-", ".")
        self.doc = Canvas(str(dest), pagesize=A4, pageCompression=1, pdfVersion=(1,7))
        self.doc.setCreator("weekly-papers")
        self.doc.setSubject("中英对照 · "+data["theme"])
        self.doc.setTitle(self.title+"    "+data["theme"])
        self.doc.setAuthor("每周文献速览")
        self.doc.setViewerPreference("Duplex", "DuplexFlipLongEdge")

    def rule(self, y, x=0, thickness=.35, gray=0):
        self.doc.setLineWidth(thickness)
        self.doc.setStrokeGray(gray)
        self.doc.line(self.left+x, H-y, self.left+F, H-y)

    def text(self, x, y, s, size, face="txt", *, right=False, gray=0,
             fit=None, minimum=9, justify=False):
        w = width(s, size, face)
        if fit is not None and w > fit:
            size *= fit/w
            if size < minimum:
                raise ValueError("单行内容过长，请缩短导读或标题："+s[:52])
            w = width(s, size, face)
        if right:
            x -= w
        tracking = 0
        if fit is None and x == 0 and w > F and w-F <= .14*(len(s)-1):
            tracking = (F-w)/(len(s)-1)
            w = F
        if x < -.15 or x+w > F+.15 or y > H-23:
            raise ValueError("文字超出版心："+s[:45])
        gap = F-x-w
        # Limit stretching to avoid large spaces in bilingual text and formulas.
        char_space, word_space = tracking, 0
        if justify and gap > .01:
            if re.search(r"[\u3400-\u9fff]",s):
                extra = gap/max(1,len(s)-1)
                if extra < .65:
                    char_space = extra
            elif s.count(" ") and gap/s.count(" ") <= 2.4:
                word_space = gap/s.count(" ")
        t = self.doc.beginText(self.left+x, H-y)
        t.setFillGray(gray)
        if char_space:
            t.setCharSpace(char_space)
        if word_space:
            t.setWordSpace(word_space)
        for tag, rise, part in runs(s, face):
            t.setFont(tag, size*(.72 if rise else 1))
            if rise:
                t.setRise(size*(.36 if rise==1 else -.20))
            t.textOut(part)
            if rise:
                t.setRise(0)
        if char_space:
            t.setCharSpace(0)
        if word_space:
            t.setWordSpace(0)
        self.doc.drawText(t)
        return w

    def link(self, dest, x, y, w, h):
        x += self.left
        rect = (x, H-y-h, x+w, H-y)
        if dest.startswith(("http:", "https:")):
            self.doc.linkURL(dest, rect, relative=0, thickness=0)
        else:
            self.doc.linkAbsolute("", dest, rect, thickness=0)

    def barcode(self, url, top):
        q = qrencoder.QRCode(None, qrencoder.QRErrorCorrectLevel.M)
        q.addData(url)
        q.make()
        n = q.getModuleCount()
        if n > 69:
            raise ValueError("摘要链接太长，改用期刊规范地址或 DOI 以便扫码")
        side = 68
        unit = side/(n+8)
        x = self.left+F-side
        self.doc.setFillGray(0)
        shape = self.doc.beginPath()
        for i in range(n):
            for j in range(n):
                if q.isDark(i, j):
                    shape.rect(x+(4+j)*unit, H-top-(5+i)*unit, unit+.04, unit+.04)
        self.doc.drawPath(shape, stroke=0, fill=1)
        label = "扫码读原摘要"
        self.text(F-(side+width(label,8.5))/2, top+75, label, 8.5)
        self.link(url, F-side, top, side, 78)

    def header(self, label):
        self.left = INNER if self.doc.getPageNumber()%2 else OUTER
        self.text(0, TOP-26, self.title, 8.5*PT)
        self.text(F, TOP-26, label, 8.5*PT, right=True, fit=F-150, minimum=8)
        self.rule(TOP-21)

    def footer(self):
        number = self.doc.getPageNumber()
        y = BOTTOM+27*PT
        if number > 1:
            self.text(0, y, "返回目录", 8.5*PT, gray=.25)
            self.link("contents", 0, y-11, 40, 15)
            self.text(F, y, self.date, 8.5*PT, right=True, gray=.25)
        self.text((F-width(str(number),9*PT))/2, y, str(number), 9*PT)
        self.doc.showPage()

    def cover(self):
        self.doc.bookmarkPage("contents", fit="Fit")
        self.doc.addOutlineEntry("本期目录", "contents", 0)
        edition = self.data.get("edition", "")
        self.header((edition+"   ·   " if edition else "")+self.date)
        new = sum(p["kind"]=="追新" for p in self.papers)
        self.text(0, TOP+19, self.data["theme"], 22*PT, "bold", fit=F-120, minimum=14)
        self.text(F, TOP+18, f"{new} 篇追新    ·    {len(self.papers)-new} 篇补读", 10, right=True)
        self.text(0, TOP+46, self.data["question"], ZH[0], fit=F, minimum=10)

        # Four topic headings replace the legend. Whitespace separates the records.
        y = TOP+58
        page = 2
        for i, (p, plan) in enumerate(zip(self.papers, self.plans), 1):
            if i==1 or self.papers[i-2]["cat"] != p["cat"]:
                y += 23
                label = p["cat"]+"     "+self.data.get("group_titles", {}).get(p["cat"], GROUPS[p["cat"]])
                w = self.text(0, y, label, 12.3*PT, "bold")
                self.rule(y-4, w+10, .35, .62)
                y += 5
            y += 18
            self.doc.acroForm.checkbox(
                name=f"keep_{i:02}", tooltip=f"Keep paper {i:02}",
                x=self.left+.45, y=H-y-1.3, size=10.7, checked=False, buttonStyle="check",
                fillColor=white, textColor=black, borderColor=black,
                borderStyle="solid", borderWidth=.6, annotationFlags="print", fieldFlags="")
            self.text(20, y, f"{i:02}", 12, "bold")
            self.text(43, y, p["title"], 11.8*PT, "bold", fit=F-144, minimum=10)
            self.text(F-67, y, p["kind"], 9.3, right=True)
            self.text(F-38, y, p["published"][:4], 10, right=True)
            self.text(F, y, f"第 {page} 页", 9.3, right=True)
            self.text(43, y+17, p["short"], 10.25*PT, fit=F-43, minimum=9.2)
            self.link(f"p{i}", 16, y-13, F-16, 34)
            page += len(plan[2])
            y += 28
        y += 10
        self.rule(y, thickness=.4, gray=.4)
        notes = [
            ("阅读", "点击题目跳转，勾选方框留存。点击 DOI 打开论文页面，点击单位一栏核对来源。"),
            ("摘要", "每篇均附完整英文原始摘要及中文全译。点击摘要栏或扫描二维码可查原文。"),
            ("选文", self.data.get("selection_note") or
             "追新按近一年内首次发表筛选，补读按研究问题选取，不限于最近一年。"),
        ]
        if self.data.get("exception"):
            notes.append(("说明", self.data["exception"]))
        for name, message in notes:
            y += 17
            self.text(0, y, name, 9.5, "bold")
            for k, line in enumerate(wrap(message,F-31,9.5)):
                if k:
                    y += 13
                if y > BOTTOM-1:
                    raise ValueError("目录说明过长，请精简本期说明并保留配额例外原因")
                self.text(31, y, line, 9.5)
        self.footer()

    def paper(self, i, p, plan):
        lines, qr_y, pages = plan
        for j, (y, rows) in enumerate(pages):
            section = p.get("section") or GROUPS[p["cat"]]
            kind = "系统补读" if p["kind"]=="补读" else p["kind"]
            label = p["cat"]+"   "+section+"     /     "+kind+"   "+p["published"][:4]
            self.header(label)
            if not j:
                self.doc.bookmarkPage(f"p{i}", fit="Fit")
                self.doc.addOutlineEntry(f"{i:02}   "+p["title"], f"p{i}", 0)
                self.text(0, TOP+16, f"{i:02}", 19*PT, "bold")
                for x, base, s, size, face, dest in lines:
                    w = self.text(x, base, s, size, face)
                    if dest:
                        self.link(dest, x, base-size, w, size+2.5)
                self.barcode(p["url"], qr_y)
            else:
                self.text(0, TOP+14, f"{i:02}    "+p["title"], 14*PT, "bold", fit=F-57)
                self.text(F, TOP+14, f"续 {j+1}/{len(pages)}", 10, right=True)
                if not rows[0].head:
                    labels = {"english":"英文摘要", "body":"中文译文", "rec":"推荐理由", "note":"推荐理由"}
                    self.text(0, TOP+40, labels[rows[0].field]+"（续）", 11.5*PT, "bold")
            for row in rows:
                y += row.gap
                if row.head:
                    self.text(0, y+11, row.head, 12.3*PT, "bold")
                    if row.field=="english":
                        label = "英文完整摘要    ·    中文全译"
                        w = self.text(F, y+11, label, 9.2, right=True)
                        self.link(p["url"], F-w, y, w, 14)
                    y += 23
                self.text(0, y+row.lead*.76, row.text, row.size, justify=row.justify)
                y += row.lead
            self.footer()


def verify(book, path):
    """Read back all pages, bilingual text, navigation, and keep controls."""
    clean = lambda s: "".join(s.split())
    with pymupdf.open(path) as doc:
        toc = doc.get_toc()
        if len(doc) != book.total or len(toc)!=len(book.papers)+1:
            raise ValueError("页数或书签异常")
        cover = doc[0]
        fields = list(cover.widgets())
        if (len(fields)!=10 or {w.field_name for w in fields}!={f"keep_{i:02}" for i in range(1,11)}
                or any(w.field_type!=pymupdf.PDF_WIDGET_TYPE_CHECKBOX for w in fields)):
            raise ValueError("目录勾选框不完整")
        starts = [a["page"] for a in cover.get_links() if a["kind"]==pymupdf.LINK_GOTO]
        cover_text = norm(cover.get_text())
        page = 1
        for i,(p, plan) in enumerate(zip(book.papers, book.plans), 1):
            if toc[i][2] != page+1 or len(starts)!=10 or starts[i-1]!=page:
                raise ValueError("目录页码不符 "+p["title"])
            if any(norm(p[k]) not in cover_text for k in ("title","short")):
                raise ValueError("目录文字不完整 "+p["title"])
            first = norm(doc[page].get_text())
            if any(norm(p[k]) not in first for k in ("eng","title","auth","unit","journal","doi") if p.get(k)):
                raise ValueError("导出后题录不完整 "+p["title"])
            if norm("英文完整摘要 · 中文全译") not in first:
                raise ValueError("导出后未找到双语摘要标识 "+p["title"])
            links = {a.get("uri") for a in doc[page].get_links()}
            if any(p[k] not in links for k in ("url","inst","extra_url") if p.get(k)):
                raise ValueError("论文来源链接不完整 "+p["title"])
            joined = {key:[] for key in ("english","body","rec","note")}
            for _, rows in plan[2]:
                if not any(a.get("page")==0 for a in doc[page].get_links()):
                    raise ValueError(f"第 {page+1} 页缺少目录回链")
                chunk = norm(doc[page].get_text())
                offset = 0
                for row in rows:
                    joined[row.field].append(row.text)
                    snippet = norm(row.text)
                    pos = chunk.find(snippet, offset)
                    if pos < 0:
                        raise ValueError(f"第 {page+1} 页导出后文字不完整 "+row.text[:30])
                    offset = pos+len(snippet)
                page += 1
            for key, pieces in joined.items():
                if clean(p.get(key) or "") != clean("".join(pieces)):
                    raise ValueError("分页内容缺失 "+key+" "+p["title"])


def render(data, path):
    fonts()
    path = Path(path)
    path.parent.mkdir(exist_ok=True, parents=True)
    fd, name = tempfile.mkstemp(dir=path.parent, suffix=".pdf")
    os.close(fd)
    tmp = Path(name)
    try:
        book = Print(data, tmp)
        book.cover()
        for i,(p,plan) in enumerate(zip(book.papers, book.plans),1):
            book.paper(i, p, plan)
        book.doc.save()
        verify(book, tmp)
        os.replace(tmp, path)
        print("黑白 A4", book.total, "页，10 个可勾选条目。")
    finally:
        tmp.unlink(missing_ok=True)
