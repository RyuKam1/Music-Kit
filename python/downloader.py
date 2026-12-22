import asyncio
import json
import os
import re
import urllib.parse
import urllib.request
from pathlib import Path
from threading import Event

from dotenv import load_dotenv
from prompt_toolkit import prompt
from prompt_toolkit.application import get_app
from prompt_toolkit.completion import Completer, Completion
from prompt_toolkit.key_binding import KeyBindings
from prompt_toolkit.validation import ValidationError, Validator

from download_queue import DownloadQueue, Track, clean, finish_lyrics, save_track
from menus import confirm, select
from progress import Progress
from song_match import SINGLE_THRESHOLD, search_score

PYTHON_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = PYTHON_DIR.parent
output_folder = PROJECT_ROOT / "OutputAudio"
env_file = PROJECT_ROOT / ".env.local"
load_dotenv(dotenv_path=env_file if env_file.is_file() else PYTHON_DIR / ".env.local")

_spotdl = None

QUALITIES = {
    "320": "max (recommended)",
    "256": "great",
    "192": "good",
    "128": "small files",
    "0": "use with flac / alac / wav",
}

YT_FORMATS = {
    "mp3": ("MP3", True),
    "m4a": ("AAC in .m4a", True),
    "aac": ("raw AAC, weak tag support", True),
    "opus": ("Opus", True),
    "vorbis": ("Ogg Vorbis (.ogg)", True),
    "flac": ("FLAC", False),
    "alac": ("Apple Lossless (.m4a)", False),
    "wav": ("PCM, huge, few tags", False),
}

SPOTIFY_FORMATS = {
    "mp3": ("MP3", True),
    "m4a": ("AAC in .m4a", True),
    "opus": ("Opus", True),
    "ogg": ("Ogg Vorbis", True),
    "flac": ("FLAC", False),
    "wav": ("PCM, huge, few tags", False),
}

SOURCES = {"Youtube": YT_FORMATS, "Spotify": SPOTIFY_FORMATS}
VBR_OK = {"mp3", "m4a", "aac", "vorbis"}
HELP = ("-h", "-help", "help")

HINTS = [
    "Step 1/3: quality, e.g. 320. Tab for options, -h for help",
    "Step 2/3: format, e.g. mp3. Tab for options",
    "Step 3/3: paste a link or type a song name, then Enter",
]


class QueryCompleter(Completer):
    def __init__(self, formats):
        self.formats = formats

    def get_completions(self, document, complete_event):
        text = document.text_before_cursor
        pos = text.count(" ")
        current = text.rpartition(" ")[2].lower()

        if pos == 0:
            options = QUALITIES
        elif pos == 1:
            options = {k: v[0] for k, v in self.formats.items()}
        else:
            return

        for opt, desc in options.items():
            if opt.startswith(current):
                yield Completion(opt, start_position=-len(current), display_meta=desc)


class QueryValidator(Validator):
    def __init__(self, source):
        self.source = source
        self.formats = SOURCES[source]

    def validate(self, document):
        text = document.text.strip()
        if text.lower() in HELP:
            return

        parts = text.split(maxsplit=2)
        if len(parts) < 3:
            raise ValidationError(message="Need 3 things: quality format link  (or -h for help)",
                                  cursor_position=len(document.text))
        q, f, _ = parts
        f = f.lower()

        if f not in self.formats:
            raise ValidationError(message=f"'{f}' isn't supported on {self.source}. Try: " + ", ".join(self.formats),
                                  cursor_position=len(q) + 1)
        if not q.isdigit():
            raise ValidationError(message=f"'{q}' isn't a number. Try 320",
                                  cursor_position=0)

        if not self.formats[f][1]:
            return

        q = int(q)
        supports_vbr = self.source == "Youtube" and f in VBR_OK
        if not (32 <= q <= 320 or (supports_vbr and q <= 10)):
            hint = "32-320 kbps"
            if supports_vbr:
                hint += ", or 0-10 VBR (0 = best)"
            raise ValidationError(message=f"Quality for {f}: {hint}",
                                  cursor_position=0)


def toolbar():
    text = get_app().current_buffer.text
    return HINTS[min(text.count(" "), 2)]


def ask_query(source):
    keys = KeyBindings()

    @keys.add("escape", eager=True)
    def cancel(event):
        event.app.exit(exception=KeyboardInterrupt)

    while True:
        try:
            line = prompt(
                ">> ",
                key_bindings=keys,
                completer=QueryCompleter(SOURCES[source]),
                complete_while_typing=True,
                mouse_support=True,
                validator=QueryValidator(source),
                validate_while_typing=False,
                bottom_toolbar=toolbar,
            )
        except (KeyboardInterrupt, EOFError):
            return None

        if line.strip().lower() in HELP:
            printHelp(source)
            continue

        q, f, link = line.strip().split(maxsplit=2)
        return int(q), f.lower(), link


def load_spotdl():
    global _spotdl
    if _spotdl is None:
        from spotdl import Spotdl
        from spotdl.utils.config import DEFAULT_CONFIG

        _spotdl = Spotdl(
            client_id=os.getenv("SPOTIFY_CLIENT_ID") or DEFAULT_CONFIG["client_id"],
            client_secret=os.getenv("SPOTIFY_CLIENT_SECRET") or DEFAULT_CONFIG["client_secret"],
            downloader_settings={
                "output": str(output_folder / "{artist} - {title}"),
                "lyrics_providers": (["genius"] if DEFAULT_CONFIG.get("genius_token") else [])
                                    + ["musixmatch"],
                "generate_lrc": False,
                "overwrite": "force",
                "threads": 4,
                "simple_tui": True,
            }
        )
    return _spotdl


def fetch_lyrics(title, artist=None, duration=None):
    q = f"{artist} {title}" if artist else title
    q = re.sub(r"\(.*?\)|\[.*?\]", "", q)
    url = "https://lrclib.net/api/search?q=" + urllib.parse.quote(q)

    try:
        req = urllib.request.Request(
            url, headers={"User-Agent": "MusicKit/0.1"})
        with urllib.request.urlopen(req, timeout=10) as r:
            results = json.load(r)
    except Exception:
        return None

    for res in results:
        if duration and res.get("duration") and abs(res["duration"] - duration) > 5:
            continue
        if res.get("plainLyrics"):
            return res["plainLyrics"]
    return None


def embed_lyrics(path, lyrics):
    from mutagen import File
    from mutagen.id3 import USLT
    from mutagen.mp3 import MP3
    from mutagen.wave import WAVE
    from mutagen.aiff import AIFF
    from mutagen.mp4 import MP4
    from mutagen.asf import ASF

    audio = File(path)
    if audio is None:
        return False

    if isinstance(audio, (MP3, WAVE, AIFF)):
        if audio.tags is None:
            audio.add_tags()
        audio.tags.delall("USLT")
        audio.tags.add(USLT(encoding=3, lang="eng", desc="", text=lyrics))
    elif isinstance(audio, MP4):
        audio["\xa9lyr"] = [lyrics]
    elif isinstance(audio, ASF):
        audio["WM/Lyrics"] = [lyrics]
    else:
        audio["lyrics"] = lyrics

    audio.save()
    return True


def printHelp(source):
    formats = SOURCES[source]

    print(f"""

SYNTAX:
    <quality> <format> <URL or song name>


SUPPORTED DOWNLOAD FORMATS ({source}):
""")
    for name, (desc, lossy) in formats.items():
        print(f"  {name:<10}{desc:<30}{'Lossy' if lossy else 'Lossless'}")

    print("""
QUALITY:

  320       320 kbps
  256       256 kbps
  192       192 kbps
  128       128 kbps

  For FLAC, ALAC and WAV, quality is ignored.
  Use 0 as the quality placeholder.
""")
    if source == "Youtube":
        print("""  MP3, M4A, AAC and Vorbis also support quality values from 0 to 10.
  Lower is better. You can also specify a bitrate.
""")

    print("""NOTE:

  Higher bitrate cannot restore missing source quality.
  Lossless formats do not improve an already-lossy source.
  Artwork support varies between formats.

=========================================================
""")


def youtube_audio_options(quality, fileForm, template):
    artwork = fileForm not in ("aac", "wav")
    processors = [
        {"key": "FFmpegExtractAudio", "preferredcodec": fileForm,
         "preferredquality": str(quality)},
        {"key": "FFmpegMetadata"},
    ]
    if artwork:
        processors.insert(1, {"key": "FFmpegThumbnailsConvertor", "format": "jpg"})
        processors.append({"key": "EmbedThumbnail"})
    return {
        "format": "bestaudio/best",
        "writethumbnail": artwork,
        "quiet": True,
        "no_warnings": True,
        "outtmpl": str(template),
        "postprocessors": processors,
    }


class QuietLogger:
    # yt-dlp raises download errors; don't also print them over the queue.
    def debug(self, message):
        pass

    warning = error = debug


def youtube_tracks(link):
    searching = not link.startswith(("http://", "https://"))
    single = [Track(link, link)]
    if not searching and "list=" not in link and "/playlist" not in link:
        return single

    import yt_dlp
    with yt_dlp.YoutubeDL({"extract_flat": True, "quiet": True, "logger": QuietLogger()}) as client:
        info = client.extract_info(f"ytsearch1:{link}" if searching else link, download=False)
    entries = info.get("entries") or []
    if searching:
        entry = next((item for item in entries if item and item.get("id")), None)
        if not entry:
            return []
        title = entry.get("title") or ""
        artist = entry.get("channel") or entry.get("uploader") or ""
        url = f"https://www.youtube.com/watch?v={entry['id']}"
        return [Track(title or url, url, score=search_score(link, title, artist),
                      preview_url=url, message=f"Search: {link} · Channel: {artist}")]
    if info.get("_type") != "playlist":
        return single

    tracks = []
    for index, entry in enumerate(entries, 1):
        entry = entry or {}
        name = entry.get("title") or f"Track {index}"
        video_id = entry.get("id")
        if not video_id or entry.get("availability") == "private" or name in (
            "[Private video]", "[Deleted video]"
        ):
            tracks.append(Track(name, None, status="Skipped", message="Unavailable video", playlist=True))
        else:
            tracks.append(Track(name, f"https://www.youtube.com/watch?v={video_id}", playlist=True))
    return tracks


def youtube_progress(data, stop):
    if stop.is_set():
        raise InterruptedError("Cancelled")
    total = data.get("total_bytes") or data.get("total_bytes_estimate")
    if data["status"] == "finished":
        return "Converting"
    if total:
        percent = min(100, int(100 * (data.get("downloaded_bytes") or 0) / total))
        return f"Downloading {percent}%"
    return "Downloading"


def youtube_download(job, stop, quality, codec):
    import yt_dlp

    def progress(data):
        job.name = data.get("info_dict", {}).get("title") or job.name
        job.progress = youtube_progress(data, stop)

    def postprocess(data):
        if data["status"] == "started":
            job.progress = {"ExtractAudio": "Converting", "Metadata": "Adding tags",
                            "EmbedThumbnail": "Adding artwork"}.get(data["postprocessor"], "Finishing")

    job.progress = "Getting audio"
    paths = []
    options = youtube_audio_options(quality, codec, output_folder / "%(title)s - %(uploader)s.%(ext)s")
    options.update(
        logger=QuietLogger(), noplaylist=True, playlistend=1,
        progress_hooks=[progress],
        postprocessor_hooks=[postprocess], post_hooks=[paths.append],
    )
    with yt_dlp.YoutubeDL(options) as client:
        info = client.extract_info(job.target, download=True)
    if not info or len(paths) != 1:
        raise RuntimeError("No audio found for this song.")
    job.name = info.get("title") or job.name
    artist = info.get("artist") or (info.get("uploader") or "").removesuffix(" - Topic")
    if codec != "aac":
        job.lyrics_query = (info.get("track") or job.name, artist, info.get("duration"))
    return Path(paths[0])


def add_youtube_lyrics(job):
    lyrics = fetch_lyrics(*job.lyrics_query)
    if not lyrics or not embed_lyrics(job.path, lyrics):
        job.message = f"{job.path} · No lyrics found"


def run_download(title, query, lookup, download, finish=None, *, allow_single=False):
    while True:
        tracks = []
        try:
            with Progress("Searching...") as line:
                tracks = lookup()
                if not tracks:
                    raise ValueError("No songs found.")
                job = tracks[0]
                if len(tracks) == 1 and not job.playlist:
                    if job.score < SINGLE_THRESHOLD:
                        job.status = "Review"
                    else:
                        line.update("Downloading...")
                        save_track(job, download, Event())
                        if finish and job.lyrics_query:
                            finish_lyrics(job, finish)
                        job.status = "Saved"
                        line.done()
        except KeyboardInterrupt:
            print("Cancelled")
            return
        except Exception as error:
            message = str(error) or type(error).__name__
            if not tracks:
                failed = Track(query, None, status="Failed", message=message)
                if DownloadQueue(title, [failed], None).run() == "retry":
                    continue
                return
            job.status, job.message = "Failed", message

        if job.status == "Saved":
            print(clean(job.message))
            return
        if len(tracks) > 1 or job.playlist:
            choice = confirm(f"Download the entire collection ({len(tracks)} tracks)?").ask()
            if choice is False and allow_single:
                lookup = lambda: [Track(query, query)]
                continue
            if not choice:
                return
        DownloadQueue(title, tracks, download, finish=finish).run()
        return


def ytDownload(quality, fileForm, link):
    run_download(f"YouTube  /  {fileForm.upper()}", link, lambda: youtube_tracks(link),
                 lambda job, stop: youtube_download(job, stop, quality, fileForm),
                 add_youtube_lyrics, allow_single="/playlist" not in link)


def spotify_download(job, stop, engine):
    from spotdl.download.progress_handler import ProgressHandler

    def update(tracker, message):
        if stop.is_set() and message in ("Searching for song", "Getting audio meta", "Downloading"):
            raise InterruptedError("Cancelled")
        job.name = tracker.song.display_name
        job.progress = f"{message} {int(tracker.progress)}%"

    job.progress = "Getting lyrics"
    previous = engine.progress_handler
    handler = ProgressHandler(simple_tui=True, update_callback=update, web_ui=True)
    handler.set_song_count(1)
    engine.progress_handler = handler
    error_count = len(engine.errors)
    try:
        song, path = asyncio.run(engine.async_search_and_download(job.target))
        if not path:
            detail = engine.errors[-1] if len(engine.errors) > error_count else "No audio found."
            raise RuntimeError(detail)
        job.name = song.display_name
        return Path(path)
    finally:
        handler.progress_tracker.remove(job.target)
        engine.progress_handler = previous


def spotiDownload(quality, fileForm, link):
    codec = fileForm.lower()

    def lookup():
        spotdl = load_spotdl()
        engine = spotdl.downloader
        engine.settings["format"] = codec
        engine.settings["bitrate"] = f"{quality}k" if SPOTIFY_FORMATS[codec][1] else None
        songs = spotdl.search([link])
        collection = bool(re.search(r"(?:/|:)(?:playlist|album|artist)(?:/|:)", link))
        tracks = [Track(song.display_name, song, playlist=collection) for song in songs]
        if len(tracks) == 1 and not collection and not link.startswith(("https://", "http://", "spotify:")):
            song = songs[0]
            tracks[0].score = search_score(link, song.name, song.artist)
            tracks[0].message = f"Search: {link}"
            tracks[0].preview_url = song.url
        return tracks

    run_download(f"Spotify  /  {fileForm.upper()}", link, lookup,
                 lambda job, stop: spotify_download(job, stop, load_spotdl().downloader))


def downloaderMenu():
    handlers = {"Youtube": ytDownload, "Spotify": spotiDownload}

    selected = select(
        "Choose an option:",
        choices=[*handlers, "SoundCloud", "Apple Music", "Exit"],
        pointer="👉"
    ).ask()

    if selected in ("Exit", None):
        return
    if selected not in handlers:
        print(f"{selected} is not available at the moment :(")
        return

    print("Quality, Format, Link/Name (Don't mess up the spelling)")
    print("Type -help for options. Press Esc or Ctrl+C to go back.")
    params = ask_query(selected)
    if params:
        handlers[selected](*params)
