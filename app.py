"""Clarion Billing - local-only billing + basic accounting for the shop.
Run:  python app.py   (opens http://127.0.0.1:5000)
All data lives in data/shop.db on this computer. Nothing goes online.
"""
import os, re, sqlite3, tempfile, threading, webbrowser, datetime as dt
from flask import (Flask, g, request, jsonify, render_template, send_file,
                   send_from_directory, abort, after_this_request)

# ---------------- Shop settings (edit these) ----------------
# Defaults only. Put your real shop details in config.json (copy config.example.json) - config.json is not uploaded to git.
SHOP = {
    "name": "YOUR SHOP NAME",
    "estd": "",
    "address": "Shop address, City - PIN",
    "phone": "",
    "mobile": "",
    "gstin": "",
}
MODES = ["Cash", "UPI", "Card", "Cheque", "NEFT"]   # payment modes accepted
BILL_MODES = MODES + ["Credit"]   # a bill can also be sold on Credit: that part is simply not received yet
FIRST_NUMBER = 1        # first invoice number of a financial year (set to continue your manual book)
ROWS_PER_PAGE = 10      # item lines per A5 page; more items => extra pages automatically
HOST, PORT = "127.0.0.1", 5000   # 127.0.0.1 = this computer only. Use "0.0.0.0" to allow other devices on shop wifi.
# ------------------------------------------------------------

BASE = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE, "data", "shop.db")
os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)

import json
_cfg = os.path.join(BASE, "config.json")
if os.path.exists(_cfg):
    with open(_cfg, encoding="utf-8") as _f:
        _c = json.load(_f)
    SHOP.update(_c.get("shop", {}))
    FIRST_NUMBER = _c.get("first_number", FIRST_NUMBER)
    ROWS_PER_PAGE = _c.get("rows_per_page", ROWS_PER_PAGE)
    HOST, PORT = _c.get("host", HOST), _c.get("port", PORT)
else:
    print("NOTE: config.json not found - copy config.example.json to config.json and fill in your shop details.")
app = Flask(__name__, static_folder="static", template_folder="templates")

SCHEMA = """
CREATE TABLE IF NOT EXISTS items(id INTEGER PRIMARY KEY, name TEXT UNIQUE COLLATE NOCASE, rate REAL);
CREATE TABLE IF NOT EXISTS customers(id INTEGER PRIMARY KEY, name TEXT UNIQUE COLLATE NOCASE, address TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS bills(
  id INTEGER PRIMARY KEY, fy TEXT, seq INTEGER, number TEXT, date TEXT,
  bill_name TEXT DEFAULT '', bill_address TEXT DEFAULT '', ship_name TEXT DEFAULT '', ship_address TEXT DEFAULT '',
  subtotal REAL, discount REAL DEFAULT 0, discount_pct REAL DEFAULT 0, total REAL, status TEXT DEFAULT 'active', bill_type TEXT DEFAULT 'standard',
  created_at TEXT DEFAULT CURRENT_TIMESTAMP, UNIQUE(fy, seq));
CREATE TABLE IF NOT EXISTS bill_items(
  id INTEGER PRIMARY KEY, bill_id INTEGER REFERENCES bills(id) ON DELETE CASCADE,
  sl INTEGER, description TEXT, qty REAL, rate REAL, amount REAL);
CREATE TABLE IF NOT EXISTS payments(
  id INTEGER PRIMARY KEY, date TEXT, bill_id INTEGER REFERENCES bills(id) ON DELETE CASCADE,
  amount REAL, mode TEXT, note TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS expenses(
  id INTEGER PRIMARY KEY, date TEXT, category TEXT, amount REAL, mode TEXT, note TEXT DEFAULT '');
"""

def init():
    try:
        _init()
    except sqlite3.DatabaseError as e:
        print("ERROR: the database file is damaged (" + str(e) + ").")
        print("Your data is still in data/snapshots/. Follow 'If something goes wrong' in README.md.")
        raise SystemExit(1)

def _init():
    c = sqlite3.connect(DB_PATH)
    c.executescript(SCHEMA + PURCH_SCHEMA)
    cols = {r[1] for r in c.execute("PRAGMA table_info(bills)")}
    for col, ddl in (("discount_pct", "REAL DEFAULT 0"), ("bill_type", "TEXT DEFAULT 'standard'")):
        if col not in cols:
            c.execute(f"ALTER TABLE bills ADD COLUMN {col} {ddl}")
    c.execute("CREATE UNIQUE INDEX IF NOT EXISTS ux_bills_number ON bills(number)")
    cols = {r[1] for r in c.execute("PRAGMA table_info(shipments)")}
    for col, ddl in (("amount", "REAL DEFAULT 0"), ("note", "TEXT DEFAULT ''")):
        if col not in cols:
            c.execute(f"ALTER TABLE shipments ADD COLUMN {col} {ddl}")
    check = c.execute("PRAGMA integrity_check").fetchone()[0]
    if check != "ok":
        print("WARNING: the database reported a problem:", check)
        print("Do NOT keep working. Restore from data/snapshots (see README, 'If something goes wrong').")
    c.commit(); c.close()

def db():
    if "db" not in g:
        g.db = sqlite3.connect(DB_PATH, isolation_level=None)  # autocommit; we use explicit transactions
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys=ON")
        g.db.execute("PRAGMA synchronous=FULL")     # every change is flushed to disk before the reply
    return g.db

@app.teardown_appcontext
def _close(_):
    d = g.pop("db", None)
    if d:
        d.close()

def err(msg, code=400):
    return jsonify(error=msg), code

def fy_of(date):
    y, m = int(date[:4]), int(date[5:7])
    s = y if m >= 4 else y - 1
    return f"{s}-{str(s + 1)[2:]}"

# ---------------- formatting helpers ----------------
ONES = ("Zero One Two Three Four Five Six Seven Eight Nine Ten Eleven Twelve Thirteen Fourteen "
        "Fifteen Sixteen Seventeen Eighteen Nineteen").split()
TENS = ["", "", "Twenty", "Thirty", "Forty", "Fifty", "Sixty", "Seventy", "Eighty", "Ninety"]

def _below1000(n):
    out = []
    if n >= 100:
        out.append(ONES[n // 100] + " Hundred"); n %= 100
    if n >= 20:
        out.append(TENS[n // 10] + (" " + ONES[n % 10] if n % 10 else ""))
    elif n > 0:
        out.append(ONES[n])
    return " ".join(out)

def amount_words(x):
    r = int(x); p = int(round((x - r) * 100))
    parts = []
    for div, name in ((10**7, "Crore"), (10**5, "Lakh"), (1000, "Thousand")):
        if r >= div:
            parts.append(_below1000(r // div) + " " + name); r %= div
    if r:
        parts.append(_below1000(r))
    words = " ".join(parts) or "Zero"
    s = "Rupees " + words
    if p:
        s += " and " + _below1000(p) + " Paise"
    return s + " Only"

def indian(n):
    n = float(n or 0)
    ip, fp = f"{abs(n):.2f}".split(".")
    if len(ip) > 3:
        head, tail, groups = ip[:-3], ip[-3:], []
        while len(head) > 2:
            groups.insert(0, head[-2:]); head = head[:-2]
        if head:
            groups.insert(0, head)
        ip = ",".join(groups + [tail])
    return ("-" if n < 0 else "") + ip + "." + fp

app.jinja_env.filters["inr"] = indian
app.jinja_env.filters["qty"] = lambda q: ("%g" % q)

MAX_MONEY = 1_00_00_000          # 1 crore: largest amount allowed for any line, payment or total
MAX_QTY = 100_000
DESC_MAX = 32      # fits on one printed line of the A5 bill without being cut off
NAME_MAX = 35
ADDR_MAX = 120
INVNO_MAX = 30

class BadInput(Exception):
    """A friendly message for the person using the app."""

@app.errorhandler(BadInput)
def _bad_input(e):
    return jsonify(error=str(e)), 400

@app.errorhandler(Exception)
def _unexpected(e):
    from werkzeug.exceptions import HTTPException
    if isinstance(e, HTTPException):
        return e
    print("ERROR:", repr(e))
    return jsonify(error="Something went wrong. Please check the entries and try again."), 500

def num(v, label, lo=0.0, hi=MAX_MONEY, dp=2):
    """Parse a typed number. Only plain digits with an optional decimal point are accepted."""
    s = str(v if v is not None else "").strip().replace(",", "")
    if s in ("", "."):
        return 0.0
    if not re.fullmatch(r"\d+(\.\d{1,%d})?" % dp, s):
        raise BadInput(f"{label}: enter numbers only (for example 150 or 99.50)")
    x = float(s)
    if x < lo or x > hi:
        raise BadInput(f"{label}: must be between {lo:g} and {hi:,.0f}")
    return round(x, dp)

def valid_date(s):
    s = str(s or "").strip() or dt.date.today().isoformat()
    try:
        return dt.date.fromisoformat(s).isoformat()
    except ValueError:
        raise BadInput("Enter a valid date")


# ---------------- pages ----------------

# ---------------- safety snapshots: a full copy of the database after EVERY change ----------------
SNAP_DIR = os.path.join(BASE, "data", "snapshots")
SNAP_KEEP = 200          # the last 200 changes are kept, so you can go back to any of them

def snapshot():
    try:
        os.makedirs(SNAP_DIR, exist_ok=True)
        name = f"shop-{dt.datetime.now():%Y%m%d-%H%M%S-%f}.db"
        src = sqlite3.connect(DB_PATH); dst = sqlite3.connect(os.path.join(SNAP_DIR, name))
        src.backup(dst); dst.close(); src.close()
        files = sorted(f for f in os.listdir(SNAP_DIR) if f.endswith(".db"))
        for old in files[:-SNAP_KEEP]:
            os.remove(os.path.join(SNAP_DIR, old))
    except Exception as e:
        print("Snapshot failed:", e)

@app.after_request
def _snapshot_after_change(resp):
    if request.method in ("POST", "PUT", "DELETE") and request.path.startswith("/api/") and resp.status_code == 200:
        snapshot()
    return resp

@app.get("/")
def home():
    return send_from_directory(app.static_folder, "index.html")

def render_bill(bid, copy="original", saved=False):
    b = db().execute("SELECT * FROM bills WHERE id=?", (bid,)).fetchone()
    if not b:
        abort(404)
    items = [dict(r) for r in db().execute("SELECT * FROM bill_items WHERE bill_id=? ORDER BY sl", (bid,))]
    pages = [items[i:i + ROWS_PER_PAGE] for i in range(0, len(items), ROWS_PER_PAGE)] or [[]]
    d = b["date"]
    return render_template(
        "print.html", shop=SHOP, b=b, pages=pages, rows=ROWS_PER_PAGE, saved=saved,
        date=f"{d[8:10]}/{d[5:7]}/{d[:4]}", words=amount_words(b["total"]), copy=copy.upper())

@app.get("/bill/<int:bid>/print")
def print_bill(bid):
    return render_bill(bid, request.args.get("copy", "original"))

# ---------------- PDF downloads (one bill, or a whole month / year) ----------------
def _pdf_support():
    try:
        import pdf_bill
        return pdf_bill
    except ImportError:
        raise BadInput("PDF download needs one extra component. Close the software, then run:  venv/bin/pip install reportlab  "
                       "(Windows: venv\\Scripts\\pip install reportlab) and start it again.")

def _bill_data(bid):
    c = db()
    b = c.execute("SELECT * FROM bills WHERE id=?", (bid,)).fetchone()
    items = [dict(r) for r in c.execute("SELECT * FROM bill_items WHERE bill_id=? ORDER BY sl", (bid,))]
    return b, items

def _pdf_name(b):
    return re.sub(r"[^A-Za-z0-9._-]+", "-", b["number"]).strip("-") + ("-CANCELLED" if b["status"] == "void" else "")

@app.get("/bill/<int:bid>/pdf")
def bill_pdf(bid):
    import io
    pdf = _pdf_support()
    b, items = _bill_data(bid)
    if not b:
        abort(404)
    data = pdf.bills_pdf(SHOP, [(b, items)], ROWS_PER_PAGE, indian, amount_words,
                         request.args.get("copy", "original").upper())
    return send_file(io.BytesIO(data), mimetype="application/pdf", as_attachment=not request.args.get("view"),
                     download_name=_pdf_name(b) + ".pdf")

@app.get("/api/bills/pdf")
def bills_pdf_range():
    """All bills between from and to (cancelled ones included, marked CANCELLED), oldest first.
    Default: one combined PDF. With zip=1: a ZIP holding one PDF per bill."""
    import io, zipfile
    pdf = _pdf_support()
    frm, to = valid_date(request.args.get("from")), valid_date(request.args.get("to"))
    ids = [r["id"] for r in db().execute("SELECT id FROM bills WHERE date BETWEEN ? AND ? ORDER BY date, id", (frm, to))]
    if not ids:
        raise BadInput("There are no bills in this period")
    data = [_bill_data(i) for i in ids]
    label = frm[:7] if frm[:7] == to[:7] and frm[8:] == "01" else f"{frm}-to-{to}"
    if request.args.get("zip"):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            used = set()
            for b, items in data:
                name = _pdf_name(b) + ".pdf"
                if name in used:                       # two custom bills may share a number
                    name = f"{_pdf_name(b)}__{b['id']}.pdf"
                used.add(name)
                z.writestr(name, pdf.bills_pdf(SHOP, [(b, items)], ROWS_PER_PAGE, indian, amount_words))
        buf.seek(0)
        return send_file(buf, mimetype="application/zip", as_attachment=True, download_name=f"bills-{label}.zip")
    out = pdf.bills_pdf(SHOP, data, ROWS_PER_PAGE, indian, amount_words)
    return send_file(io.BytesIO(out), mimetype="application/pdf", as_attachment=True, download_name=f"bills-{label}.pdf")

# ---------------- permanent copies + backups ----------------
COPIES_DIR = os.path.join(BASE, "data", "bill_copies")
BACKUP_DIR = os.path.join(BASE, "data", "backups")

def save_copy(bid, suffix=""):
    """Write a frozen, printable HTML copy of the bill to data/bill_copies/<year>/. Never overwritten by edits."""
    try:
        b = db().execute("SELECT fy, number, bill_type FROM bills WHERE id=?", (bid,)).fetchone()
        folder = os.path.join(COPIES_DIR, b["fy"])
        os.makedirs(folder, exist_ok=True)
        name = _copy_base(b["number"], b["bill_type"], bid) + suffix + ".html"
        with open(os.path.join(folder, name), "w", encoding="utf-8") as f:
            f.write(render_bill(bid, saved=True))
    except Exception as e:  # never block billing because of a copy problem
        print("Could not save bill copy:", e)

def daily_backup():
    """One database backup per day in data/backups/ (latest of the day wins); keeps the last 90 days."""
    try:
        os.makedirs(BACKUP_DIR, exist_ok=True)
        src = sqlite3.connect(DB_PATH)
        dst = sqlite3.connect(os.path.join(BACKUP_DIR, f"shop-{dt.date.today()}.db"))
        src.backup(dst); dst.close(); src.close()
        for old in sorted(os.listdir(BACKUP_DIR))[:-90]:
            os.remove(os.path.join(BACKUP_DIR, old))
    except Exception as e:
        print("Backup failed:", e)

# ---------------- lists for autocomplete ----------------
@app.get("/api/lists")
def lists():
    c = db()
    return jsonify(
        items=[dict(r) for r in c.execute("SELECT name, rate FROM items ORDER BY name")],
        customers=[dict(r) for r in c.execute("SELECT name, address FROM customers ORDER BY name")])

# ---------------- bills ----------------
@app.post("/api/bills")
def create_bill():
    d = request.get_json(force=True) or {}
    date = valid_date(d.get("date"))
    items = [i for i in (d.get("items") or []) if str(i.get("description") or "").strip()]
    if not items:
        raise BadInput("Add at least one item with a description")
    if len(items) > ROWS_PER_PAGE:
        raise BadInput(f"This bill has reached its limit of {ROWS_PER_PAGE} items. Please save it and make another bill.")
    lines = []
    for n, i in enumerate(items, 1):
        desc = " ".join(str(i["description"]).split())
        if len(desc) > DESC_MAX:
            raise BadInput(f"Line {n}: description is too long (maximum {DESC_MAX} characters)")
        qty = num(i.get("qty"), f"Line {n} quantity", 0, MAX_QTY, 3)
        rate = num(i.get("rate"), f"Line {n} rate", 0, MAX_MONEY)
        if qty <= 0:
            raise BadInput(f"Line {n}: quantity must be more than 0")
        amt = round(qty * rate, 2)
        if amt > MAX_MONEY:
            raise BadInput(f"Line {n}: amount is too large")
        lines.append((n, desc, qty, rate, amt))
    subtotal = round(sum(l[4] for l in lines), 2)
    if subtotal > MAX_MONEY:
        raise BadInput("Bill total is too large")
    pct = num(d.get("discount_pct"), "Discount %", 0, 100)
    if pct:
        discount = round(subtotal * pct / 100, 2)
    else:
        discount = num(d.get("discount"), "Discount", 0, subtotal)
    total = round(subtotal - discount, 2)
    pays = []
    for p in d.get("payments") or []:
        if p.get("mode") == "Credit":      # sold on credit: nothing received, so nothing is recorded; it stays as balance due
            continue
        amt = num(p.get("amount"), "Payment amount")
        if amt <= 0:
            continue
        if p.get("mode") not in BILL_MODES:
            raise BadInput("Choose a payment mode for each payment")
        pays.append((p["mode"], amt, " ".join(str(p.get("ref") or "").split())[:60]))
    if round(sum(p[1] for p in pays), 2) > total + 0.001:
        raise BadInput("Payments add up to more than the bill total")

    btype = "custom" if d.get("bill_type") == "custom" else "standard"
    custom_no = " ".join(str(d.get("invoice_no") or "").split())
    if btype == "custom":
        if not custom_no:
            raise BadInput("Enter the invoice number for this order bill")
        if not re.fullmatch(ALNUM_RE, custom_no):
            raise BadInput(f"Invoice number: {ALNUM_MSG}")
        if len(custom_no) > INVNO_MAX:
            raise BadInput(f"Invoice number is too long (maximum {INVNO_MAX} characters)")
    name = " ".join(str(d.get("bill_name") or "").split())
    if len(name) > NAME_MAX:
        raise BadInput(f"Customer name is too long (maximum {NAME_MAX} characters)")
    addr = str(d.get("bill_address") or "").strip()[:ADDR_MAX]
    ship_name = " ".join(str(d.get("ship_name") or "").split())
    if len(ship_name) > NAME_MAX:
        raise BadInput(f"Shipped-to name is too long (maximum {NAME_MAX} characters)")
    ship_addr = str(d.get("ship_address") or "").strip()[:ADDR_MAX]
    fy = fy_of(date)
    c = db()
    c.execute("BEGIN IMMEDIATE")
    try:
        if btype == "custom":
            seq, number = None, custom_no      # custom numbers never disturb the automatic series
        else:
            m = c.execute("SELECT MAX(seq) m FROM bills WHERE fy=?", (fy,)).fetchone()["m"]
            seq = m + 1 if m else FIRST_NUMBER
            number = f"GST/{fy}/S/{seq}"
        bid = c.execute(
            "INSERT INTO bills(fy,seq,number,date,bill_name,bill_address,ship_name,ship_address,subtotal,discount,discount_pct,total,bill_type)"
            " VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (fy, seq, number, date, name, addr, ship_name, ship_addr, subtotal, discount, pct, total, btype)).lastrowid
        for n, desc, qty, rate, amt in lines:
            c.execute("INSERT INTO bill_items(bill_id,sl,description,qty,rate,amount) VALUES(?,?,?,?,?,?)",
                      (bid, n, desc, qty, rate, amt))
            c.execute("INSERT INTO items(name,rate) VALUES(?,?) ON CONFLICT(name) DO UPDATE SET rate=excluded.rate",
                      (desc, rate))
        if name:
            c.execute("INSERT INTO customers(name,address) VALUES(?,?) ON CONFLICT(name) DO UPDATE SET "
                      "address=CASE WHEN excluded.address<>'' THEN excluded.address ELSE address END", (name, addr))
        for mode, amt, ref in pays:
            c.execute("INSERT INTO payments(date,bill_id,amount,mode,note) VALUES(?,?,?,?,?)",
                      (date, bid, amt, mode, ref))
        c.execute("COMMIT")
    except sqlite3.IntegrityError:
        c.execute("ROLLBACK")
        raise BadInput(f"Invoice number {number} is already used by another bill")
    except Exception:
        c.execute("ROLLBACK"); raise
    save_copy(bid)
    daily_backup()
    return jsonify(id=bid, number=number)

BILL_SQL = ("SELECT b.*, COALESCE((SELECT SUM(amount) FROM payments p WHERE p.bill_id=b.id),0) AS paid FROM bills b ")

@app.get("/api/bills")
def list_bills():
    q, frm, to = request.args.get("q", "").strip(), request.args.get("from"), request.args.get("to")
    where, args = [], []
    if q:
        where.append("(b.number LIKE ? OR b.bill_name LIKE ? OR CAST(b.seq AS TEXT)=?)")
        args += [f"%{q}%", f"%{q}%", q]
    if frm:
        where.append("b.date>=?"); args.append(frm)
    if to:
        where.append("b.date<=?"); args.append(to)
    sql = BILL_SQL + ("WHERE " + " AND ".join(where) + " " if where else "") + "ORDER BY b.date DESC, b.id DESC LIMIT 500"
    rows = []
    for r in db().execute(sql, args):
        r = dict(r); r["balance"] = round(r["total"] - r["paid"], 2) if r["status"] == "active" else 0
        rows.append(r)
    by = {}
    for r in db().execute("SELECT bill_id, mode, SUM(amount) t FROM payments GROUP BY bill_id, mode"):
        by.setdefault(r["bill_id"], []).append(f"{r['mode']} {indian(r['t'])}")
    for r in rows:
        parts = list(by.get(r["id"], []))
        if r["status"] == "active" and r["balance"] > 0.004:
            parts.append(f"Credit {indian(r['balance'])}")
        r["modes"] = " + ".join(parts)
    return jsonify(rows)

def _copy_base(number, bill_type, bid):
    safe = re.sub(r"[^A-Za-z0-9._-]+", "-", number).strip("-") or "bill"
    return safe + (f"__{bid}" if bill_type == "custom" else "")

@app.delete("/api/bills/<int:bid>")
def delete_bill(bid):
    c = db()
    b = c.execute("SELECT fy, number, bill_type, status FROM bills WHERE id=?", (bid,)).fetchone()
    if not b:
        raise BadInput("Bill not found")
    if b["status"] != "void":
        raise BadInput("Only a cancelled bill can be deleted. Cancel it first.")
    c.execute("BEGIN")
    try:
        c.execute("DELETE FROM bills WHERE id=?", (bid,))      # items and payments go with it
        c.execute("COMMIT")
    except Exception:
        c.execute("ROLLBACK"); raise
    # Move the saved copies out of the way so the reused number never overwrites them.
    base = _copy_base(b["number"], b["bill_type"], bid)
    src = os.path.join(COPIES_DIR, b["fy"])
    dst = os.path.join(BASE, "data", "deleted_copies", b["fy"])
    stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    for name in (base + ".html", base + "-CANCELLED.html"):
        p = os.path.join(src, name)
        if os.path.exists(p):
            os.makedirs(dst, exist_ok=True)
            os.replace(p, os.path.join(dst, f"{stamp}-{name}"))
    return jsonify(ok=True)

@app.post("/api/bills/<int:bid>/void")
def void_bill(bid):
    c = db()
    if not c.execute("SELECT 1 FROM bills WHERE id=?", (bid,)).fetchone():
        return err("Bill not found", 404)
    c.execute("BEGIN")
    c.execute("DELETE FROM payments WHERE bill_id=?", (bid,))
    c.execute("UPDATE bills SET status='void' WHERE id=?", (bid,))
    c.execute("COMMIT")
    save_copy(bid, "-CANCELLED")
    return jsonify(ok=True)

# ---------------- payments (money received against a bill) ----------------
@app.post("/api/payments")
def add_payment():
    d = request.get_json(force=True) or {}
    b = db().execute(BILL_SQL + "WHERE b.id=?", (d.get("bill_id"),)).fetchone()
    if not b or b["status"] != "active":
        raise BadInput("Bill not found or cancelled")
    amt = num(d.get("amount"), "Amount received")
    bal = round(b["total"] - b["paid"], 2)
    if amt <= 0 or amt > bal + 0.001:
        raise BadInput(f"Amount must be more than 0 and not more than the balance ({indian(bal)})")
    mode = d.get("mode") or "Cash"
    if mode not in MODES:
        raise BadInput("Choose a payment mode")
    db().execute("INSERT INTO payments(date,bill_id,amount,mode,note) VALUES(?,?,?,?,?)",
                 (valid_date(d.get("date")), b["id"], amt, mode,
                  " ".join(str(d.get("ref") or "").split())[:60]))
    return jsonify(ok=True)

# ---------------- expenses ----------------
@app.get("/api/expenses")
def list_expenses():
    frm, to = request.args.get("from", "0000-00-00"), request.args.get("to", "9999-12-31")
    return jsonify([dict(r) for r in db().execute(
        "SELECT * FROM expenses WHERE date BETWEEN ? AND ? ORDER BY date DESC, id DESC", (frm, to))])

@app.post("/api/expenses")
def add_expense():
    d = request.get_json(force=True) or {}
    amt = num(d.get("amount"), "Amount")
    cat = " ".join(str(d.get("category") or "").split())
    if amt <= 0 or not cat:
        raise BadInput("Enter a category and an amount")
    if len(cat) > 60:
        raise BadInput("Category is too long (maximum 60 characters)")
    mode = d.get("mode") or "Cash"
    if mode not in MODES:
        raise BadInput("Choose a payment mode")
    db().execute("INSERT INTO expenses(date,category,amount,mode,note) VALUES(?,?,?,?,?)",
                 (valid_date(d.get("date")), cat, amt, mode, " ".join(str(d.get("note") or "").split())[:200]))
    return jsonify(ok=True)

@app.delete("/api/expenses/<int:eid>")
def del_expense(eid):
    db().execute("DELETE FROM expenses WHERE id=?", (eid,))
    return jsonify(ok=True)

# ---------------- accounts ----------------
@app.get("/api/daybook")
def daybook():
    frm, to = request.args.get("from", "0000-00-00"), request.args.get("to", "9999-12-31")
    c = db()
    rows = [dict(r) for r in c.execute(
        "SELECT p.date, 'in' AS kind, ('Received - ' || b.number || CASE WHEN b.bill_name<>'' THEN ' (' || b.bill_name || ')' ELSE '' END || CASE WHEN p.note<>'' THEN ' [' || p.note || ']' ELSE '' END) AS particulars,"
        " p.amount, p.mode, p.id FROM payments p JOIN bills b ON b.id=p.bill_id WHERE b.status='active' AND p.date BETWEEN ? AND ?",
        (frm, to))]
    rows += [dict(r) for r in c.execute(
        "SELECT date, 'out' AS kind, (category || CASE WHEN note<>'' THEN ' - ' || note ELSE '' END) AS particulars,"
        " amount, mode, id FROM expenses WHERE date BETWEEN ? AND ?", (frm, to))]
    rows.sort(key=lambda r: (r["date"], r["kind"] != "in", r["id"]))
    return jsonify(rows)

@app.get("/api/summary")
def summary():
    frm, to = request.args.get("from", "0000-00-00"), request.args.get("to", "9999-12-31")
    c = db()
    s = c.execute("SELECT COUNT(*) n, COALESCE(SUM(total),0) sales, COALESCE(SUM(discount),0) disc "
                  "FROM bills WHERE status='active' AND date BETWEEN ? AND ?", (frm, to)).fetchone()
    rec = {r["mode"]: r["t"] for r in c.execute(
        "SELECT p.mode, SUM(p.amount) t FROM payments p JOIN bills b ON b.id=p.bill_id "
        "WHERE b.status='active' AND p.date BETWEEN ? AND ? GROUP BY p.mode", (frm, to))}
    exp = [dict(r) for r in c.execute(
        "SELECT category, SUM(amount) t FROM expenses WHERE date BETWEEN ? AND ? GROUP BY category ORDER BY t DESC", (frm, to))]
    exp_cash = c.execute("SELECT COALESCE(SUM(amount),0) t FROM expenses WHERE mode='Cash' AND date BETWEEN ? AND ?",
                         (frm, to)).fetchone()["t"]
    out = c.execute("SELECT COALESCE(SUM(b.total - COALESCE(p.paid,0)),0) t FROM bills b LEFT JOIN "
                    "(SELECT bill_id, SUM(amount) paid FROM payments GROUP BY bill_id) p ON p.bill_id=b.id "
                    "WHERE b.status='active'").fetchone()["t"]
    exp_total = round(sum(e["t"] for e in exp), 2)
    return jsonify(bills=s["n"], sales=round(s["sales"], 2), discount=round(s["disc"], 2),
                   received=rec, received_total=round(sum(rec.values()), 2),
                   expenses=exp, expenses_total=exp_total, net=round(s["sales"] - exp_total, 2),
                   cash_movement=round(rec.get("Cash", 0) - exp_cash, 2), outstanding=round(out, 2))

@app.get("/api/outstanding")
def outstanding():
    return jsonify([dict(r) for r in db().execute(
        "SELECT b.bill_name AS name, COUNT(*) bills, ROUND(SUM(b.total - COALESCE(p.paid,0)),2) balance, MIN(b.date) oldest "
        "FROM bills b LEFT JOIN (SELECT bill_id, SUM(amount) paid FROM payments GROUP BY bill_id) p ON p.bill_id=b.id "
        "WHERE b.status='active' AND b.total - COALESCE(p.paid,0) > 0.004 "
        "GROUP BY b.bill_name COLLATE NOCASE ORDER BY balance DESC")])

# ---------------- purchases: vendors, purchases (invoice amounts), vendor payments, ledger ----------------
PURCH_SCHEMA = """
CREATE TABLE IF NOT EXISTS vendors(id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE COLLATE NOCASE,
  gstin TEXT DEFAULT '', address TEXT DEFAULT '', phone TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS shipments(id INTEGER PRIMARY KEY, vendor_id INTEGER NOT NULL REFERENCES vendors(id) ON DELETE CASCADE,
  name TEXT NOT NULL, date TEXT NOT NULL, invoice_no TEXT DEFAULT '', amount REAL DEFAULT 0, note TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS vendor_payment_entries(id INTEGER PRIMARY KEY, vendor_id INTEGER NOT NULL REFERENCES vendors(id) ON DELETE CASCADE,
  date TEXT NOT NULL, amount REAL NOT NULL, mode TEXT DEFAULT 'Cash', reference TEXT DEFAULT '', message TEXT DEFAULT '');
"""
GSTIN_RE = re.compile(r"^\d{2}[A-Z]{5}\d{4}[A-Z][1-9A-Z]Z[0-9A-Z]$")
ALNUM_RE = r"[A-Za-z0-9][A-Za-z0-9 ./_-]*"   # letters and numbers, plus space . / _ - (must start with a letter or number)
ALNUM_MSG = "use only letters, numbers, spaces and - . / _"

def text_field(v, label, maxlen, required=False):
    s = " ".join(str(v or "").split())
    if required and not s:
        raise BadInput(f"{label} is required")
    if len(s) > maxlen:
        raise BadInput(f"{label}: maximum {maxlen} characters")
    return s

def vendor_fields(d):
    name = text_field(d.get("name"), "Vendor name", 60, required=True)
    gst = text_field(d.get("gstin"), "GST number", 15).upper()
    if gst and not GSTIN_RE.match(gst):
        raise BadInput("GST number is not valid. It has 15 characters, for example 29AABFC1610P1ZG")
    addr = text_field(d.get("address"), "Address", 200)
    phone = text_field(d.get("phone"), "Phone number", 20, required=True)
    if not re.fullmatch(r"\d{10}", phone):
        raise BadInput("Phone number must be exactly 10 digits, with no spaces or symbols")
    return name, gst, addr, phone

def purchase_fields(d):
    name = text_field(d.get("name"), "Purchase name", 60, required=True)
    date = valid_date(d.get("date"))
    inv = text_field(d.get("invoice_no"), "Vendor invoice number", 30)
    if inv and not re.fullmatch(ALNUM_RE, inv):
        raise BadInput(f"Vendor invoice number: {ALNUM_MSG}")
    amt = num(d.get("amount"), "Purchase amount")
    if amt <= 0:
        raise BadInput("Enter the purchase amount (more than 0)")
    note = text_field(d.get("note"), "Note", 200)
    return name, date, inv, amt, note

def vendor_totals(vid):
    """Everything bought from the vendor, what has been paid, and what is still due."""
    total = db().execute("SELECT COALESCE(SUM(amount),0) FROM shipments WHERE vendor_id=?", (vid,)).fetchone()[0]
    paid = db().execute("SELECT COALESCE(SUM(amount),0) FROM vendor_payment_entries WHERE vendor_id=?", (vid,)).fetchone()[0]
    return round(total, 2), round(paid, 2), round(total - paid, 2)

@app.get("/api/vendors")
def list_vendors():
    out = []
    for v in db().execute("SELECT * FROM vendors ORDER BY name COLLATE NOCASE").fetchall():
        total, paid, bal = vendor_totals(v["id"])
        d = dict(v); d.update(total=total, paid=paid, balance=bal)
        out.append(d)
    return jsonify(out)

@app.post("/api/vendors")
def add_vendor():
    name, gst, addr, phone = vendor_fields(request.get_json(force=True) or {})
    try:
        vid = db().execute("INSERT INTO vendors(name,gstin,address,phone) VALUES(?,?,?,?)",
                           (name, gst, addr, phone)).lastrowid
    except sqlite3.IntegrityError:
        raise BadInput(f"A vendor named '{name}' already exists")
    return jsonify(id=vid)

@app.put("/api/vendors/<int:vid>")
def edit_vendor(vid):
    if not db().execute("SELECT 1 FROM vendors WHERE id=?", (vid,)).fetchone():
        raise BadInput("Vendor not found")
    name, gst, addr, phone = vendor_fields(request.get_json(force=True) or {})
    try:
        db().execute("UPDATE vendors SET name=?,gstin=?,address=?,phone=? WHERE id=?", (name, gst, addr, phone, vid))
    except sqlite3.IntegrityError:
        raise BadInput(f"A vendor named '{name}' already exists")
    return jsonify(ok=True)

@app.delete("/api/vendors/<int:vid>")
def delete_vendor(vid):
    if not db().execute("SELECT 1 FROM vendors WHERE id=?", (vid,)).fetchone():
        raise BadInput("Vendor not found")
    n = db().execute("SELECT (SELECT COUNT(*) FROM shipments WHERE vendor_id=?) + "
                     "(SELECT COUNT(*) FROM vendor_payment_entries WHERE vendor_id=?)", (vid, vid)).fetchone()[0]
    if n:
        raise BadInput("This vendor has purchases or payments recorded, so it cannot be deleted. "
                       "Delete those purchases and payments first, or use Edit to correct the vendor details.")
    db().execute("DELETE FROM vendors WHERE id=?", (vid,))
    return jsonify(ok=True)

@app.get("/api/vendors/<int:vid>")
def get_vendor(vid):
    v = db().execute("SELECT * FROM vendors WHERE id=?", (vid,)).fetchone()
    if not v:
        raise BadInput("Vendor not found")
    total, paid, bal = vendor_totals(vid)
    # Lists follow the selected financial year; the totals and balance always count every year.
    frm = valid_date(request.args.get("from")) if request.args.get("from") else "0000-01-01"
    to = valid_date(request.args.get("to")) if request.args.get("to") else "9999-12-31"
    purchases = [dict(r) for r in db().execute(
        "SELECT * FROM shipments WHERE vendor_id=? AND date BETWEEN ? AND ? ORDER BY date DESC, id DESC", (vid, frm, to))]
    pays = [dict(r) for r in db().execute(
        "SELECT * FROM vendor_payment_entries WHERE vendor_id=? AND date BETWEEN ? AND ? ORDER BY date DESC, id DESC", (vid, frm, to))]
    return jsonify(vendor=dict(v), total=total, paid=paid, balance=bal, purchases=purchases, payments=pays)

@app.post("/api/shipments")
def add_purchase():
    d = request.get_json(force=True) or {}
    if not db().execute("SELECT 1 FROM vendors WHERE id=?", (d.get("vendor_id"),)).fetchone():
        raise BadInput("Choose a vendor first")
    name, date, inv, amt, note = purchase_fields(d)
    pid = db().execute("INSERT INTO shipments(vendor_id,name,date,invoice_no,amount,note) VALUES(?,?,?,?,?,?)",
                       (d["vendor_id"], name, date, inv, amt, note)).lastrowid
    return jsonify(id=pid)

@app.put("/api/shipments/<int:sid>")
def edit_purchase(sid):
    old = db().execute("SELECT * FROM shipments WHERE id=?", (sid,)).fetchone()
    if not old:
        raise BadInput("Purchase not found")
    name, date, inv, amt, note = purchase_fields(request.get_json(force=True) or {})
    total, paid, _ = vendor_totals(old["vendor_id"])
    if round(total - old["amount"] + amt, 2) < paid - 0.001:
        raise BadInput(f"The vendor has already been paid {indian(paid)}. With this amount the purchases would be less than that. "
                       "Edit or delete payments first.")
    db().execute("UPDATE shipments SET name=?,date=?,invoice_no=?,amount=?,note=? WHERE id=?", (name, date, inv, amt, note, sid))
    return jsonify(ok=True)

@app.delete("/api/shipments/<int:sid>")
def delete_purchase(sid):
    old = db().execute("SELECT * FROM shipments WHERE id=?", (sid,)).fetchone()
    if not old:
        raise BadInput("Purchase not found")
    total, paid, _ = vendor_totals(old["vendor_id"])
    if round(total - old["amount"], 2) < paid - 0.001:
        raise BadInput(f"The vendor has already been paid {indian(paid)}, so this purchase cannot be removed yet. "
                       "Edit or delete payments first.")
    db().execute("DELETE FROM shipments WHERE id=?", (sid,))
    return jsonify(ok=True)

def payment_fields(d, vid, own_amount=0.0):
    amt = num(d.get("amount"), "Amount paid")
    _, _, bal = vendor_totals(vid)
    available = round(bal + own_amount, 2)
    if amt <= 0:
        raise BadInput("Enter the amount paid")
    if amt > available + 0.001:
        raise BadInput(f"Amount is more than the balance still to pay ({indian(available)})")
    mode = d.get("mode") or "Cash"
    if mode not in MODES:
        raise BadInput("Choose a payment mode")
    date = valid_date(d.get("date"))
    ref = text_field(d.get("reference"), "Cheque / UTR / note", 60)
    if ref and not re.fullmatch(ALNUM_RE, ref):
        raise BadInput(f"Cheque / UTR / note: {ALNUM_MSG}")
    message = text_field(d.get("message"), "Message", 200)     # free text: which purchase(s) this pays for
    return amt, mode, date, ref, message

@app.post("/api/vendors/<int:vid>/payments")
def add_vpayment(vid):
    if not db().execute("SELECT 1 FROM vendors WHERE id=?", (vid,)).fetchone():
        raise BadInput("Vendor not found")
    amt, mode, date, ref, message = payment_fields(request.get_json(force=True) or {}, vid)
    pid = db().execute("INSERT INTO vendor_payment_entries(vendor_id,date,amount,mode,reference,message) VALUES(?,?,?,?,?,?)",
                       (vid, date, amt, mode, ref, message)).lastrowid
    return jsonify(id=pid)

@app.put("/api/vendor-payments/<int:pid>")
def edit_vpayment(pid):
    old = db().execute("SELECT * FROM vendor_payment_entries WHERE id=?", (pid,)).fetchone()
    if not old:
        raise BadInput("Payment not found")
    amt, mode, date, ref, message = payment_fields(request.get_json(force=True) or {}, old["vendor_id"], old["amount"])
    db().execute("UPDATE vendor_payment_entries SET date=?,amount=?,mode=?,reference=?,message=? WHERE id=?",
                 (date, amt, mode, ref, message, pid))
    return jsonify(ok=True)

@app.delete("/api/vendor-payments/<int:pid>")
def delete_vpayment(pid):
    db().execute("DELETE FROM vendor_payment_entries WHERE id=?", (pid,))
    return jsonify(ok=True)

@app.get("/api/vendors/<int:vid>/ledger")
def vendor_ledger(vid):
    v = db().execute("SELECT * FROM vendors WHERE id=?", (vid,)).fetchone()
    if not v:
        raise BadInput("Vendor not found")
    frm = valid_date(request.args.get("from")) if request.args.get("from") else "0000-01-01"
    to = valid_date(request.args.get("to")) if request.args.get("to") else "9999-12-31"
    c = db()
    opening = round(
        c.execute("SELECT COALESCE(SUM(amount),0) FROM shipments WHERE vendor_id=? AND date<?", (vid, frm)).fetchone()[0]
        - c.execute("SELECT COALESCE(SUM(amount),0) FROM vendor_payment_entries WHERE vendor_id=? AND date<?", (vid, frm)).fetchone()[0], 2)
    rows = []
    for r in c.execute("SELECT id,date,name,invoice_no,amount FROM shipments WHERE vendor_id=? AND date BETWEEN ? AND ?", (vid, frm, to)):
        part = f"Purchase: {r['name']}" + (f" (invoice {r['invoice_no']})" if r["invoice_no"] else "")
        rows.append({"date": r["date"], "particulars": part, "type": "Purchase", "vch": f"P{r['id']}",
                     "debit": 0.0, "credit": r["amount"], "_k": 0, "_id": r["id"]})
    for r in c.execute("SELECT id,date,amount,mode,reference,message FROM vendor_payment_entries WHERE vendor_id=? AND date BETWEEN ? AND ?", (vid, frm, to)):
        part = f"Paid by {r['mode']}" + (f" - {r['reference']}" if r["reference"] else "") + (f" ({r['message']})" if r["message"] else "")
        rows.append({"date": r["date"], "particulars": part, "type": "Payment", "vch": f"V{r['id']}",
                     "debit": r["amount"], "credit": 0.0, "_k": 1, "_id": r["id"]})
    rows.sort(key=lambda x: (x["date"], x["_k"], x["_id"]))
    running = opening
    for r in rows:
        running = round(running + r["credit"] - r["debit"], 2)
        r["balance"] = running
        del r["_k"], r["_id"]
    return jsonify(vendor=v["name"], from_=frm if request.args.get("from") else "", to=to if request.args.get("to") else "",
                   opening=opening, rows=rows, closing=running,
                   debit_total=round(sum(r["debit"] for r in rows), 2), credit_total=round(sum(r["credit"] for r in rows), 2))

# ---------------- shop name (for printed pages) + customer ledger ----------------
@app.get("/api/shop")
def shop_info():
    return jsonify(name=SHOP.get("name", ""), address=SHOP.get("address", ""))

@app.get("/api/customers/ledger")
def customer_ledger():
    """What a customer owes: every active bill (Dr) against the money received for it (Cr), with a running balance."""
    name = " ".join(str(request.args.get("name") or "").split())
    frm = valid_date(request.args.get("from")) if request.args.get("from") else "0000-01-01"
    to = valid_date(request.args.get("to")) if request.args.get("to") else "9999-12-31"
    c = db()
    NM = "b.bill_name = ? COLLATE NOCASE AND b.status = 'active'"
    opening = round(
        c.execute(f"SELECT COALESCE(SUM(b.total),0) FROM bills b WHERE {NM} AND b.date < ?", (name, frm)).fetchone()[0]
        - c.execute(f"SELECT COALESCE(SUM(p.amount),0) FROM payments p JOIN bills b ON b.id=p.bill_id WHERE {NM} AND p.date < ?",
                    (name, frm)).fetchone()[0], 2)
    rows = []
    for r in c.execute(f"SELECT b.id, b.date, b.number, b.total FROM bills b WHERE {NM} AND b.date BETWEEN ? AND ?", (name, frm, to)):
        rows.append({"date": r["date"], "particulars": "Bill " + r["number"], "type": "Bill", "vch": r["number"],
                     "debit": r["total"], "credit": 0.0, "_k": 0, "_id": r["id"]})
    for r in c.execute(f"SELECT p.id, p.date, p.amount, p.mode, p.note, b.number FROM payments p JOIN bills b ON b.id=p.bill_id "
                       f"WHERE {NM} AND p.date BETWEEN ? AND ?", (name, frm, to)):
        part = f"Received by {r['mode']}" + (f" - {r['note']}" if r["note"] else "") + f" ({r['number']})"
        rows.append({"date": r["date"], "particulars": part, "type": "Receipt", "vch": f"R{r['id']}",
                     "debit": 0.0, "credit": r["amount"], "_k": 1, "_id": r["id"]})
    rows.sort(key=lambda x: (x["date"], x["_k"], x["_id"]))
    running = opening
    for r in rows:
        running = round(running + r["debit"] - r["credit"], 2)
        r["balance"] = running
        del r["_k"], r["_id"]
    return jsonify(customer=name or "Walk-in", opening=opening, rows=rows, closing=running,
                   debit_total=round(sum(r["debit"] for r in rows), 2), credit_total=round(sum(r["credit"] for r in rows), 2))

# ---------------- Excel export (month-end / for the CA) ----------------
@app.get("/api/export.xlsx")
def export_xlsx():
    import io
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill
    frm, to = request.args.get("from") or "0000-00-00", request.args.get("to") or "9999-12-31"
    c = db()
    D = lambda x: dt.date.fromisoformat(x)
    wb = Workbook()

    def fill(ws, headers, rows, widths, money=(), dates=()):
        ws.append(headers)
        for cell in ws[1]:
            cell.font = Font(bold=True, color="FFFFFF"); cell.fill = PatternFill("solid", fgColor="245F96")
        for r in rows:
            ws.append(r)
        for i, w in enumerate(widths):
            ws.column_dimensions[chr(65 + i)].width = w
        for col in money:
            for cell in ws[col][1:]:
                cell.number_format = "#,##0.00"
        for col in dates:
            for cell in ws[col][1:]:
                cell.number_format = "DD/MM/YYYY"
        ws.freeze_panes = "A2"

    # Summary
    s = summary().get_json()
    ws = wb.active; ws.title = "Summary"
    ws.column_dimensions["A"].width = 34; ws.column_dimensions["B"].width = 18
    rows = [("Period", f"{frm if frm[0] != '0' else 'start'} to {to if to[0] != '9' else 'today'}"), ("Bills (active)", s["bills"]),
            ("Total sales", s["sales"]), ("Discount given", s["discount"]), ("", ""), ("Money received", "")]
    rows += [(f"   {m}", v) for m, v in s["received"].items()]
    rows += [("   Total received", s["received_total"]), ("", ""), ("Expenses", "")]
    rows += [(f"   {e['category']}", e["t"]) for e in s["expenses"]]
    rows += [("   Total expenses", s["expenses_total"]), ("", ""), ("Sales minus expenses", s["net"]),
             ("Owed by customers (all time)", s["outstanding"])]
    for r in rows:
        ws.append(r)
    for row in ws.iter_rows(min_col=2, max_col=2):
        if isinstance(row[0].value, float):
            row[0].number_format = "#,##0.00"
    for row in ws.iter_rows(min_col=1, max_col=1):
        if row[0].value in ("Money received", "Expenses", "Total sales", "Sales minus expenses"):
            row[0].font = Font(bold=True)

    # Sales (one row per bill)
    paid = {r["bill_id"]: r["t"] for r in c.execute("SELECT bill_id, SUM(amount) t FROM payments GROUP BY bill_id")}
    bymode = {}
    for r in c.execute("SELECT bill_id, mode, SUM(amount) t FROM payments GROUP BY bill_id, mode"):
        bymode.setdefault(r["bill_id"], []).append(f"{r['mode']} {indian(r['t'])}")
    bills = c.execute("SELECT * FROM bills WHERE date BETWEEN ? AND ? ORDER BY date, id", (frm, to)).fetchall()
    rows = []
    for b in bills:
        act = b["status"] == "active"; rec = paid.get(b["id"], 0)
        due = round(b["total"] - rec, 2) if act else 0
        rows.append([b["number"], D(b["date"]), b["bill_name"] or "Walk-in", b["subtotal"], b["discount"], b["total"], rec,
                     due, "Active" if act else "Cancelled",
                     " + ".join(bymode.get(b["id"], []) + ([f"Credit {indian(due)}"] if due > 0.004 else [])),
                     "Order" if b["bill_type"] == "custom" else "Standard"])
    ws = wb.create_sheet("Sales")
    fill(ws, ["Invoice no.", "Date", "Customer", "Sub-total", "Discount", "Net total", "Received", "Balance", "Status", "Paid by", "Bill type"],
         rows, [22, 12, 28, 13, 12, 13, 13, 13, 12, 34, 11], money="DEFGH", dates="B")
    n = len(rows) + 1
    ws.append(["Total (active bills)", "", "", *[f'=SUMIF($I$2:$I${n},"Active",{col}2:{col}{n})' for col in "DEFGH"]])
    for cell in ws[n + 1]:
        cell.font = Font(bold=True)
        if cell.column_letter in "DEFGH":
            cell.number_format = "#,##0.00"

    # Items (one row per line)
    rows = [[r["number"], D(r["date"]), r["bill_name"] or "Walk-in", r["sl"], r["description"], r["qty"], r["rate"], r["amount"],
             "Active" if r["status"] == "active" else "Cancelled"] for r in c.execute(
        "SELECT b.number, b.date, b.bill_name, b.status, i.* FROM bill_items i JOIN bills b ON b.id=i.bill_id "
        "WHERE b.date BETWEEN ? AND ? ORDER BY b.date, b.id, i.sl", (frm, to))]
    fill(wb.create_sheet("Items"), ["Invoice no.", "Date", "Customer", "Sl", "Description", "Qty", "Rate", "Amount", "Status"],
         rows, [22, 12, 28, 6, 40, 8, 12, 13, 12], money="GH", dates="B")

    # Payments
    rows = [[D(r["date"]), r["number"], r["bill_name"] or "Walk-in", r["mode"], r["amount"], r["note"]] for r in c.execute(
        "SELECT p.*, b.number, b.bill_name FROM payments p JOIN bills b ON b.id=p.bill_id "
        "WHERE b.status='active' AND p.date BETWEEN ? AND ? ORDER BY p.date, p.id", (frm, to))]
    fill(wb.create_sheet("Payments"), ["Date", "Invoice no.", "Customer", "Mode", "Amount", "Cheque no. / reference"],
         rows, [12, 22, 28, 10, 13, 26], money="E", dates="A")

    # Expenses
    rows = [[D(r["date"]), r["category"], r["note"], r["mode"], r["amount"]] for r in c.execute(
        "SELECT * FROM expenses WHERE date BETWEEN ? AND ? ORDER BY date, id", (frm, to))]
    fill(wb.create_sheet("Expenses"), ["Date", "Category", "Note", "Paid by", "Amount"], rows, [12, 20, 34, 10, 13], money="E", dates="A")

    # Purchases (one row per purchase, the invoice amount)
    rows = [[D(r["date"]), r["vendor"], r["name"], r["invoice_no"], r["amount"], r["note"]] for r in c.execute(
        "SELECT s.date, v.name vendor, s.name, s.invoice_no, s.amount, s.note FROM shipments s "
        "JOIN vendors v ON v.id=s.vendor_id WHERE s.date BETWEEN ? AND ? ORDER BY s.date, s.id", (frm, to))]
    fill(wb.create_sheet("Purchases"), ["Date", "Vendor", "Purchase", "Vendor invoice no.", "Amount", "Note"],
         rows, [12, 28, 24, 18, 13, 30], money="E", dates="A")
    # Payments made to vendors (one row per payment; the message says which purchase(s) it covers)
    rows = [[D(r["date"]), r["vendor"], r["mode"], r["amount"], r["reference"], r["message"]] for r in c.execute(
        "SELECT p.date, v.name vendor, p.mode, p.amount, p.reference, p.message FROM vendor_payment_entries p "
        "JOIN vendors v ON v.id=p.vendor_id WHERE p.date BETWEEN ? AND ? ORDER BY p.date, p.id", (frm, to))]
    fill(wb.create_sheet("Vendor payments"), ["Date", "Vendor", "Mode", "Amount", "Cheque / UTR", "Message (which purchase)"],
         rows, [12, 28, 10, 13, 22, 40], money="D", dates="A")

    buf = io.BytesIO(); wb.save(buf); buf.seek(0)
    name = f"bills-{request.args.get('from') or 'all'}-to-{request.args.get('to') or 'all'}.xlsx"
    return send_file(buf, as_attachment=True, download_name=name,
                     mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")

# ---------------- backup ----------------
@app.get("/api/backup")
def backup():
    tmp = tempfile.NamedTemporaryFile(delete=False, suffix=".db"); tmp.close()
    dst = sqlite3.connect(tmp.name); db().backup(dst); dst.close()

    @after_this_request
    def _rm(resp):
        try: os.remove(tmp.name)
        except OSError: pass
        return resp
    return send_file(tmp.name, as_attachment=True, download_name=f"shop-backup-{dt.date.today()}.db")

init()
daily_backup()
snapshot()
if __name__ == "__main__":
    app.run(HOST, PORT)
