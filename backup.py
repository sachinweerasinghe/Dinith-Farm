"""Backup & Restore — anytime, to any folder.

* full_backup(dest)    a complete, verified copy of the live database (every module: Wholesale, Finance, Own Shops,
                       Payroll, Farm) made with SQLite's online backup API, so it is consistent even while the app
                       is open. Saved wherever the user chooses (Desktop, D:, a USB flash drive ...).
                       Records last_backup_date (app_settings) and a backup_history row.
* backup_status()      last backup date + days since → the daily startup reminder.
* inspect_db(path)     checks a file is a healthy Dinith Farm database before a restore.
* restore_database(p)  saves Backups/pre_restore_safety.db first, then copies the backup INTO the live database.

(The old Month-End .rar / .zip archive packaging has been removed.)
"""

import os
import shutil
import sqlite3
import zipfile
from datetime import date, datetime

import database as db
from app_paths import BACKUP_DIR

REQUIRED_TABLES = ("products", "categories", "stock", "stock_movements", "suppliers", "routes", "shops",
                   "sales_orders", "sales_items", "sessions", "app_settings")


class BackupError(Exception):
    pass


# --------------------------------------------------------------------------- #
# Backup
# --------------------------------------------------------------------------- #
def default_filename(now=None):
    return f"DinithFarm_FullBackup_{(now or datetime.now()):%Y-%m-%d_%H%M}.db"


def _ensure(conn):
    conn.execute("""CREATE TABLE IF NOT EXISTS backup_history (
                        id          INTEGER PRIMARY KEY AUTOINCREMENT,
                        backup_date TEXT    NOT NULL,
                        created_at  TEXT    NOT NULL DEFAULT (datetime('now','localtime')),
                        file_path   TEXT    NOT NULL,
                        size_bytes  INTEGER NOT NULL DEFAULT 0
                    )""")


def verified_copy(dest):
    """Consistent copy of the live database (safe while the app is open), checked with integrity_check.
    Written to a temporary file next to `dest` first, so a failed copy never leaves a half-written backup."""
    folder = os.path.dirname(os.path.abspath(dest))
    os.makedirs(folder, exist_ok=True)
    tmp = dest + ".partial"
    if os.path.exists(tmp):
        os.remove(tmp)
    src = sqlite3.connect(db.DB_PATH)
    dst = sqlite3.connect(tmp)
    try:
        src.backup(dst)
        ok = dst.execute("PRAGMA integrity_check").fetchone()[0]
    finally:
        dst.close()
        src.close()
    if ok != "ok":
        os.remove(tmp)
        raise BackupError(f"The backup copy failed its integrity check: {ok}")
    os.replace(tmp, dest)
    return dest


def full_backup(dest):
    """Complete backup to `dest` (any folder / drive). Returns {path, size, date}."""
    if not dest:
        raise BackupError("Choose where to save the backup.")
    if os.path.abspath(dest) == os.path.abspath(db.DB_PATH):
        raise BackupError("Choose a different file — that is the live database itself.")
    try:
        verified_copy(dest)
    except (sqlite3.Error, OSError) as e:
        try:
            if os.path.exists(dest + ".partial"):
                os.remove(dest + ".partial")
        except OSError:
            pass
        raise BackupError(f"The backup couldn't be saved to\n{dest}\n\n{e}\n\n(Is the drive full, removed or "
                          "write-protected?)")
    today = date.today().isoformat()
    # the backup file records its own backup date too, so after a restore the reminder counts from that day
    try:
        bk = sqlite3.connect(dest)
        try:
            _ensure(bk)
            bk.execute("INSERT INTO backup_history (backup_date, file_path, size_bytes) VALUES (?, ?, 0)",
                       (today, dest))
            bk.execute("INSERT INTO app_settings (key, value) VALUES ('last_backup_date', ?) "
                       "ON CONFLICT(key) DO UPDATE SET value = excluded.value", (today,))
            bk.commit()
        finally:
            bk.close()
    except sqlite3.Error:
        pass
    size = os.path.getsize(dest)
    with db.get_connection() as conn:
        _ensure(conn)
        conn.execute("INSERT INTO backup_history (backup_date, file_path, size_bytes) VALUES (?, ?, ?)",
                     (today, dest, size))
        conn.execute("INSERT INTO app_settings (key, value) VALUES ('last_backup_date', ?) "
                     "ON CONFLICT(key) DO UPDATE SET value = excluded.value", (today,))
    return {"path": dest, "size": size, "date": today}


def backup_status(today=None):
    """{'last': 'YYYY-MM-DD' or None, 'days': days since (None = never), 'due': True when no backup today}."""
    today = date.fromisoformat(today) if isinstance(today, str) else (today or date.today())
    with db.get_connection() as conn:
        r = conn.execute("SELECT value FROM app_settings WHERE key = 'last_backup_date'").fetchone()
    last = r[0] if r and r[0] else None
    if not last:
        return {"last": None, "days": None, "due": True}
    try:
        days = (today - date.fromisoformat(last)).days
    except ValueError:
        return {"last": None, "days": None, "due": True}
    return {"last": last, "days": days, "due": days >= 1}


def get_history(limit=200):
    with db.get_connection() as conn:
        _ensure(conn)
        rows = [dict(r) for r in conn.execute("SELECT * FROM backup_history ORDER BY id DESC LIMIT ?",
                                              (limit,)).fetchall()]
    for r in rows:
        r["exists"] = os.path.isfile(r["file_path"])
    return rows


# --------------------------------------------------------------------------- #
# Restore
# --------------------------------------------------------------------------- #
def inspect_db(path):
    """Check that a file is a healthy Dinith Farm SQLite database. Returns a short description dict."""
    try:
        with open(path, "rb") as fh:
            if fh.read(16) != b"SQLite format 3\x00":
                raise BackupError("That file isn't an SQLite database.")
        conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
        try:
            ok = conn.execute("PRAGMA integrity_check").fetchone()[0]
            if ok != "ok":
                raise BackupError(f"The backup is damaged (integrity check: {ok}).")
            tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
            missing = [t for t in REQUIRED_TABLES if t not in tables]
            if missing:
                raise BackupError("This isn't a Dinith Farm database — it has no " + ", ".join(missing) + " table(s).")
            r = conn.execute("SELECT value FROM app_settings WHERE key = 'last_backup_date'").fetchone()
            info = {"tables": len(tables),
                    "products": conn.execute("SELECT COUNT(*) FROM products").fetchone()[0],
                    "shops": conn.execute("SELECT COUNT(*) FROM shops").fetchone()[0],
                    "bills": conn.execute("SELECT COUNT(*) FROM sales_orders").fetchone()[0],
                    "last_session": (conn.execute("SELECT session_no || ' (' || substr(started_at, 1, 16) || ')' "
                                                  "FROM sessions ORDER BY id DESC LIMIT 1").fetchone() or ["—"])[0],
                    "last_bill": (conn.execute("SELECT MAX(order_date) FROM sales_orders").fetchone() or ["—"])[0]
                    or "—",
                    "farm_batches": conn.execute("SELECT COUNT(*) FROM farm_batches").fetchone()[0]
                    if "farm_batches" in tables else 0,
                    "last_backup": r[0] if r else None}
        finally:
            conn.close()
    except sqlite3.Error as e:
        raise BackupError(f"That file can't be read as a database:\n{e}")
    info["size"] = os.path.getsize(path)
    info["modified"] = datetime.fromtimestamp(os.path.getmtime(path)).strftime("%Y-%m-%d %H:%M")
    return info


def extract_db(path, work_dir):
    """A .db path for a backup: the file itself, or the database inside an old Month-End .zip archive."""
    low = path.lower()
    if low.endswith(".db"):
        return path
    if low.endswith(".zip"):
        try:
            with zipfile.ZipFile(path) as z:
                names = [n for n in z.namelist() if n.lower().endswith(".db")]
                pick = (next((n for n in names if "05_database_backup" in n.lower()), None)
                        or (names[0] if names else None))
                if not pick:
                    raise BackupError("No database (.db) file was found inside that .zip.")
                out = os.path.join(work_dir, "restore_candidate.db")
                with z.open(pick) as src, open(out, "wb") as dst:
                    shutil.copyfileobj(src, dst)
                return out
        except zipfile.BadZipFile:
            raise BackupError("That .zip file is damaged.")
    raise BackupError("Choose a .db backup file (DinithFarm_FullBackup_….db).")


def restore_database(candidate_db):
    """Replace the live database with candidate_db (already checked with inspect_db).
    1. Backups/pre_restore_safety.db (+ a timestamped copy) = the current database, so the restore can be undone;
    2. the backup's contents are copied INTO the live file with SQLite's backup API (clean, no half-written file);
    3. the database is upgraded to this version of the app (new tables / columns are added)."""
    inspect_db(candidate_db)
    os.makedirs(BACKUP_DIR, exist_ok=True)
    safety = os.path.join(BACKUP_DIR, "pre_restore_safety.db")
    verified_copy(safety)
    shutil.copy2(safety, os.path.join(BACKUP_DIR, f"pre_restore_safety_{datetime.now():%Y%m%d_%H%M%S}.db"))
    src = sqlite3.connect(candidate_db)
    dst = sqlite3.connect(db.DB_PATH)
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()
    db.init_db()
    return safety


# --------------------------------------------------------------------------- #
# UI helpers shared by Settings, the sidebar button and the startup reminder
# --------------------------------------------------------------------------- #
def ask_and_backup(parent):
    """Windows 'Save As' dialog (any folder / USB drive) → full backup → confirmation. Returns the result or None."""
    from tkinter import filedialog, messagebox
    last = _last_folder()
    path = filedialog.asksaveasfilename(parent=parent, title="Save the full backup — choose any folder or USB drive",
                                        initialdir=last or os.path.expanduser("~"),
                                        initialfile=default_filename(), defaultextension=".db",
                                        filetypes=[("Dinith Farm backup", "*.db")])
    if not path:
        return None
    if not path.lower().endswith(".db"):
        path += ".db"
    top = None
    try:
        top = parent.winfo_toplevel()
        top.configure(cursor="watch")
        top.update_idletasks()
    except Exception:
        top = None
    try:
        res = full_backup(path)
    except BackupError as e:
        messagebox.showwarning("Backup", str(e), parent=parent)
        return None
    finally:
        if top is not None:
            try:
                top.configure(cursor="")
            except Exception:
                pass
    _remember_folder(os.path.dirname(path))
    messagebox.showinfo("Backup", f"Full backup saved ✓  ({res['size'] / 1024:,.0f} KB, verified)\n\n{res['path']}\n\n"
                                  "It holds every record of every module (Wholesale, Finance, Own Shops, Payroll and "
                                  "Farm) up to this moment. Keep a copy away from this PC (e.g. on a USB drive).",
                        parent=parent)
    return res


def _last_folder():
    try:
        with db.get_connection() as conn:
            r = conn.execute("SELECT value FROM app_settings WHERE key = 'last_backup_folder'").fetchone()
        return r[0] if r and os.path.isdir(r[0]) else None
    except Exception:
        return None


def _remember_folder(folder):
    with db.get_connection() as conn:
        conn.execute("INSERT INTO app_settings (key, value) VALUES ('last_backup_folder', ?) "
                     "ON CONFLICT(key) DO UPDATE SET value = excluded.value", (folder,))
