"""Draws the A5 "Bill of Supply" as a PDF, laid out like templates/print.html.
Uses reportlab (pure Python, no extra programs needed): pip install reportlab

Every piece of text is fitted into its own box: the type is made smaller (or wrapped onto a second line)
until it fits, exactly like the print page does, so long names or amounts over a lakh never overlap a border.
"""
import io
from reportlab.lib.units import mm
from reportlab.pdfgen import canvas
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.lib.colors import HexColor

PAGE_W, PAGE_H = 148 * mm, 210 * mm
TEAL, LINE, BLACK, RED = HexColor("#0b6b6b"), HexColor("#0f8c8c"), HexColor("#000000"), HexColor("#b3261e")
LW = 0.4 * mm
RH = 6.8                      # row height, mm
REG, BOLD, ITAL = "Helvetica", "Helvetica-Bold", "Helvetica-Oblique"
PT = 25.4 / 72                # one point in mm

# box geometry (mm, measured from the left edge / the top edge of the sheet)
BX, BY, BW, BH = 5.0, 5.0, 138.0, 200.0
IX, IW = BX + 0.4, BW - 0.8   # inner area, inside the outer border
COLS = [10.0, None, 12.0, 18.0, 21.0, 24.0]
COLS[1] = IW - sum(c for c in COLS if c)
SPLIT = IX + IW - sum(COLS[2:])   # x where the Qty column starts (all the vertical lines line up here)
LEFTW = SPLIT - IX                # width of the left half of the invoice / party / footer blocks


def _safe(s):
    """The built-in PDF fonts only know Western characters; anything else becomes '?' instead of crashing."""
    return str(s or "").encode("cp1252", "replace").decode("cp1252")


def _w(text, font, size):
    return stringWidth(text, font, size) / mm            # width in mm


def _fit_size(text, font, size, width_mm, floor=0.5):
    """Largest size (<= size) at which text fits on one line of width_mm, never below size*floor."""
    text, s, lo = _safe(text), size, size * floor
    while s > lo and _w(text, font, s) > width_mm:
        s -= 0.25
    return s


def _clip(text, font, size, width_mm):
    text = _safe(text)
    if _w(text, font, size) <= width_mm:
        return text
    while text and _w(text + "...", font, size) > width_mm:
        text = text[:-1]
    return text + "..."


def _wrap(text, font, size, width_mm):
    """Break text into lines no wider than width_mm. Breaks at spaces; a word wider than the box is broken mid-word."""
    lines, cur = [], ""
    for word in _safe(text).split(" "):
        trial = (cur + " " + word).strip()
        if _w(trial, font, size) <= width_mm:
            cur = trial
            continue
        if cur:
            lines.append(cur); cur = ""
        while _w(word, font, size) > width_mm and len(word) > 1:
            k = len(word)
            while k > 1 and _w(word[:k], font, size) > width_mm:
                k -= 1
            lines.append(word[:k]); word = word[k:]
        cur = word
    if cur:
        lines.append(cur)
    return lines or [""]


def _wrap_block(text, font, size, width_mm):
    out = []
    for para in str(text or "").split("\n"):
        out += _wrap(para, font, size, width_mm)
    return out


def _fit_block(text, font, size, floor, width_mm, height_mm, lh):
    """Wrapped text that must sit inside a fixed height: shrink until it fits. Returns (lines, size)."""
    s = size
    while True:
        lines = _wrap_block(text, font, s, width_mm)
        if len(lines) * s * lh * PT <= height_mm + 0.01 or s <= size * floor:
            break
        s -= 0.25
    maxn = max(1, int(height_mm / (s * lh * PT) + 0.01))
    if len(lines) > maxn:                                  # still too long at the smallest size: cut, with dots
        lines = lines[:maxn]; lines[-1] = _clip(lines[-1] + "...", font, s, width_mm)
    return lines, s


def draw_bill(c, shop, b, items, rows, fmt, words, date, copy="ORIGINAL"):
    """Draw one bill (one sheet per page of `rows` items) onto canvas c. fmt = Indian money formatter."""
    pages = [items[i:i + rows] for i in range(0, len(items), rows)] or [[]]
    for pno, page in enumerate(pages, 1):
        _sheet(c, shop, b, page, pno, len(pages), rows, fmt, words, date, copy)
        c.showPage()


def _sheet(c, shop, b, page, pno, npages, rows, fmt, words, date, copy):
    Y = lambda t: (210 - t) * mm          # top-down mm -> PDF y
    X = lambda x: x * mm

    def hline(y, x1=IX, x2=IX + IW):
        c.line(X(x1), Y(y), X(x2), Y(y))

    def vline(x, y1, y2):
        c.line(X(x), Y(y1), X(x), Y(y2))

    def text(x, y, s, font=REG, size=8.5, color=TEAL, align="l"):
        c.setFont(font, size); c.setFillColor(color); s = _safe(s)
        {"l": c.drawString, "r": c.drawRightString, "c": c.drawCentredString}[align](X(x), Y(y), s)

    def fitted(x, y, s, font, size, width_mm, color=TEAL, align="l", floor=0.5):
        """One line of text, shrunk until it fits width_mm."""
        sz = _fit_size(s, font, size, width_mm, floor)
        text(x, y, _clip(s, font, sz, width_mm), font, sz, color, align)

    def two_lines(x, ytop, h, s, font, size, width_mm, color, align="l", floor=0.65):
        """One line if it fits (down to 85% size), else two lines, in a cell h mm high starting ytop."""
        sz = _fit_size(s, font, size, width_mm, 0.85)
        if _w(_safe(s), font, sz) <= width_mm:
            text(x, ytop + h / 2 + sz * PT * 0.35, s, font, sz, color, align)
            return
        lines, sz = _fit_block(s, font, size, floor, width_mm, h - 0.8, 1.05)
        lh = sz * 1.05 * PT
        top = ytop + (h - lh * len(lines)) / 2
        for i, ln in enumerate(lines):
            text(x, top + lh * i + sz * PT * 0.85, ln, font, sz, color, align)

    c.setStrokeColor(LINE); c.setLineWidth(LW)
    c.rect(X(BX), Y(BY + BH), X(BW), X(BH))                       # outer box

    # ---- header block (29 mm) ----
    top = BY
    fitted(IX + 2, top + 4.6, "ESTD : " + shop.get("estd", ""), BOLD, 8, 31)
    fitted(IX + IW - 2, top + 4.6, "Phone : " + shop.get("phone", ""), BOLD, 8, 31, align="r")
    fitted(IX + IW - 2, top + 8.0, "Mob : " + shop.get("mobile", ""), BOLD, 8, 31, align="r")
    text(IX + IW / 2, top + 4.2, copy, BOLD, 7.5, align="c")
    fitted(IX + IW / 2, top + 9.6, shop.get("name", ""), BOLD, 14, 71, align="c")        # clear of ESTD / phone
    fitted(IX + IW / 2, top + 14.6, shop.get("address", ""), REG, 7.5, IW - 4, align="c")
    text(IX + IW / 2, top + 19.2, "BILL OF SUPPLY", BOLD, 10, align="c")
    text(IX + IW / 2, top + 23.4, "Composition Taxable person, not eligible to collect tax on suppliers", ITAL, 8.5, align="c")
    y = top + 29; hline(y)

    # ---- invoice block (15 mm) ----
    lw = LEFTW - 4
    fitted(IX + 2, y + 4.8, "GSTIN " + shop.get("gstin", ""), BOLD, 9, lw)
    inv = _safe(b["number"])
    page_txt = f" (Page {pno}/{npages})" if npages > 1 else ""
    lab = "Invoice No. "
    size = 9
    while size > 4.5 and _w(lab, REG, size) + _w(inv, BOLD, size) + (_w(page_txt, REG, size * 7 / 9) if page_txt else 0) > lw:
        size -= 0.25
    text(IX + 2, y + 9.2, lab, REG, size)
    x = IX + 2 + _w(lab, REG, size)
    text(x, y + 9.2, inv, BOLD, size, BLACK)
    if page_txt:
        text(x + _w(inv, BOLD, size), y + 9.2, page_txt, REG, size * 7 / 9, TEAL)
    text(IX + 2, y + 13.6, "Date : ", REG, 9)
    text(IX + 2 + _w("Date : ", REG, 9), y + 13.6, date, BOLD, 9, BLACK)

    # top-right box: the shop's own optional note (and CANCELLED when the bill is cancelled)
    note = str(b["head_note"] if "head_note" in b.keys() and b["head_note"] else "")
    nx, nw, nh = SPLIT + 2, IX + IW - SPLIT - 4, 12.0
    ny = y + 1.5
    if b["status"] == "void":
        text(nx, ny + 4.6, "CANCELLED", BOLD, 14, RED)
        ny += 5.8; nh = 6.2
    if note:
        lines, nsz = _fit_block(note, BOLD, 9, 0.55, nw, nh, 1.25)
        for i, ln in enumerate(lines):
            text(nx, ny + nsz * PT * 0.85 + i * nsz * 1.25 * PT, ln, BOLD, nsz, BLACK)
    vline(SPLIT, y, y + 15)
    y += 15; hline(y)

    # ---- party block (21 mm) ----
    def party(x0, title, nm, addr):
        text(x0 + 2, y + 4.8, title, REG, 8.5)
        text(x0 + 2, y + 9.2, "Name", REG, 8.5); text(x0 + 14.2, y + 9.2, ":", REG, 8.5)
        vw = LEFTW - 16.2 - 2 if x0 == IX else IX + IW - x0 - 16.2 - 2
        fitted(x0 + 16.2, y + 9.2, nm, BOLD, 8.5, vw, BLACK, floor=0.6)
        text(x0 + 2, y + 13.2, "Address", REG, 8.5); text(x0 + 14.2, y + 13.2, ":", REG, 8.5)
        lines, asz = _fit_block(" ".join(str(addr or "").split()), BOLD, 8.5, 0.6, vw, 8.4, 1.2)
        for i, ln in enumerate(lines):
            lh = asz * 1.2 * PT                       # first line lines up with the 'Address' label
            text(x0 + 16.2, y + 10.4 + lh * (i + 0.5) + asz * PT * 0.33, ln, BOLD, asz, BLACK)
    party(IX, "Details of the Receiver (Billed to)", b["bill_name"], b["bill_address"])
    party(SPLIT, "Details of the Consignee (Shipped to)", b["ship_name"], b["ship_address"])
    vline(SPLIT, y, y + 21)
    y += 21; hline(y)

    # ---- item table ----
    xs = [IX]
    for w in COLS:
        xs.append(xs[-1] + w)
    heads = ["Sl.No.", "Description of Goods/Service", "Qty", "Rate", "TOTAL", "Taxable Value"]
    for i, h in enumerate(heads):
        cw = COLS[i] - 2.4
        if i == 1:
            fitted(xs[1] + 1.2, y + 4.5, h, REG, 8.5, cw)
        else:
            fitted((xs[i] + xs[i + 1]) / 2, y + 4.5, h, REG, 8.5, cw, align="c")
    y += RH; hline(y)
    body_top = y - RH
    for r in range(rows):
        it = page[r] if r < len(page) else None
        if it:
            ty = y + 4.6
            fitted((xs[0] + xs[1]) / 2, ty, str(it["sl"]), BOLD, 9, COLS[0] - 2.4, BLACK, "c")
            two_lines(xs[1] + 1.2, y, RH, it["description"], BOLD, 9, COLS[1] - 2.4, BLACK)
            fitted(xs[3] - 1.2, ty, "%g" % it["qty"], BOLD, 9, COLS[2] - 2.4, BLACK, "r")
            fitted(xs[4] - 1.2, ty, fmt(it["rate"]), BOLD, 9, COLS[3] - 2.4, BLACK, "r")
            fitted(xs[5] - 1.2, ty, fmt(it["amount"]), BOLD, 9, COLS[4] - 2.4, BLACK, "r")
            fitted(xs[6] - 1.2, ty, fmt(it["amount"]), BOLD, 9, COLS[5] - 2.4, BLACK, "r")
        y += RH; hline(y)
    body_bot = y
    for i in range(1, 6):                                          # column lines through header + body
        vline(xs[i], body_top, body_bot)

    # footer rows: 3 total rows + amount in words
    last = pno == npages
    disc_label = "Less: Discount" + (f" ({b['discount_pct']:g}%)" if last and b["discount_pct"] else "")
    rowsdef = [("Sub-total", fmt(b["subtotal"]) if last else "", TEAL),
               (disc_label, ("-" + fmt(b["discount"]) if b["discount"] > 0 else "0.00") if last else "", BLACK),   # discount is black
               ("Net Amount", fmt(b["total"]) if last else "", BLACK)]
    text(xs[0] + 1.2, y + 5.0, "E&OE", REG, 8.5)
    lab_w = xs[5] - xs[2] - 2.4
    for k, (label, val, lc) in enumerate(rowsdef):
        ry = y + RH * k
        if k:
            hline(ry, xs[2])                                       # not across the E&OE cell
        sz = 11 if k < 2 else 13
        fitted(xs[5] - 1.2, ry + 4.8, label, REG if k < 2 else BOLD, sz, lab_w, lc, "r")
        fitted(xs[6] - 1.2, ry + 4.8, val, BOLD, sz, COLS[5] - 2.4, BLACK, "r")
    vline(xs[2], y, y + RH * 3); vline(xs[5], y, y + RH * 3)
    y += RH * 3; hline(y)
    wtxt = words if last else "Continued on next page..."
    two_lines(IX + 1.2, y, RH, wtxt, ITAL, 8, IW - 2.4, BLACK)
    y += RH; hline(y)

    # ---- footer (declaration + signature) ----
    vline(SPLIT, y, BY + BH)
    decl = "Declaration : We declare that this invoice shows the actual price of the goods described and that all particulars are true & correct"
    avail = BY + BH - y - 3
    dsz = 7.5
    while True:                                                    # declaration + 3 terms lines must fit the footer height
        dl = _wrap(decl, REG, dsz, LEFTW - 4)
        if (len(dl) + 3) * dsz * 1.35 * PT <= avail or dsz <= 5:
            break
        dsz -= 0.25
    ly = y + 1.5 + dsz * PT * 1.0
    for ln in dl:
        text(IX + 2, ly, ln, REG, dsz); ly += dsz * 1.35 * PT
    text(IX + 2, ly, "Terms and conditions :", BOLD, dsz); ly += dsz * 1.35 * PT
    text(IX + 2, ly, "Subject to Bangalore Jurisdiction", REG, dsz); ly += dsz * 1.35 * PT
    text(IX + 2, ly, "goods once sold will not be taken back", REG, dsz)
    cx = (SPLIT + IX + IW) / 2
    shop_name = _safe(shop.get("name", ""))
    maxw = IX + IW - SPLIT - 4
    nsz = 7.5
    while nsz > 4 and _w("For ", REG, nsz) + _w(shop_name, BOLD, nsz) > maxw:
        nsz -= 0.25
    sx = cx - (_w("For ", REG, nsz) + _w(shop_name, BOLD, nsz)) / 2
    text(sx, y + 4.4, "For ", REG, nsz); text(sx + _w("For ", REG, nsz), y + 4.4, shop_name, BOLD, nsz)
    text(cx, BY + BH - 2.2, "Authorised Signatory", REG, 7.5, align="c")


def bills_pdf(shop, bills, rows, fmt, words_fn, copy="ORIGINAL"):
    """bills = [(bill_row, items)]. Returns the bytes of ONE pdf holding every bill, one sheet per page."""
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=(PAGE_W, PAGE_H))
    c.setTitle("Bills")
    for b, items in bills:
        d = b["date"]
        draw_bill(c, shop, b, items, rows, fmt, words_fn(b["total"]), f"{d[8:10]}/{d[5:7]}/{d[:4]}", copy)
    if not bills:
        c.showPage()
    c.save()
    return buf.getvalue()
