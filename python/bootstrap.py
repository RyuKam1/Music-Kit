import os
import re
import shutil
import subprocess
import sys
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

REQUIREMENTS = Path(__file__).resolve().parent / "requirements.txt"
RESTARTED = "MUSICKIT_RESTARTED"


def readText(path):
    # Windows PowerShell may redirect pip freeze as UTF-16.
    raw = path.read_bytes()
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        return raw.decode("utf-16")
    return raw.decode("utf-8-sig", errors="replace")


def readRequirements():
    for line in readText(REQUIREMENTS).splitlines():
        line = line.partition("#")[0].strip()
        if line and not line.startswith("-"):
            yield re.split(r"[<>=!~;\[ @]", line, maxsplit=1)[0]


def missingLibs():
    missing = []
    for name in readRequirements():
        try:
            version(name)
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
        print(f"Still missing after install: {', '.join(missing)}")
        print(f'Try running: python -m pip install -r "{REQUIREMENTS}"')
        sys.exit(1)

    print(f"First time setup, installing: {', '.join(missing)}\n")
    try:
        subprocess.check_call([sys.executable, "-m", "pip", "install", "-r", str(REQUIREMENTS)])
    except subprocess.CalledProcessError:
        print("\nInstall failed. Check your internet connection and try again.")
        sys.exit(1)

    print("\nDone! Restarting...\n")
    env = dict(os.environ, **{RESTARTED: "1"})
    sys.exit(subprocess.call([sys.executable] + sys.argv, env=env))


def setupTool(name):
    if shutil.which(name):
        return True

    print(f"{name} not found, downloading it (one time only)...")
    try:
        if name == "ffmpeg":
            from spotdl.utils.ffmpeg import download_ffmpeg
            download_ffmpeg()
        else:
            from spotdl.utils.deno import download_deno
            download_deno()
    except Exception as error:
        print(f"Could not download {name}: {error}")

    return shutil.which(name) is not None


def setupTools(loading):
    if shutil.which("ffmpeg") and shutil.which("deno"):
        return

    from spotdl.utils.ffmpeg import get_spotdl_path

    folder = str(get_spotdl_path())
    path = os.environ.get("PATH", "")
    if folder not in path.split(os.pathsep):
        os.environ["PATH"] = folder + os.pathsep + path

    if not shutil.which("ffmpeg") or not shutil.which("deno"):
        with loading.paused():
            if not setupTool("ffmpeg"):
                print("Couldn't set up FFmpeg. Check your internet, or install it yourself (winget install ffmpeg).")
                sys.exit(1)
            if not setupTool("deno"):
                print("Couldn't set up Deno, YouTube downloads might be unreliable. Continuing anyway...\n")