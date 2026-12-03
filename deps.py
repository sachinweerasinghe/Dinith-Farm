"""Install a missing Python package from inside the app.

Uses the same Python that is running the app (sys.executable -m pip), so the
package always lands where the app can find it. Needs an internet connection.
"""

import subprocess
import sys
from tkinter import messagebox


def offer_install(parent, package, feature):
    """Ask, install, report. Returns True when the package was installed."""
    if not messagebox.askyesno(
            "Missing package",
            f"{feature} needs the '{package}' package, which isn't installed on this PC yet.\n\n"
            f"Install it now? (needs an internet connection, takes a few seconds)", parent=parent):
        return False
    try:
        parent.configure(cursor="watch")
        parent.update_idletasks()
    except Exception:
        pass
    try:
        flags = {"creationflags": 0x08000000} if sys.platform.startswith("win") else {}  # no console window
        res = subprocess.run([sys.executable, "-m", "pip", "install", package],
                             capture_output=True, text=True, timeout=600, **flags)
    except (OSError, subprocess.TimeoutExpired) as e:
        res = None
        err = str(e)
    finally:
        try:
            parent.configure(cursor="")
        except Exception:
            pass
    if res is not None and res.returncode == 0:
        messagebox.showinfo("Missing package", f"'{package}' installed ✓", parent=parent)
        return True
    if res is not None:
        err = (res.stderr or res.stdout or "").strip().splitlines()[-6:]
        err = "\n".join(err)
    messagebox.showwarning(
        "Missing package",
        f"Couldn't install '{package}' automatically.\n\n{err}\n\n"
        "Please open a terminal in the Dinith Farm folder and run:\n"
        "    python -m pip install -r requirements.txt", parent=parent)
    return False


def with_install(parent, fn, feature):
    """Run fn(); if it fails only because a package is missing, offer to install it and try once more."""
    import printing
    import reports
    try:
        return fn()
    except (printing.MissingPackage, reports.MissingPackage) as e:
        if offer_install(parent, e.package, feature):
            return fn()
        raise
