import json
import os
import re
import shutil
import webbrowser
from dataclasses import dataclass
from pathlib import Path

from prompt_toolkit import PromptSession
from prompt_toolkit.application.current import get_app_session
from prompt_toolkit.key_binding import KeyBindings
from prompt_toolkit.validation import Validator
from dotenv import dotenv_values
from dotenv.main import rewrite
from dotenv.parser import parse_stream
from questionary import Choice

from menus import select
from song_match import BATCH_THRESHOLD, SINGLE_THRESHOLD


SETTINGS_FILE = Path(os.getenv("LOCALAPPDATA") or Path.home() / ".config") / "MusicKit" / "settings.json"
DEFAULT_FOLDER = Path(__file__).resolve().parent.parent / "OutputAudio"
DEFAULT_VIDEO_FOLDER = DEFAULT_FOLDER.parent / "OutputVideo"
BITRATES = (320, 256, 192, 160, 128, 96, 64)
TOGGLE = {True: "On", False: "Off"}
CONFIDENCE = {n: f"{n}%" for n in (70, 75, 80, 85, 90, 95, 100)}
OPTIONS = {
    "quality": ("Download quality", {n: f"{n} kbps" for n in BITRATES}),
    "format": ("Default format", {f: f.upper() for f in ("mp3", "m4a", "opus", "ogg", "flac", "wav")}),
    "duplicates": ("Existing files", {"keep": "Keep both", "skip": "Skip", "overwrite": "Overwrite"}),
    "filename": ("Filename", {"artist": "Artist - Title", "title": "Title - Artist", "short": "Title only"}),
    "playlist_folders": ("Separate playlist folders", TOGGLE),
    "lyrics": ("Embed lyrics", TOGGLE),
    "artwork": ("Embed artwork", TOGGLE),
    "single_threshold": ("Auto-accept single matches", CONFIDENCE),
    "batch_threshold": ("Auto-accept batch matches", CONFIDENCE),
    "retries": ("Automatic retries", {0: "Off", 1: "Once", 2: "Twice", 3: "3 times", 5: "5 times"}),
}


@dataclass(frozen=True)
class Preferences:
    quality: int = 320
    format: str = "mp3"
    folder: Path = DEFAULT_FOLDER
    duplicates: str = "keep"
    filename: str = "artist"
    playlist_folders: bool = False
    lyrics: bool = True
    artwork: bool = True
    single_threshold: int = SINGLE_THRESHOLD
    batch_threshold: int = BATCH_THRESHOLD
    retries: int = 0

    def codec(self, source):
        if self.format != "ogg":
            return self.format
        return "ogg" if source == "Spotify" else "vorbis"


def load_settings():
    try:
        data = json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def save_settings(data):
    SETTINGS_FILE.parent.mkdir(parents=True, exist_ok=True)
    temp = SETTINGS_FILE.with_suffix(".tmp")
    temp.write_text(json.dumps(data, indent=2), encoding="utf-8")
    temp.replace(SETTINGS_FILE)


def preferences(data=None):
    if data is None:
        data = load_settings()
    values = {}
    for key, (_, choices) in OPTIONS.items():
        value = data.get(key)
        if type(value) is not type(getattr(Preferences, key)):
            continue
        if value in choices or (key == "quality" and 32 <= value <= 320):
            values[key] = value
    folder = data.get("folder")
    if isinstance(folder, str) and Path(folder).is_absolute():
        values["folder"] = Path(folder)
    return Preferences(**values)


def worker_limits():
    cpus = getattr(os, "process_cpu_count", os.cpu_count)() or 1
    return {
        "Low": max(1, min(3, cpus // 4)),
        "Medium": max(1, min(6, cpus // 2)),
        "Max": min(8, cpus),
    }


def worker_mode(data):
    mode = data.get("playlist_workers")
    return mode if mode in ("Low", "Medium", "Max") else "Medium"


def worker_limit():
    return worker_limits()[worker_mode(load_settings())]


def choose(message, choices, default=None):
    menu = select(message, [*choices, "Back"], default=default, pointer="➜ ")

    @menu.application.key_bindings.add("escape", eager=True)
    def back(event):
        event.app.exit()

    return menu.ask()


def prompt_spotify_keys():
    keys = KeyBindings()

    @keys.add("escape", eager=True)
    def cancel(event):
        event.app.exit(exception=KeyboardInterrupt)

    def read(label):
        # The default dumb-terminal prompt echoes passwords without masking them.
        return PromptSession(
            f"{label}: ", is_password=True, erase_when_done=True, key_bindings=keys,
            output=get_app_session().output,
            validator=Validator.from_callable(valid_key, error_message=f"Paste only the {label}."),
            validate_while_typing=False,
        ).prompt().strip()

    print("Paste the two values from your Spotify developer app. Esc cancels both.")
    try:
        return read("Client ID"), read("Client Secret")
    except (KeyboardInterrupt, EOFError):
        return None


def spotify_menu():
    if from_environment():
        print("Spotify credentials are set through environment variables. Edit them there and restart Music Kit.")
        return

    pair = credentials()
    status = "Configured" if all(pair) else "Incomplete" if any(pair) else "Using defaults"
    choices = [Choice("Replace credentials" if any(pair) else "Add credentials", "edit"),
               Choice("Open Spotify Developer Dashboard", "dashboard")]
    if any(pair):
        choices.append(Choice("Remove credentials", "remove"))

    while True:
        action = choose(f"Spotify credentials · {status}", choices)
        if action == "dashboard":
            webbrowser.open("https://developer.spotify.com/dashboard")
            continue
        if action == "edit":
            print(f"Saved as plain text in {env_path()}. Keep this file private.")
            new_pair = prompt_spotify_keys()
            if new_pair is None:
                return
            save_credentials(new_pair)
            print("Spotify credentials saved. Music Kit will use the official Spotify API.")
        elif action == "remove":
            if choose("Remove saved Spotify credentials?", ["Remove"], default="Back") != "Remove":
                return
            save_credentials(None)
            print("Spotify credentials removed. Music Kit will use SpotDL defaults.")
        else:
            return
        print("If you already used Spotify this session, restart Music Kit to apply the change.")
        return


def choose_folder(current):
    from tkinter import TclError, Tk, filedialog

    action = choose("Download location", ["Choose folder…", "Restore OutputAudio"])
    if action == "Restore OutputAudio":
        return str(DEFAULT_FOLDER)
    if action != "Choose folder…":
        return None
    root = None
    try:
        root = Tk()
        root.withdraw()
        root.attributes("-topmost", True)
        return filedialog.askdirectory(parent=root, title="Download location", initialdir=current) or None
    except TclError as error:
        print(f"Cannot open folder picker: {error}")
    finally:
        if root:
            root.destroy()


def choose_quality():
    keys = KeyBindings()

    @keys.add("escape", eager=True)
    def cancel(event):
        event.app.exit(exception=KeyboardInterrupt)

    try:
        value = PromptSession(
            "Bitrate (32–320 kbps): ", key_bindings=keys, output=get_app_session().output,
            validator=Validator.from_callable(
                lambda text: text.isdecimal() and len(text) <= 3 and 32 <= int(text) <= 320,
                error_message="Enter a bitrate from 32 to 320.",
            ),
            validate_while_typing=False,
        ).prompt()
        return int(value)
    except (KeyboardInterrupt, EOFError):
        return None


def edit_option(key, current):
    if key == "folder":
        return choose_folder(current)
    if key == "playlist_workers":
        options = [Choice(f"{mode} — {n} worker{'s' if n != 1 else ''}", mode)
                   for mode, n in worker_limits().items()]
        return choose("Parallel playlist downloads", options, default=current)

    label, values = OPTIONS[key]
    choices = [Choice(title, value) for value, title in values.items()]
    if key == "quality":
        choices.append(Choice("Custom bitrate…", "custom"))
    selected = choose(label, choices, default=current if current in values else "custom")
    if selected == "custom":
        return choose_quality()
    if selected == "overwrite" and current != selected:
        if choose("Replace existing files with the same name?", ["Overwrite"], default="Back") != "Overwrite":
            return None
    return selected


def settings_menu():
    data = load_settings()
    while True:
        mode = worker_mode(data)
        prefs = preferences(data)
        folder = str(prefs.folder)
        room = max(12, shutil.get_terminal_size().columns - 27)
        if len(folder) > room:
            folder = "…" + folder[1 - room:]
        choices = [
            Choice(f"Playlist workers: {mode} ({worker_limits()[mode]})", "playlist_workers"),
            Choice("Spotify credentials", "spotify"),
            Choice(f"Download location: {folder}", "folder"),
        ]
        for key, (label, values) in OPTIONS.items():
            value = getattr(prefs, key)
            display = values.get(value, f"{value} kbps")
            choices.append(Choice(f"{label}: {display}", key))
        selected = choose("Settings", choices)
        if selected in (None, "Back"):
            return
        if selected == "spotify":
            try:
                spotify_menu()
            except (OSError, UnicodeError):
                print("Could not read or update Spotify credentials. Check the file permissions and UTF-8 encoding.")
            continue

        current = mode if selected == "playlist_workers" else getattr(prefs, selected)
        value = edit_option(selected, current)
        if value not in (None, "Back") and value != current:
            updated = {**data, selected: value}
            try:
                save_settings(updated)
            except OSError as error:
                print(f"Could not save settings: {error}")
            else:
                data = updated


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
