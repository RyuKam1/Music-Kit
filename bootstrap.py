"""
Self-setup for Music Kit. Runs before anything else in main.py
so the user never has to touch pip, ffmpeg or deno themselves.
"""

import os
import re
import shutil
import subprocess
import sys
from importlib.metadata import version, PackageNotFoundError
from pathlib import Path

# next to this file, so it works no matter which folder the user runs from
REQUIREMENTS = Path(__file__).parent / "requirements.txt"

RESTARTED = "MUSICKIT_RESTARTED"  # stops it from restarting forever if something's broken


def readText(path):
    # Windows PowerShell saves "pip freeze > requirements.txt" as UTF-16, so check the first bytes (BOM)
    raw = path.read_bytes()
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        return raw.decode("utf-16")
    return raw.decode("utf-8-sig", errors="replace")  # utf-8, with or without BOM


def readRequirements():
    names = []
    for line in readText(REQUIREMENTS).splitlines():
        line = line.split("#")[0].strip()  # drop comments
        if not line or line.startswith("-"):  # skip empty lines and pip options like -r
            continue
        # "yt-dlp==2026.12.12" -> "yt-dlp"
        names.append(re.split(r"[<>=!~;\[ @]", line, maxsplit=1)[0])
    return names


def missingLibs():
    missing = []
    for name in readRequirements():
        try:
            version(name)  # asks pip's records by the pip name, no import needed
        except PackageNotFoundError:
            missing.append(name)
    return missing


def installLibs():
    if not REQUIREMENTS.exists():
        print("requirements.txt not found next to main.py, skipping library check")
        return

    missing = missingLibs()
    if not missing:
        return

    if os.environ.get(RESTARTED):
        # we already installed and restarted once and they're still missing, don't loop
        print(f"Still missing after install: {', '.join(missing)}")
        print("Try running: python -m pip install -r requirements.txt")
        sys.exit(1)

    print(f"First time setup, installing: {', '.join(missing)}\n")
    try:
        subprocess.check_call([sys.executable, "-m", "pip", "install", "-r", str(REQUIREMENTS)])
    except subprocess.CalledProcessError:
        print("\nInstall failed. Check your internet connection and try again.")
        sys.exit(1)

    # fresh start so the new libraries load cleanly
    print("\nDone! Restarting...\n")
    env = dict(os.environ, **{RESTARTED: "1"})
    sys.exit(subprocess.call([sys.executable] + sys.argv, env=env))


def setupTool(name):
    # 1. user already has it installed, use theirs. never download a second copy
    if shutil.which(name):
        return True

    from spotdl.utils.ffmpeg import get_spotdl_path

    # 2. we downloaded it on an earlier run, put spotdl's folder on PATH for this session
    folder = str(get_spotdl_path())
    os.environ["PATH"] = folder + os.pathsep + os.environ["PATH"]
    if shutil.which(name):
        return True

    # 3. nobody has it, download it once
    print(f"{name} not found, downloading it (one time only)...")
    try:
        if name == "ffmpeg":
            from spotdl.utils.ffmpeg import download_ffmpeg
            download_ffmpeg()
        else:
            from spotdl.utils.deno import download_deno
            download_deno()
    except Exception:
        pass  # handled right below with a friendly message

    return shutil.which(name) is not None


def run():
    installLibs()

    # only pay for importing spotdl if a tool is actually missing
    if shutil.which("ffmpeg") and shutil.which("deno"):
        return

    # ffmpeg is a must, nothing works without it
    if not setupTool("ffmpeg"):
        print("Couldn't set up FFmpeg. Check your internet, or install it yourself (winget install ffmpeg).")
        sys.exit(1)

    # deno is nice to have, YouTube can get flaky without it but the tool still runs
    if not setupTool("deno"):
        print("Couldn't set up Deno, YouTube downloads might be unreliable. Continuing anyway...\n")