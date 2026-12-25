import re
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Lock

from download_queue import Duplicate, with_retries


def safe_name(text, fallback, limit):
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", text or "").strip()[:limit].rstrip(" .")
    if re.fullmatch(r"CON|PRN|AUX|NUL|(?:COM|LPT)\d", name.split(".")[0], re.I):
        name = "_" + name
    return name or fallback


def set_filename(job, prefs, folder, codec, artist, title):
    title = title or job.name
    if not artist or prefs.filename == "short":
        stem = title
    elif prefs.filename == "title":
        stem = f"{title} - {artist}"
    else:
        stem = f"{artist} - {title}"
    job.filename = safe_name(stem, "Track", 160)


def staged_download(download, prefs):
    publish = Lock()
    published = set()

    def attempt(job, stop):
        destination = prefs.folder
        if prefs.playlist_folders and job.playlist:
            destination /= safe_name(job.collection, "Playlist", 80)
            if destination.resolve().parent != prefs.folder.resolve():
                raise ValueError("Invalid playlist directory.")
        destination.mkdir(parents=True, exist_ok=True)
        job.lyrics_query = None
        with TemporaryDirectory(dir=destination) as folder:
            path = download(job, stop, folder=Path(folder))
            if not path or not path.is_file() or not path.stat().st_size:
                raise RuntimeError("No audio file was saved.")
            if stop.is_set():
                raise InterruptedError("Cancelled")
            target = destination / f"{job.filename or path.stem}{path.suffix}"
            with publish:
                if prefs.duplicates == "keep":
                    stem = target.stem
                    index = 2
                    while target.exists() or target.is_symlink():
                        target = target.with_stem(f"{stem} ({index})")
                        index += 1
                elif target in published or (prefs.duplicates == "skip" and target.exists()):
                    raise Duplicate(f"Already exists: {target}")
                # Do not overwrite another worker's file while it is embedding lyrics.
                if prefs.duplicates == "overwrite":
                    path.replace(target)
                else:
                    path.rename(target)
                published.add(target)
                return target

    def save(job, stop):
        def report(message):
            job.progress = message

        return with_retries(lambda: attempt(job, stop), prefs.retries, stop, report)

    return save
