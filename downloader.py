"""

Music Kit, which the user will use for doing all sorts of things that involve music:
#Tidal, Tiktok and Facebook are bonus
- Downloading music from different sources: Youtube, Spotify, Soundcloud, Apple Music,
- Searching available with links and song names
- Changing Music format TODO
- Redownloading already existing songs if something needs to be replaced TODO
- Clean UI TODO
- More will be added as my imagination or needs kick in 💪

"""

from prompt_toolkit.validation import Validator, ValidationError
from prompt_toolkit.completion import Completer, Completion
from prompt_toolkit.application import get_app
from prompt_toolkit import prompt
import asyncio

# Fix for Python 3.14+ / 3.15: ensure a current event loop exists in MainThread
try:
    asyncio.get_running_loop()
except RuntimeError:
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)

# import converter

import questionary
# from spotdl import Spotdl
# from spotdl.utils.config import DEFAULT_CONFIG
# import yt_dlp
from pathlib import Path
import os
from dotenv import load_dotenv
# import subprocess
# import sys
from yaspin import yaspin
import re
import json
import threading
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor


output_folder = Path("OutputAudio")
load_dotenv(dotenv_path=".env.local")


_spotdl = None


QUALITIES = {
    "320": "max (recommended)",
    "256": "great",
    "192": "good",
    "128": "small files",
    "0": "use with flac / alac / wav",
}

# name: (description, lossy?)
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
# yt-dlp's 0-10 scale only works for these
VBR_OK = {"mp3", "m4a", "aac", "vorbis"}
HELP = ("-h", "-help", "help")

HINTS = [
    "Step 1/3: quality, e.g. 320. Tab for options, -h for help",
    "Step 2/3: format, e.g. mp3. Tab for options",
    "Step 3/3: paste a link or type a song name, then Enter",
]


def word_index(text):
    return len(text.split(" ")) - 1  # which word the cursor is on


class QueryCompleter(Completer):
    def __init__(self, formats):
        self.formats = formats

    def get_completions(self, document, complete_event):
        text = document.text_before_cursor
        pos = word_index(text)
        current = text.split(" ")[-1].lower()

        if pos == 0:
            options = QUALITIES
        elif pos == 1:
            options = {k: v[0] for k, v in self.formats.items()}
        else:
            options = {}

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

        lossy = self.formats[f][1]
        if not lossy:
            return  # lossless ignores quality, any number is fine

        q = int(q)
        vbr = self.source == "Youtube" and f in VBR_OK and q <= 10
        if not (32 <= q <= 320 or vbr):
            hint = "32-320 kbps"
            if self.source == "Youtube" and f in VBR_OK:
                hint += ", or 0-10 VBR (0 = best)"
            raise ValidationError(message=f"Quality for {f}: {hint}",
                                  cursor_position=0)


def toolbar():
    text = get_app().current_buffer.text
    return HINTS[min(word_index(text), 2)]


def ask_query(source):
    while True:
        try:
            line = prompt(
                ">> ",
                completer=QueryCompleter(SOURCES[source]),
                complete_while_typing=True,
                validator=QueryValidator(source),
                validate_while_typing=False,  # only check on Enter, don't nag mid-typing
                bottom_toolbar=toolbar,
            )
        except (KeyboardInterrupt, EOFError):
            return None

        if line.strip().lower() in HELP:
            printHelp(source)
            continue  # show help, then ask again

        q, f, link = line.strip().split(maxsplit=2)
        return int(q), f.lower(), link


def load_spotdl():
    with yaspin(text="Loading...", color="green") as sp:
        global _spotdl
        if _spotdl is None:
            # print("")
            from spotdl import Spotdl
            from spotdl.utils.config import DEFAULT_CONFIG

            client_id = os.getenv(
                "SPOTIFY_CLIENT_ID") or DEFAULT_CONFIG["client_id"]
            client_secret = os.getenv(
                "SPOTIFY_CLIENT_SECRET") or DEFAULT_CONFIG["client_secret"]

            _spotdl = Spotdl(
                client_id=client_id,
                client_secret=client_secret,
                downloader_settings={
                    "output": "OutputAudio/{artist} - {title}",
                    "lyrics_providers": [],
                    "generate_lrc": False,
                    "overwrite": "force",
                    "threads": 4,
                    "simple_tui": True,
                }
            )
        sp.ok("✔")
        return _spotdl


def fetch_lyrics(title, artist=None, duration=None):
    q = f"{artist} {title}" if artist else title
    q = re.sub(r"\(.*?\)|\[.*?\]", "", q)  # strip (Official Video) etc.
    url = "https://lrclib.net/api/search?q=" + urllib.parse.quote(q)

    try:
        req = urllib.request.Request(
            url, headers={"User-Agent": "MusicKit/0.1"})
        with urllib.request.urlopen(req, timeout=10) as r:
            results = json.load(r)
    except Exception:
        return None

    for res in results:
        # skip results whose length is way off, probably a different song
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
        return False  # mutagen doesn't recognize the file

    if isinstance(audio, (MP3, WAVE, AIFF)):  # ID3-style tags
        if audio.tags is None:
            audio.add_tags()
        audio.tags.delall("USLT")
        audio.tags.add(USLT(encoding=3, lang="eng", desc="", text=lyrics))
    elif isinstance(audio, MP4):  # m4a / alac
        audio["\xa9lyr"] = [lyrics]
    elif isinstance(audio, ASF):  # wma
        audio["WM/Lyrics"] = [lyrics]
    else:  # FLAC, Ogg Vorbis, Opus all use Vorbis comments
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


def ytDownload(quality, fileForm, link):
    with yaspin(text="Loading...", color="green") as sp:
        import yt_dlp
        from yt_dlp.postprocessor.common import PostProcessor
        sp.ok("✔")

    singleDownload = True

    if "list=" in link or "/playlist" in link:
        info = None
        with yaspin(text="Searching...", color="red") as sp:
            try:
                with yt_dlp.YoutubeDL({"extract_flat": True, "quiet": True}) as ytdl:
                    info = ytdl.extract_info(link, download=False)
                sp.ok("✔")
            except Exception:
                sp.fail("✘")  # check failed, treat as a single video

        if info and info.get("_type") == "playlist":
            playlist = info.get("title")
            choice = questionary.confirm(
                f"This song is in a playlist: {playlist}. Do you wish to download the whole playlist?").ask()
            if choice:
                singleDownload = False

    # --- shared state for the live counter + lyrics workers ---
    pool = ThreadPoolExecutor(max_workers=4)
    lock = threading.Lock()
    state = {"downloaded": 0, "lyrics_done": 0, "lyrics_ok": 0, "total": None}
    sp = yaspin(text="Downloading...", color="cyan")

    def refresh():
        total = state["total"] or "?"
        sp.text = (f"Downloaded {state['downloaded']}/{total} | "
                   f"Lyrics {state['lyrics_done']}/{state['downloaded']}")

    def lyrics_job(path, title, artist, duration):
        ok = False
        try:
            lyrics = fetch_lyrics(title, artist, duration)
            ok = bool(lyrics and embed_lyrics(path, lyrics))
        except Exception:
            pass
        with lock:
            state["lyrics_done"] += 1
            state["lyrics_ok"] += ok
            refresh()

    class LyricsPP(PostProcessor):
        # runs once per song, right after it's completely finished
        def run(self, info):
            path = info.get("filepath")
            if path:
                artist = info.get("artist") or (
                    info.get("uploader") or "").replace(" - Topic", "")
                title = info.get("track") or info.get("title")
                with lock:
                    state["downloaded"] += 1
                    state["total"] = info.get(
                        "n_entries") or state["total"] or 1
                    refresh()
                # hand it to a worker thread and move on to the next song
                pool.submit(lyrics_job, path, title,
                            artist, info.get("duration"))
            return [], info

    ytdl_opts = {
        "format": "bestaudio/best",
        'default_search': 'ytsearch',
        "ignoreerrors": "only_download",
        "noplaylist": singleDownload,
        "writethumbnail": True,
        "quiet": True,
        "no_warnings": True,
        "outtmpl": str(output_folder / "%(title)s - %(uploader)s.%(ext)s"),
        "postprocessors": [
            {"key": "FFmpegExtractAudio",
             "preferredcodec": str(fileForm),
             "preferredquality": str(quality)},
            {"key": "FFmpegThumbnailsConvertor", "format": "jpg"},
            {"key": "FFmpegMetadata"},
            {"key": "EmbedThumbnail"},
        ],
        # "postprocessor_args": {
        #     "thumbnailsconvertor": ["-vf", "crop='min(iw,ih)':'min(iw,ih)'"], ## This turns album cover into square image, enabled in the future as selectable feature
        # },
    }

    with sp:
        try:
            with yt_dlp.YoutubeDL(ytdl_opts) as ytdl:
                ytdl.add_post_processor(LyricsPP(ytdl), when="after_move")
                # links of any kind (youtu.be, music.youtube.com...) go straight in, anything else is a search
                target = link if link.startswith(
                    "http") else f"ytsearch1:{link}"
                ytdl.download([target])

            sp.text = "Finishing lyrics..."
            pool.shutdown(wait=True)  # only waits for the last few stragglers
            sp.ok("✔")
        except KeyboardInterrupt:
            pool.shutdown(wait=False, cancel_futures=True)
            sp.fail("✘")
            print("Cancelled")
            return

    missing = state["downloaded"] - state["lyrics_ok"]
    if missing:
        print(f"No lyrics found for {missing} song(s)")


# https://open.spotify.com/track/7rdlpVEwdhbCyGz2Wf5r4U?si=7289b2593e9f4a8c
def spotiDownload(quality, fileForm, link):
    spotdl = load_spotdl()

    spotdl.downloader.settings["format"] = fileForm.lower()
    # lossless formats get no bitrate flag at all
    lossy = SPOTIFY_FORMATS[fileForm.lower()][1]
    spotdl.downloader.settings["bitrate"] = f"{quality}k" if lossy else None

    def download(song):
        spotdl.downloader.settings["lyrics_providers"] = [
            "genius", "musixmatch"]

        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        spotdl.downloader.loop = loop

        with yaspin(text="Downloading...", color="green") as sp:
            _, path = spotdl.download(song)
            sp.ok("✔")
        print(f"Saved to: {path}")

        spotdl.downloader.settings["lyrics_providers"] = []

    # spinner only around the search, never around prompts or downloads
    with yaspin(text="Searching...", color="green") as sp:
        songs = spotdl.search([link])
        sp.ok("✔")

    if not songs:
        print("Nothing found :(")
        return
    song = songs[0]

    if "open.spotify.com" not in link:
        print(f"{', '.join(song.artists)} - {song.name}")
        if not questionary.confirm("Download This?").ask():
            return
    
    download(song)

def downloaderMenu():

    options = ["Youtube", "Spotify", "SoudCloud", "Apple Music", "Exit"]

    selected = questionary.select(
        "Choose an option:",
        choices=options,
        pointer="👉"
    ).ask()

    # Handle the selection (selected will be None if the user presses Ctrl+C)
    if selected == "Youtube":

        print("Quality, Format, Link/Name (Don't mess up the spelling)")
        print("Type -help if you are stuck")
        # thing = input(">> ").strip()
        # if thing == "-help":
        #     printHelp()
        # else:
        #     parts = thing.split(maxsplit=2)

        #     quality = int(parts[0])
        #     form = parts[1]
        #     query = parts[2]
        params = ask_query(selected)
        if params:
            quality, form, link = params
            ytDownload(quality, form, link)

    elif selected == "Spotify":

        print("Quality, Format, Link/Name (Don't mess up the spelling)")
        print("Type -help if you are stuck")
        # thing = input(">> ").strip()

        # if thing == "-help":
        #     printHelp()
        # else:

        #     parts = thing.split(maxsplit=2)

        #     quality = int(parts[0])
        #     form = parts[1]
        #     query = parts[2]
        params = ask_query(selected)
        if params:
            quality, form, link = params

            spotiDownload(quality, form, link)
            # print(f"Int: {quality}")
            # print(f"String 1: {form}")
            # print(f"Rest: {query}")

    elif selected == "Exit" or selected is None:
        # print("Goodbye!")
        return
    else:
        print(f"{selected} is not available at the moment :(")
