"""Automatic cloud backup (disaster recovery) for the billing software. Uses only the Python standard library.

WHAT IT DOES
  After every change (new bill, payment, purchase ...) the software calls request_sync(). A background worker then
  sends a safe, checked copy of the database to the cloud drive you chose, a few seconds later:
      latest/shop.db            always the newest copy
      daily/shop-YYYY-MM-DD.db  one copy per day (so a mistake made today can be undone from yesterday's copy)
      latest/config.json        your shop details (needed to rebuild on a new computer)
      bill_copies/ ...          the saved copy of every printed bill
  Nothing in the cloud is ever deleted by this software.

IF THE INTERNET IS OFF
  The send simply fails and is remembered. The worker retries every minute or so. When the internet is back the newest
  copy goes up automatically. (Because the whole database is sent each time, there is no queue of old changes to lose:
  one successful send brings the cloud fully up to date.) Closing and reopening the software does not lose the "still
  to send" flag either.

WHERE TO SEND  (data/cloud.json, written by the Backup & Restore screen or by setup-cloud-backup.sh)
  {"type": "rclone", "where": "clarion-gdrive:ClarionBilling"}   Google Drive, Dropbox, OneDrive, MEGA ... through rclone
  {"type": "folder", "where": "/home/me/Dropbox/ClarionBilling"}  any folder, e.g. one that a desktop sync app uploads
"""
import datetime as dt
import hashlib
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time

BASE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(BASE, "data")
DB_PATH = os.path.join(DATA, "shop.db")
CFG_PATH = os.path.join(DATA, "cloud.json")
STATE_PATH = os.path.join(DATA, "cloud_state.json")
CONFIG_JSON = os.path.join(BASE, "config.json")
DIRS = {"bill_copies": os.path.join(DATA, "bill_copies"),
        "deleted_copies": os.path.join(DATA, "deleted_copies"),
        "before_restore": os.path.join(DATA, "before_restore")}

DEBOUNCE = 3            # seconds to wait after the last change, so a burst of changes is sent once
RETRY_STEP = 60         # while the internet is off, try again after a minute, then 2, 3 ... up to RETRY_MAX
RETRY_MAX = 300
FLAGS = ["--contimeout", "15s", "--timeout", "60s", "--retries", "2", "--low-level-retries", "3", "--stats", "0"]
OFFLINE_WORDS = re.compile(r"no such host|dial tcp|network is unreachable|i/o timeout|connection refused|timed out|timeout|"
                           r"temporary failure in name resolution|no route to host|connection reset|unexpected EOF|"
                           r"TLS handshake|context deadline|server misbehaving|lookup .* on", re.I)
REMOTE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.\- ]*:[^\x00\r\n]*$")
CLOUD_NAME_RE = re.compile(r"^(latest/shop\.db|latest/config\.json|daily/shop-\d{4}-\d{2}-\d{2}\.db|before_restore/[\w.\-]+\.db)$")


class SyncError(Exception):
    """kind: 'offline' (will be retried quietly), 'setup' (needs the person to do something), 'error'."""
    def __init__(self, msg, kind="error"):
        super().__init__(msg)
        self.kind = kind


def _classify(msg):
    return "offline" if OFFLINE_WORDS.search(msg or "") else "error"


# ----------------------------------------------------------------------------------------------- targets
class FolderTarget:
    kind = "folder"

    def __init__(self, root):
        self.root = root

    def label(self):
        return self.root

    def _full(self, rel):
        return os.path.join(self.root, *[p for p in rel.split("/") if p])

    def _ready(self):
        if not os.path.isdir(os.path.dirname(self.root.rstrip("/")) or "/"):
            raise SyncError("The backup folder is not available (is the drive or sync folder there?). Will retry.", "offline")
        os.makedirs(self.root, exist_ok=True)

    def put(self, src, rel):
        try:
            self._ready()
            dst = self._full(rel)
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            part = dst + ".part"
            shutil.copyfile(src, part)
            os.replace(part, dst)                      # never leaves a half-written file behind
        except SyncError:
            raise
        except (FileNotFoundError, NotADirectoryError) as e:
            raise SyncError(f"The backup folder is not available: {e}", "offline")
        except OSError as e:
            raise SyncError(f"Could not write to the backup folder: {e}")

    def put_dir(self, srcdir, rel):
        for root, _, files in os.walk(srcdir):
            sub = os.path.relpath(root, srcdir)
            for f in files:
                src = os.path.join(root, f)
                r = "/".join(p for p in (rel, "" if sub == "." else sub.replace(os.sep, "/"), f) if p)
                dst = self._full(r)
                try:
                    if os.path.exists(dst) and os.path.getsize(dst) == os.path.getsize(src) and os.path.getmtime(dst) >= os.path.getmtime(src):
                        continue
                except OSError:
                    pass
                self.put(src, r)

    def list(self, rel):
        try:
            self._ready()
            d = self._full(rel)
            return sorted(f for f in os.listdir(d) if os.path.isfile(os.path.join(d, f)) and not f.endswith(".part")) if os.path.isdir(d) else []
        except SyncError:
            raise
        except OSError as e:
            raise SyncError(f"Could not read the backup folder: {e}")

    def get(self, rel, dst):
        try:
            shutil.copyfile(self._full(rel), dst)
        except FileNotFoundError:
            raise SyncError("That backup was not found in the folder.")
        except OSError as e:
            raise SyncError(f"Could not read the backup: {e}")


class RcloneTarget:
    """Google Drive, Dropbox, OneDrive, MEGA, Backblaze ... through the free 'rclone' program (set up once)."""
    kind = "rclone"

    def __init__(self, remote):
        self.remote = remote

    def label(self):
        return self.remote

    def _path(self, rel):
        b = self.remote
        return b + rel if b.endswith((":", "/")) else b + "/" + rel

    def _run(self, args, timeout=180):
        try:
            p = subprocess.run(["rclone"] + args + FLAGS, capture_output=True, text=True, timeout=timeout)
        except FileNotFoundError:
            raise SyncError("rclone is not installed yet. Run setup-cloud-backup.sh once.", "setup")
        except subprocess.TimeoutExpired:
            raise SyncError("The cloud did not answer in time (the internet may be off or very slow). Will retry.", "offline")
        if p.returncode != 0:
            lines = (p.stderr or p.stdout or "").strip().splitlines()
            msg = lines[-1] if lines else f"rclone stopped with code {p.returncode}"
            if "didn't find section" in msg or "not found in config" in msg:
                raise SyncError("This cloud account is not set up in rclone. Run setup-cloud-backup.sh once.", "setup")
            raise SyncError(msg[:300], _classify(msg))
        return p.stdout

    def put(self, src, rel):
        self._run(["copyto", src, self._path(rel)])

    def put_dir(self, srcdir, rel):
        self._run(["copy", srcdir, self._path(rel)], timeout=600)

    def list(self, rel):
        try:
            out = self._run(["lsf", "--files-only", self._path(rel)])
        except SyncError as e:
            if "not found" in str(e).lower():
                return []
            raise
        return sorted(l.strip() for l in out.splitlines() if l.strip())

    def get(self, rel, dst):
        self._run(["copyto", self._path(rel), dst])


# ----------------------------------------------------------------------------------------------- settings
def load_cfg():
    try:
        with open(CFG_PATH, encoding="utf-8") as f:
            c = json.load(f)
        return c if c.get("type") in ("rclone", "folder") and c.get("where") else None
    except (OSError, ValueError):
        return None


def get_target():
    c = load_cfg()
    if not c:
        return None
    return RcloneTarget(c["where"]) if c["type"] == "rclone" else FolderTarget(c["where"])


def _atomic_json(path, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, indent=1)
    os.replace(tmp, path)


def save_config(kind, where):
    where = (where or "").strip()
    if kind == "rclone":
        if not REMOTE_RE.match(where) or where.startswith("-"):
            raise ValueError("Type the cloud name exactly as set up, for example  clarion-gdrive:ClarionBilling")
    elif kind == "folder":
        if not os.path.isabs(where) or "\x00" in where:
            raise ValueError("Type the full folder path, for example  /home/yourname/Dropbox/ClarionBilling")
        if not os.path.isdir(os.path.dirname(where.rstrip("/")) or "/"):
            raise ValueError("The parent of that folder does not exist on this computer")
    else:
        raise ValueError("Choose how the backup should be stored")
    _atomic_json(CFG_PATH, {"type": kind, "where": where})
    with _lock:                                        # new place: send everything again, from scratch
        _state.update(last_hash=None, sigs={}, last_error="", fail_count=0, offline=False, error_kind="", verified=False)
        _state["seq"] = _state.get("synced_seq", 0) + 1
        _save_state()
    global _next_try
    _next_try = 0.0
    _wake.set()


# ----------------------------------------------------------------------------------------------- state
_lock = threading.RLock()
_sync_lock = threading.Lock()
_wake = threading.Event()
_state = {"seq": 0, "synced_seq": 0, "last_ok": "", "last_attempt": "", "last_error": "", "error_kind": "",
          "fail_count": 0, "offline": False, "last_hash": None, "sigs": {}}
_started = False
_last_request = 0.0
_next_try = 0.0          # the worker will not try again before this time (while waiting after a failure)


def _load_state():
    try:
        with open(STATE_PATH, encoding="utf-8") as f:
            _state.update(json.load(f))
    except (OSError, ValueError):
        pass


def _save_state():
    try:
        _atomic_json(STATE_PATH, _state)
    except OSError:
        pass


def _now():
    return dt.datetime.now().isoformat(timespec="seconds")


def request_sync():
    """Called after every change. Cheap: it only marks 'something to send' and wakes the worker."""
    global _last_request
    if not load_cfg():
        return
    with _lock:
        _state["seq"] += 1
        _save_state()
    _last_request = time.time()
    _wake.set()


def status():
    cfg = load_cfg()
    if not cfg:
        return {"configured": False, "state": "not_configured"}
    with _lock:
        s = dict(_state)
    pending = max(0, s["seq"] - s["synced_seq"])
    if s["fail_count"] > 0 and s["last_error"]:
        state = "offline" if s["offline"] else "error"
    elif pending > 0:
        state = "pending"
    elif s["last_ok"]:
        state = "ok"
    else:
        state = "pending"
    return {"configured": True, "state": state, "type": cfg["type"], "where": cfg["where"], "pending": pending,
            "last_ok": s["last_ok"], "last_attempt": s["last_attempt"], "last_error": s["last_error"],
            "error_kind": s["error_kind"], "fail_count": s["fail_count"]}


# ----------------------------------------------------------------------------------------------- the sync itself
def _consistent_copy(dst):
    """A copy taken with SQLite's own backup call (safe while the software is running), then checked."""
    src = sqlite3.connect(DB_PATH, timeout=20)
    out = sqlite3.connect(dst)
    try:
        src.backup(out)
        return out.execute("PRAGMA quick_check").fetchone()[0] == "ok"
    finally:
        out.close(); src.close()


def _sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _dir_sig(path):
    n, newest = 0, 0.0
    for root, _, files in os.walk(path):
        for f in files:
            n += 1
            try:
                newest = max(newest, os.path.getmtime(os.path.join(root, f)))
            except OSError:
                pass
    return f"{n}:{newest:.3f}"


def _bill_count(path):
    try:
        c = sqlite3.connect("file:" + path + "?mode=ro", uri=True)
        try:
            return c.execute("SELECT COUNT(*) FROM bills").fetchone()[0]
        finally:
            c.close()
    except sqlite3.Error:
        return 0


def _cloud_conflict(t, local_db, tmp_dir):
    """Before the very first upload from this computer: never overwrite a cloud copy that holds MORE bills than this
    computer has. (A brand-new or repaired computer starts empty; sending that would wipe the good cloud copy.)"""
    if "shop.db" not in t.list("latest"):
        return None
    cloud = os.path.join(tmp_dir, "cloud.db")
    t.get("latest/shop.db", cloud)
    cb, lb = _bill_count(cloud), _bill_count(local_db)
    if cb > lb:
        return (f"The cloud already holds a backup with {cb} bills, but this computer has only {lb}. To protect the cloud copy, "
                f"nothing was sent. If this is a new or repaired computer, open Backup & restore and restore from the cloud. "
                f"If you really want the cloud copy replaced by this computer's data, use 'Replace the cloud copy'.")
    return None


def resolve_conflict():
    """Called after a restore: check again on the next send."""
    global _next_try
    _next_try = 0.0
    with _lock:
        if _state.get("error_kind") == "conflict":
            _state.update(last_error="", error_kind="", fail_count=0, offline=False, verified=False)
        _state["seq"] = _state.get("synced_seq", 0) + 1
        _save_state()
    _wake.set()


def sync_once(force=False, overwrite=False):
    """Bring the cloud up to date. Returns True on success. Never raises."""
    with _sync_lock:
        t = get_target()
        if t is None:
            return False
        with _lock:
            seq_at_start = _state["seq"]
            _state["last_attempt"] = _now()
        tmp_dir = tempfile.mkdtemp(prefix="cloudsync-", dir=DATA if os.path.isdir(DATA) else None)
        try:
            tmp = os.path.join(tmp_dir, "shop.db")
            if not _consistent_copy(tmp):
                raise SyncError("The database failed its safety check, so it was NOT sent (the last good cloud copy is kept). "
                                "Restore from a recent backup.", "error")
            if not overwrite and not _state.get("verified"):
                msg = _cloud_conflict(t, tmp, tmp_dir)
                if msg:
                    raise SyncError(msg, "conflict")
            digest = _sha(tmp)
            with _lock:
                last_hash, sigs = _state.get("last_hash"), dict(_state.get("sigs") or {})
            if force or digest != last_hash:
                t.put(tmp, "latest/shop.db")
                t.put(tmp, f"daily/shop-{dt.date.today()}.db")
            if os.path.isfile(CONFIG_JSON):
                sig = f"{os.path.getsize(CONFIG_JSON)}:{os.path.getmtime(CONFIG_JSON):.3f}"
                if force or sig != sigs.get("config"):
                    t.put(CONFIG_JSON, "latest/config.json"); sigs["config"] = sig
            for rel, path in DIRS.items():
                if os.path.isdir(path):
                    sig = _dir_sig(path)
                    if force or sig != sigs.get(rel):
                        t.put_dir(path, rel); sigs[rel] = sig
            with _lock:
                _state.update(last_ok=_now(), last_error="", error_kind="", fail_count=0, offline=False,
                              last_hash=digest, sigs=sigs, synced_seq=seq_at_start, verified=True)
                _save_state()
            return True
        except SyncError as e:
            err, kind = str(e), e.kind
        except Exception as e:                          # anything unexpected must not stop the worker
            err, kind = f"Unexpected problem: {e}", "error"
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)
        with _lock:
            _state.update(last_error=err, error_kind=kind, offline=(kind == "offline"),
                          fail_count=_state.get("fail_count", 0) + 1)
            _save_state()
        return False


def _worker():
    global _next_try
    first = True
    while True:
        _wake.wait(2)
        _wake.clear()
        if not load_cfg():
            continue
        with _lock:
            pending = _state["seq"] - _state["synced_seq"]
            fails = _state.get("fail_count", 0)
            waiting_for_person = _state.get("error_kind") == "conflict"
        if waiting_for_person:                          # needs a decision from the owner: do not retry on its own
            continue
        if first:                                       # on start-up: bring the cloud up to date once
            first = False
            pending = max(pending, 1)
        if pending <= 0:
            continue
        now = time.time()
        if now - _last_request < DEBOUNCE or now < _next_try:
            continue
        if sync_once():
            _next_try = 0.0
        else:
            with _lock:
                fails = _state.get("fail_count", 1)
            _next_try = time.time() + min(RETRY_MAX, RETRY_STEP * fails)


def start():
    """Start the background worker (once)."""
    global _started
    if _started:
        return
    _started = True
    _load_state()
    threading.Thread(target=_worker, name="cloud-sync", daemon=True).start()


def sync_now(overwrite=False):
    """The 'Back up now' button: send right away and report."""
    ok = sync_once(force=True, overwrite=overwrite)
    return ok, status()


# ----------------------------------------------------------------------------------------------- test / list / download
def test():
    """Really send a small file and read it back from the listing."""
    t = get_target()
    if t is None:
        return False, "Cloud backup is not set up yet."
    tmp = tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False, encoding="utf-8")
    try:
        tmp.write(f"Clarion billing connection test {_now()}\n"); tmp.close()
        t.put(tmp.name, "connection-test.txt")
        if "connection-test.txt" not in t.list(""):
            return False, "The file was sent but could not be found afterwards. Check the folder name."
        return True, "Connected. A test file was saved in your cloud backup folder."
    except SyncError as e:
        return False, str(e)
    finally:
        try: os.remove(tmp.name)
        except OSError: pass


def list_backups():
    """Backups found in the cloud: [{'name': 'daily/shop-2026-12-21.db', 'label': ...}], newest first."""
    t = get_target()
    if t is None:
        raise SyncError("Cloud backup is not set up yet.", "setup")
    out = []
    if "shop.db" in t.list("latest"):
        out.append({"name": "latest/shop.db", "label": "Newest copy (updated after every change)"})
    for f in sorted(t.list("daily"), reverse=True):
        m = re.fullmatch(r"shop-(\d{4})-(\d{2})-(\d{2})\.db", f)
        if m:
            out.append({"name": "daily/" + f, "label": f"End of day {m.group(3)}/{m.group(2)}/{m.group(1)}"})
    for f in sorted(t.list("before_restore"), reverse=True):
        if f.endswith(".db"):
            out.append({"name": "before_restore/" + f, "label": "Saved just before a restore: " + f})
    return out


def download(name, dst):
    if not CLOUD_NAME_RE.match(name or ""):
        raise SyncError("Unknown cloud backup name.")
    t = get_target()
    if t is None:
        raise SyncError("Cloud backup is not set up yet.", "setup")
    t.get(name, dst)


if __name__ == "__main__":                              # used by setup-cloud-backup.sh
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "set" and len(sys.argv) == 4:
        try:
            save_config(sys.argv[2], sys.argv[3]); print("Saved.")
        except ValueError as e:
            print("Problem:", e); sys.exit(1)
    elif cmd == "test":
        ok, msg = test(); print(msg); sys.exit(0 if ok else 1)
    elif cmd == "get" and len(sys.argv) == 4:           # recovery when the software cannot start: cloud_sync.py get latest/shop.db data/shop.db
        try:
            download(sys.argv[2], sys.argv[3]); print("Downloaded to", sys.argv[3])
        except SyncError as e:
            print("Problem:", e); sys.exit(1)
    elif cmd == "now":
        ok, st = sync_now(); print("Backed up." if ok else "Not backed up: " + st.get("last_error", "")); sys.exit(0 if ok else 1)
    else:
        print("usage: cloud_sync.py set rclone|folder WHERE | test | now | get NAME DEST")
