"""Where Dinith Farm keeps its files.

Everything lives inside the application's own folder (e.g. C:\\DinithFarmApp\\):
    dinith_farm.db   the database          Backups\\    pre-restore safety copies
    Reports\\        Excel reports          Printouts\\  PDF bills / sheets / payslips      logs\\  error log
Running as a script: the folder of these .py files. Frozen into an .exe (PyInstaller): the folder of the .exe.
"""

import os
import sys


def app_dir():
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.abspath(__file__))


APP_DIR = app_dir()
DB_PATH = os.path.join(APP_DIR, "dinith_farm.db")
BACKUP_DIR = os.path.join(APP_DIR, "Backups")
REPORT_DIR = os.path.join(APP_DIR, "Reports")
PRINT_DIR = os.path.join(APP_DIR, "Printouts")
LOG_DIR = os.path.join(APP_DIR, "logs")


def check_writable():
    """None if the app folder can be written to, otherwise a message for the user."""
    probe = os.path.join(APP_DIR, ".write_test")
    try:
        with open(probe, "w") as fh:
            fh.write("ok")
        os.remove(probe)
        return None
    except OSError as e:
        return (f"Dinith Farm can't save files in its folder:\n{APP_DIR}\n\n({e})\n\n"
                "Windows protects folders such as 'Program Files'. Move the whole Dinith Farm folder to "
                "C:\\DinithFarmApp\\ (or another normal folder), run Setup_and_Install.bat there again, and start "
                "the app from the new Desktop shortcut.")
