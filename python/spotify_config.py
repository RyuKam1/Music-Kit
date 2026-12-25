import os
import re
from pathlib import Path

from dotenv import dotenv_values
from dotenv.main import rewrite
from dotenv.parser import parse_stream


PYTHON_DIR = Path(__file__).resolve().parent
KEYS = ("SPOTIFY_CLIENT_ID", "SPOTIFY_CLIENT_SECRET")


def env_path():
    for name in (".env.local", ".env"):
        for folder in (PYTHON_DIR.parent, PYTHON_DIR):
            path = folder / name
            if path.is_file():
                return path
    return PYTHON_DIR.parent / ".env.local"


def from_environment():
    return any(os.getenv(key) for key in KEYS)


def credentials():
    values = dotenv_values(env_path(), encoding="utf-8-sig")
    return tuple((os.getenv(key) or values.get(key) or "").strip() for key in KEYS)


def valid_key(value):
    return bool(re.fullmatch(r"[a-zA-Z0-9_-]+", value.strip()))


def save_credentials(pair=None):
    if pair is not None and (len(pair) != 2 or not all(map(valid_key, pair))):
        raise ValueError("Enter both Spotify credentials.")
    path = env_path()
    if path.is_symlink():
        raise OSError("Edit the linked environment file directly.")
    # Replace both entries in one operation, preserving unrelated settings and comments.
    with rewrite(path, encoding="utf-8") as (source, dest):
        if source.read(1) != "\ufeff":
            source.seek(0)
        needs_newline = False
        for entry in parse_stream(source):
            if entry.key not in KEYS:
                dest.write(entry.original.string)
                needs_newline = not entry.original.string.endswith("\n")
        if pair:
            if needs_newline:
                dest.write("\n")
            for key, value in zip(KEYS, pair):
                dest.write(f"{key}={value.strip()}\n")
