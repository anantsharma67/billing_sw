"""Draws the A5 "Bill of Supply" as a PDF, laid out like templates/print.html.
Uses reportlab (pure Python, no extra programs needed): pip install reportlab
"""
import io
from reportlab.lib.units import mm
from reportlab.lib.utils import simpleSplit
from reportlab.pdfgen import canvas
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.lib.colors import HexColor

PAGE_W, PAGE_H = 148 * mm, 210 * mm
TEAL, LINE, BLACK, RED = HexColor("#0b6b6b"), HexColor("#0f8c8c"), HexColor("#000000"), HexColor("#b3261e")
LW = 0.4 * mm
RH = 6.8                      # row height, mm
REG, BOLD, ITAL = "Helvetica", "Helvetica-Bold", "Helvetica-Oblique"

# box geometry (mm, measured from the left edge / the top edge of the sheet)
BX, BY, BW, BH = 5.0, 5.0, 138.0, 200.0
IX, IW = BX + 0.4, BW - 0.8   # inner area, inside the outer border
SPLIT = IX + 67.2             # x where the Qty column starts (all vertical lines line up here)
COLS = [10.0, None, 13.0, 16.0, 19.0, 22.0]
COLS[1] = IW - sum(c for c in COLS if c)


def _safe(s):
    """The built-in PDF fonts only know Western characters; anything else becomes '?' instead of crashing."""
    return str(s or "").encode("cp1252", "replace").decode("cp1252")


def _fit(text, font, size, width_mm):
    text = _safe(text)
    w = width_mm * mm
    if stringWidth(text, font, size) <= w:
        return text
    while text and stringWidth(text + "...", font, size) > w:
        text = text[:-1]
    return text + "..."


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

    c.setStrokeColor(LINE); c.setLineWidth(LW)
    c.rect(X(BX), Y(BY + BH), X(BW), X(BH))                       # outer box

    # ---- header block (29 mm) ----
    top = BY
    text(IX + 2, top + 4.6, "ESTD : " + shop.get("estd", ""), BOLD, 8)
    text(IX + IW - 2, top + 4.6, "Phone : " + shop.get("phone", ""), BOLD, 8, align="r")
    text(IX + IW - 2, top + 8.0, "Mob : " + shop.get("mobile", ""), BOLD, 8, align="r")
    text(IX + IW / 2, top + 4.2, copy, BOLD, 7.5, align="c")
    name = shop.get("name", "")
    size = 14
    while size > 8 and stringWidth(_safe(name), BOLD, size) > (IW - 52) * mm:   # keep clear of ESTD / phone
        size -= 0.5
    text(IX + IW / 2, top + 9.6, name, BOLD, size, align="c")
    text(IX + IW / 2, top + 14.6, _fit(shop.get("address", ""), REG, 7.5, IW - 4), REG, 7.5, align="c")
    text(IX + IW / 2, top + 19.2, "BILL OF SUPPLY", BOLD, 10, align="c")
    text(IX + IW / 2, top + 23.4, "Composition Taxable person, not eligible to collect tax on suppliers", ITAL, 8.5, align="c")
    y = top + 29; hline(y)

    # ---- invoice block (15 mm) ----
    text(IX + 2, y + 4.8, "GSTIN " + shop.get("gstin", ""), BOLD, 9)
    text(IX + 2, y + 9.2, "Invoice No. ", REG, 9)
    x = IX + 2 + stringWidth("Invoice No. ", REG, 9) / mm
    text(x, y + 9.2, b["number"], BOLD, 9, BLACK)
    if npages > 1:
        x += stringWidth(_safe(b["number"]), BOLD, 9) / mm + 1.2
        text(x, y + 9.2, f"(Page {pno}/{npages})", REG, 7, TEAL)
    text(IX + 2, y + 13.6, "Date : ", REG, 9)
    text(IX + 2 + stringWidth("Date : ", REG, 9) / mm, y + 13.6, date, BOLD, 9, BLACK)
    if b["status"] == "void":
        text(SPLIT + 2, y + 8.5, "CANCELLED", BOLD, 14, RED)
    vline(SPLIT, y, y + 15)
    y += 15; hline(y)

    # ---- party block (21 mm) ----
    def party(x0, title, nm, addr):
        text(x0 + 2, y + 4.8, title, REG, 8.5)
        text(x0 + 2, y + 9.2, "Name", REG, 8.5); text(x0 + 14.2, y + 9.2, ":", REG, 8.5)
        text(x0 + 16.2, y + 9.2, _fit(nm, BOLD, 8.5, 50), BOLD, 8.5, BLACK)
        text(x0 + 2, y + 13.2, "Address", REG, 8.5); text(x0 + 14.2, y + 13.2, ":", REG, 8.5)
        wrap = simpleSplit(_safe(" ".join(str(addr or "").split())), BOLD, 8.5, 50 * mm)[:2]
        for i, ln in enumerate(wrap):
            text(x0 + 16.2, y + 13.2 + 3.7 * i, ln, BOLD, 8.5, BLACK)
    party(IX, "Details of the Receiver (Billed to)", b["bill_name"], b["bill_address"])
    party(SPLIT, "Details of the Consignee (Shipped to)", b["ship_name"], b["ship_address"])
    vline(SPLIT, y, y + 21)
    y += 21; hline(y)

    # ---- item table ----
    xs = [IX]
    for w in COLS:
        xs.append(xs[-1] + w)
    # header row
    heads = ["Sl.No.", "Description of Goods/Service", "Qty", "Rate", "TOTAL", "Taxable Value"]
    for i, h in enumerate(heads):
        cx = (xs[i] + xs[i + 1]) / 2
        if i == 1:
            text(xs[1] + 1.2, y + 4.5, h, REG, 8.5)
        else:
            text(cx, y + 4.5, h, REG, 8.5, align="c")
    y += RH; hline(y)
    body_top = y - RH
    # body rows
    for r in range(rows):
        it = page[r] if r < len(page) else None
        if it:
            ty = y + 4.6
            text((xs[0] + xs[1]) / 2, ty, str(it["sl"]), BOLD, 9, BLACK, "c")
            text(xs[1] + 1.2, ty, _fit(it["description"], BOLD, 9, COLS[1] - 2.4), BOLD, 9, BLACK)
            text(xs[3] - 1.2, ty, "%g" % it["qty"], BOLD, 9, BLACK, "r")
            text(xs[4] - 1.2, ty, fmt(it["rate"]), BOLD, 9, BLACK, "r")
            text(xs[5] - 1.2, ty, fmt(it["amount"]), BOLD, 9, BLACK, "r")
            text(xs[6] - 1.2, ty, fmt(it["amount"]), BOLD, 9, BLACK, "r")
        y += RH; hline(y)
    body_bot = y
    for i in range(1, 6):                                          # column lines through header + body
        vline(xs[i], body_top, body_bot)

    # footer rows: 3 total rows + amount in words
    last = pno == npages
    lab = [("Sub-total", fmt(b["subtotal"]) if last else "", REG, 11, TEAL),
           ("Less: Discount" + (f" ({b['discount_pct']:g}%)" if last and b["discount_pct"] else ""),
            ("-" + fmt(b["discount"]) if b["discount"] > 0 else "0.00") if last else "", REG, 11, TEAL),
           ("Net Amount", fmt(b["total"]) if last else "", BOLD, 13, BLACK)]
    text(xs[0] + 1.2, y + 5.0, "E&OE", REG, 8.5)
    for k, (label, val, lf, sz, lc) in enumerate(lab):
        ry = y + RH * k
        if k:
            hline(ry, xs[2])                                       # not across the E&OE cell
        text(xs[5] - 1.2, ry + 4.8, label, lf, 11 if k < 2 else 13, lc if k < 2 else BLACK, "r")
        text(xs[6] - 1.2, ry + 4.8, val, BOLD, 11 if k < 2 else 13, BLACK, "r")
    vline(xs[2], y, y + RH * 3); vline(xs[5], y, y + RH * 3)
    y += RH * 3; hline(y)
    wtxt = words if last else "Continued on next page..."
    wsz = 8
    while wsz > 6 and stringWidth(_safe(wtxt), ITAL, wsz) > (IW - 3) * mm:
        wsz -= 0.5
    text(IX + 1.2, y + 4.5, _fit(wtxt, ITAL, wsz, IW - 2.4), ITAL, wsz, BLACK)
    y += RH; hline(y)

    # ---- footer (declaration + signature) ----
    vline(SPLIT, y, BY + BH)
    decl = ["Declaration : We declare that this invoice shows the actual price of the goods described and that all particulars are true & correct"]
    ly = y + 4.4
    for ln in simpleSplit(decl[0], REG, 7.5, (SPLIT - IX - 4) * mm):
        text(IX + 2, ly, ln, REG, 7.5); ly += 3.6
    text(IX + 2, ly, "Terms and conditions :", BOLD, 7.5); ly += 3.6
    text(IX + 2, ly, "Subject to Bangalore Jurisdiction", REG, 7.5); ly += 3.6
    text(IX + 2, ly, "goods once sold will not be taken back", REG, 7.5)
    cx = (SPLIT + IX + IW) / 2
    shop_name = _safe(shop.get("name", ""))
    pre = "For "
    tot = stringWidth(pre, REG, 7.5) + stringWidth(shop_name, BOLD, 7.5)
    maxw = (IX + IW - SPLIT - 3) * mm
    nsz = 7.5
    while nsz > 5 and stringWidth(pre, REG, nsz) + stringWidth(shop_name, BOLD, nsz) > maxw:
        nsz -= 0.5
    tot = stringWidth(pre, REG, nsz) + stringWidth(shop_name, BOLD, nsz)
    sx = cx - tot / mm / 2
    text(sx, y + 4.4, pre, REG, nsz); text(sx + stringWidth(pre, REG, nsz) / mm, y + 4.4, shop_name, BOLD, nsz)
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
