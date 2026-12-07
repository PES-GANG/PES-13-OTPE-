"""Finds Blender and opens the kit studio (blender_addon.py) on a kit texture."""

import os
import shutil
import subprocess
import sys

ADDON = "blender_addon.py"


def find_blender(preferred=None):
    if preferred and os.path.isfile(preferred):
        return preferred
    on_path = shutil.which("blender")
    if on_path:
        return on_path
    pf = os.environ.get("ProgramFiles", r"C:\Program Files")
    roots = [os.path.join(pf, "Blender Foundation"),
             os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs", "Blender Foundation")]
    found = []
    for root in roots:
        if os.path.isdir(root):
            for d in os.listdir(root):
                exe = os.path.join(root, d, "blender.exe")
                if os.path.isfile(exe):
                    found.append((d, exe))
    if found:
        return sorted(found)[-1][1]
    steam = os.path.join(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"), "Steam", "steamapps",
                         "common", "Blender", "blender.exe")
    return steam if os.path.isfile(steam) else None


def stage_addon(work):
    """Copies the Blender scripts out of the .exe's temporary folder (Blender may outlive the program)."""
    here = os.path.dirname(os.path.abspath(__file__))
    os.makedirs(work, exist_ok=True)
    for name in (ADDON, "kitmesh.py"):
        for src in (os.path.join(here, name), os.path.join(getattr(sys, "_MEIPASS", here), "pes13otpe", name)):
            if os.path.isfile(src):
                shutil.copyfile(src, os.path.join(work, name))
                break
        else:
            raise FileNotFoundError("The Blender scripts are missing from this build; download the latest release.")
    return os.path.join(work, ADDON)


def launch(exe, texture, work):
    """--factory-startup: a clean interface, and the user's Blender preferences are not touched."""
    env = {k: v for k, v in os.environ.items() if not k.startswith(("PYTHON", "QT_"))}
    if sys.platform == "win32" and getattr(sys, "frozen", False):
        import ctypes
        ctypes.windll.kernel32.SetDllDirectoryW(None)      # the .exe's own DLLs must not reach Blender
    return subprocess.Popen([exe, "--factory-startup", "--python", stage_addon(work), "--", texture],
                            env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
