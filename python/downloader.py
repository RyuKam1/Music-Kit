import asyncio
import json
import re
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, wait
from copy import copy
from pathlib import Path
from threading import Event, Lock, local
from time import monotonic

from prompt_toolkit import prompt
from prompt_toolkit.completion import Completer, Completion
from prompt_toolkit.key_binding import KeyBindings
from prompt_toolkit.validation import ValidationError, Validator

from download_queue import (DownloadQueue, Duplicate, NeedsReview, Track, clean, finish_lyrics,
                            remember_source, save_track, set_filename, staged_download, with_retries)
from menus import confirm, select
from platforms import (ANY, CATALOG, DIRECT, MENU, as_download_link, catalog_tracks, detect_source,
                       media_tracks, pick_search_match, require_source, searchable_sources)
from progress import Progress
from settings import BITRATES, DEFAULT_FOLDER, credentials, preferences, worker_limit
from song_match import VERSIONS, Match, QuietLogger, normalize, search_candidates, search_score

_spotdl = None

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
VIDEO_FORMATS = {
    "mp4": ("MP4 video", False),
    "webm": ("WebM video", False),
    "mkv": ("MKV video", False),
}
YOUTUBE_FORMATS = {**YT_FORMATS, **VIDEO_FORMATS}

SPOTIFY_FORMATS = {
    "mp3": ("MP3", True),
    "m4a": ("AAC in .m4a", True),
    "opus": ("Opus", True),
    "ogg": ("Ogg Vorbis", True),
    "flac": ("FLAC", False),
    "wav": ("PCM, huge, few tags", False),
}

SOURCES = {
    source: SPOTIFY_FORMATS if source == "Spotify" else YOUTUBE_FORMATS if source in (ANY, "Youtube") else YT_FORMATS
    for source in (*MENU, ANY)
}
ALL_FORMATS = YOUTUBE_FORMATS.keys() | SPOTIFY_FORMATS.keys()
VBR_OK = {"mp3", "m4a", "aac", "vorbis"}
HELP = ("-h", "-help", "help")
PLATFORMS = ("-p", "-platforms")


def parse_query(text, source, prefs):
    formats = SOURCES[source]
    parts = text.strip().split(maxsplit=2)
    codec = prefs.codec(source)
    quality = prefs.quality
    query = text.strip()
    aliases = {"vorbis": "ogg"} if source == "Spotify" else {"ogg": "vorbis"}
    first = aliases.get(parts[0].lower(), parts[0].lower()) if parts else ""
    second = aliases.get(parts[1].lower(), parts[1].lower()) if len(parts) > 1 else ""
    requested = second if parts and parts[0].isdecimal() and len(parts) > 1 else first
    if requested in ALL_FORMATS and requested not in formats:
        if requested in VIDEO_FORMATS:
            raise ValueError("Video formats are only available for YouTube.")
        raise ValueError(f"Unsupported format on {source}. Try: " + ", ".join(formats))
    if first in formats:
        codec = first
        query = query[len(parts[0]):].strip()
    elif len(parts) >= 2 and parts[0].isdecimal() and second in formats:
        if second not in VIDEO_FORMATS and len(parts[0]) > 3:
            raise ValueError("Enter 32–320 kbps.")
        quality = int(parts[0])
        codec = second
        query = parts[2] if len(parts) == 3 else ""
    if not query:
        raise ValueError("Paste a link or type a song name. Type -h for help or -p for platforms.")
    found = as_download_link(query) if source == ANY else ""
    if found:
        detected = "Spotify" if found.startswith("spotify:") else detect_source(found)
        if not detected:
            raise ValueError("That link is not supported. Type -p to list supported platforms.")
        typed_quality = bool(parts) and parts[0].isdecimal() and second in formats
        if typed_quality or quality != prefs.quality:
            shown = f"{quality} {codec} {found}"
        elif codec != prefs.codec(detected):
            shown = f"{codec} {found}"
        else:
            shown = found
        return parse_query(shown, detected, prefs)
    if codec not in formats:
        raise ValueError(f"Unsupported format on {source}. Try: " + ", ".join(formats))
    if codec in VIDEO_FORMATS:
        if source not in (ANY, "Youtube"):
            raise ValueError("Video formats are only available for YouTube.")
        typed_height = bool(parts) and parts[0].isdecimal() and second in formats
        if typed_height:
            if not 144 <= quality <= 4320:
                raise ValueError("Enter a video height from 144 to 4320.")
        else:
            quality = 0
        return quality, codec, query
    if not formats[codec][1]:
        quality = 0
    elif not 32 <= quality <= 320:
        vbr = source != "Spotify" and codec in VBR_OK
        if not vbr or not 0 <= quality <= 10:
            raise ValueError("Enter 32–320 kbps" + (" or 0–10 VBR." if vbr else "."))
    return quality, codec, query


class QueryCompleter(Completer):
    def __init__(self, formats):
        self.formats = formats

    def get_completions(self, document, complete_event):
        text = document.text_before_cursor
        prefix, _, current = text.rpartition(" ")
        if prefix and not prefix.strip().isdecimal():
            return
        current = current.lower()
        options = {k: v[0] for k, v in self.formats.items()}
        if not prefix and current.isdecimal():
            options = {str(n): f"{n} kbps" for n in BITRATES}
        for opt, desc in options.items():
            if opt.startswith(current):
                yield Completion(opt, start_position=-len(current), display_meta=desc)


class QueryValidator(Validator):
    def __init__(self, source, prefs):
        self.source = source
        self.prefs = prefs

    def validate(self, document):
        text = document.text.strip()
        if text.lower() in HELP or text.lower() in PLATFORMS:
            return

        try:
            parse_query(text, self.source, self.prefs)
        except ValueError as error:
            raise ValidationError(message=str(error), cursor_position=len(document.text)) from error


def ask_query(source, prefs):
    keys = KeyBindings()
    codec = prefs.codec(source)
    quality = f"{prefs.quality} kbps" if SOURCES[source][codec][1] else "lossless"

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
                validator=QueryValidator(source, prefs),
                validate_while_typing=False,
                bottom_toolbar=f"Default: {codec.upper()} · {quality}   Tab: formats   -p: platforms   -h: help   Esc: back",
            )
        except (KeyboardInterrupt, EOFError):
            return None

        command = line.strip().lower()
        if command in HELP:
            printHelp(source)
            continue
        if command in PLATFORMS:
            printPlatforms()
            continue

        return parse_query(line, source, prefs)


def spotify_login_ok(client_id, client_secret):
    import base64
    token = base64.b64encode(f"{client_id}:{client_secret}".encode()).decode()
    request = urllib.request.Request(
        "https://accounts.spotify.com/api/token",
        data=urllib.parse.urlencode({"grant_type": "client_credentials"}).encode(),
        headers={"Authorization": f"Basic {token}", "Content-Type": "application/x-www-form-urlencoded"},
    )
    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            return response.status == 200
    except Exception:
        return False


def load_spotdl():
    global _spotdl
    if _spotdl is None:
        from spotdl import Spotdl
        from spotdl.utils.config import DEFAULT_CONFIG

        client_id, client_secret = credentials()
        custom = bool(client_id and client_secret)
        if custom and not spotify_login_ok(client_id, client_secret):
            print("Saved Spotify credentials were rejected. Using SpotDL defaults for this session.")
            custom = False
        _spotdl = Spotdl(
            client_id=client_id if custom else DEFAULT_CONFIG["client_id"],
            client_secret=client_secret if custom else DEFAULT_CONFIG["client_secret"],
            use_official_api=custom,
            no_cache=custom,
            downloader_settings={
                "output": str(DEFAULT_FOLDER / "{artist} - {title}"),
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


def has_lyrics(path):
    from mutagen import File

    try:
        audio = File(path)
    except Exception:
        return False
    if audio is None:
        return False
    tags = getattr(audio, "tags", None)
    if tags is not None and hasattr(tags, "getall") and tags.getall("USLT"):
        return True
    for key in ("©lyr", "lyrics", "LYRICS", "WM/Lyrics", "unsyncedlyrics"):
        try:
            value = audio.get(key) if hasattr(audio, "get") else None
        except Exception:
            value = None
        if value:
            return True
    return False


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


def printPlatforms():
    print("\nSUPPORTED PLATFORMS:\n")
    for name in MENU:
        print(f"  {name}")
    print("\nPaste a link from one of these, or type a song name. Type -p or -platforms to show this list again.\n")


def printHelp(source):
    print("""

SYNTAX:
    <URL or song name>                 use saved format and quality
    <format> <URL or song name>        change format for this download
    <quality> <format> <URL or name>   override both for this download
    -p, -platforms                     list supported platforms

  A song name asks which searchable platform to use.


SUPPORTED DOWNLOAD FORMATS:
""")
    print("  Most sources")
    for name, (desc, lossy) in YT_FORMATS.items():
        print(f"    {name:<10}{desc:<30}{'Lossy' if lossy else 'Lossless'}")
    print("  Spotify")
    for name, (desc, lossy) in SPOTIFY_FORMATS.items():
        print(f"    {name:<10}{desc:<30}{'Lossy' if lossy else 'Lossless'}")
    print("  YouTube video")
    for name, (desc, _) in VIDEO_FORMATS.items():
        print(f"    {name:<10}{desc}")

    print("""
QUALITY:

  320       320 kbps
  256       256 kbps
  192       192 kbps
  128       128 kbps

  For FLAC, ALAC and WAV, quality is ignored.
  For YouTube video, quality is ignored unless you type a height first, e.g. 720 mp4 <link>.
  Change the default bitrate in Settings → Download quality.
""")
    print("""  MP3, M4A, AAC and Vorbis also support quality values from 0 to 10,
  except on Spotify. Lower is better. You can also specify a bitrate.
""")

    print("""NOTE:

  Higher bitrate cannot restore missing source quality.
  Lossless formats do not improve an already-lossy source.
  Artwork support varies between formats.

=========================================================
""")


def youtube_video_options(height, fileForm, template):
    limit = f"[height<={height}]" if height else ""
    if fileForm == "mp4":
        selected = (f"bestvideo{limit}[ext=mp4]+bestaudio[ext=m4a]/best{limit}[ext=mp4]/"
                    f"bestvideo{limit}+bestaudio/best{limit}/best")
    elif fileForm == "webm":
        selected = (f"bestvideo{limit}[ext=webm]+bestaudio[ext=webm]/best{limit}[ext=webm]/"
                    f"bestvideo{limit}+bestaudio/best{limit}/best")
    else:
        selected = f"bestvideo{limit}+bestaudio/best{limit}/best"
    return {
        "format": selected,
        "merge_output_format": fileForm,
        "quiet": True,
        "no_warnings": True,
        "outtmpl": str(template),
        "postprocessors": [{"key": "FFmpegMetadata"}],
    }


def youtube_audio_options(quality, fileForm, template, *, artwork=True):
    artwork = artwork and fileForm not in ("aac", "wav")
    processors = [
        {"key": "FFmpegExtractAudio", "preferredcodec": fileForm,
         "preferredquality": str(quality) if YT_FORMATS[fileForm][1] else None},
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


def youtube_tracks(link):
    searching = not link.startswith(("http://", "https://"))
    single = [Track(link, link, preview_url=link)]
    if not searching and "list=" not in link and "/playlist" not in link:
        return single

    if searching:
        rows = []
        try:
            from ytmusicapi import YTMusic
            music = YTMusic()
            for kind in ("songs", "videos"):
                for item in music.search(link, filter=kind)[:6]:
                    video_id = item.get("videoId")
                    if not video_id:
                        continue
                    artists = item.get("artists") or []
                    if isinstance(artists, str):
                        artist = artists
                    else:
                        artist = ", ".join(part.get("name") or "" for part in artists if isinstance(part, dict) and part.get("name"))
                    rows.append((item.get("title") or "", artist, f"https://www.youtube.com/watch?v={video_id}"))
        except Exception:
            rows = []
        if not rows:
            import yt_dlp
            with yt_dlp.YoutubeDL({"extract_flat": True, "quiet": True, "logger": QuietLogger()}) as client:
                info = client.extract_info(f"ytsearch8:{link}", download=False)
            for entry in (info or {}).get("entries") or []:
                if entry and entry.get("id"):
                    rows.append((entry.get("title") or "", entry.get("channel") or entry.get("uploader") or "",
                                 f"https://www.youtube.com/watch?v={entry['id']}"))
        picked = pick_search_match(link, rows)
        if not picked:
            return []
        score, title, artist, url = picked
        return [Track(title or url, url, score=score, query=link, preview_url=url,
                      message=f"Search: {link} · {artist}".strip(" ·"))]

    import yt_dlp
    with yt_dlp.YoutubeDL({"extract_flat": True, "quiet": True, "logger": QuietLogger()}) as client:
        info = client.extract_info(link, download=False)
    entries = info.get("entries") or []
    if info.get("_type") != "playlist":
        return single

    tracks = []
    collection = info.get("title") or info.get("id") or "Playlist"
    for index, entry in enumerate(entries, 1):
        entry = entry or {}
        name = entry.get("title") or f"Track {index}"
        video_id = entry.get("id")
        if not video_id or entry.get("availability") == "private" or name in (
            "[Private video]", "[Deleted video]"
        ):
            tracks.append(Track(name, None, status="No match", message="Unavailable video",
                                playlist=True, collection=collection))
        else:
            url = f"https://www.youtube.com/watch?v={video_id}"
            tracks.append(Track(name, url, playlist=True, preview_url=url, collection=collection))
    return tracks


def youtube_progress(data, stop, video=False):
    if stop.is_set():
        raise InterruptedError("Cancelled")
    total = data.get("total_bytes") or data.get("total_bytes_estimate")
    if data["status"] == "finished":
        return "Merging" if video else "Converting"
    if total and total > 0 and data.get("downloaded_bytes") is not None:
        percent = max(0, min(100, int(100 * data["downloaded_bytes"] / total)))
        return f"Downloading {percent}%"
    return "Downloading"


def remux_video(path, codec):
    import subprocess

    target = path.with_suffix(f".{codec}")
    copied = subprocess.run(
        ["ffmpeg", "-y", "-i", str(path), "-c", "copy", str(target)],
        capture_output=True, text=True,
    )
    if copied.returncode or not target.is_file() or not target.stat().st_size:
        encoded = subprocess.run(
            ["ffmpeg", "-y", "-i", str(path), str(target)],
            capture_output=True, text=True,
        )
        if encoded.returncode or not target.is_file() or not target.stat().st_size:
            raise RuntimeError(f"Could not save the video as {codec}.")
    if path != target and path.exists():
        path.unlink()
    return target


def youtube_download(job, stop, quality, codec, folder, prefs):
    import yt_dlp

    def filename(info, *, incomplete=False):
        if not incomplete:
            artist = info.get("artist") or (info.get("uploader") or info.get("channel") or "").removesuffix(" - Topic")
            set_filename(job, prefs, folder, codec, artist, info.get("track") or info.get("title"))

    video = codec in VIDEO_FORMATS

    def progress(data):
        job.name = data.get("info_dict", {}).get("title") or job.name
        job.progress = youtube_progress(data, stop, video)

    def postprocess(data):
        if data["status"] == "started":
            job.progress = {"ExtractAudio": "Converting", "Metadata": "Adding tags",
                            "EmbedThumbnail": "Adding artwork"}.get(data["postprocessor"], "Finishing")

    job.progress = "Getting video" if video else "Getting audio"
    paths = []
    template = Path(str(folder).replace("%", "%%")) / "track.%(ext)s"
    options = (youtube_video_options(quality, codec, template) if video
               else youtube_audio_options(quality, codec, template, artwork=prefs.artwork))
    options.update(
        logger=QuietLogger(), noplaylist=True, playlistend=1,
        match_filter=filename,
        progress_hooks=[progress],
        postprocessor_hooks=[postprocess], post_hooks=[paths.append],
    )
    audio_url = job.chosen.url if job.chosen else job.target
    with yt_dlp.YoutubeDL(options) as client:
        info = client.extract_info(audio_url, download=True)
    if not info or len(paths) != 1:
        raise RuntimeError("No video found for this link." if video else "No audio found for this song.")
    remember_source(job, info.get("webpage_url") or audio_url)
    filename(info)
    job.name = info.get("title") or job.name
    path = Path(paths[0])
    if video and path.suffix.lower() != f".{codec}":
        path = remux_video(path, codec)
    artist = info.get("artist") or (info.get("uploader") or "").removesuffix(" - Topic")
    if not video and prefs.lyrics and codec != "aac":
        job.lyrics_query = (info.get("track") or job.name, artist, info.get("duration"))
    return path


def add_youtube_lyrics(job):
    lyrics = fetch_lyrics(*job.lyrics_query)
    if not lyrics or not embed_lyrics(job.path, lyrics):
        job.message = f"{job.path} · No lyrics found"


def playlist_workers(tracks):
    queued = sum(track.status == "Queued" for track in tracks)
    return max(1, min(queued, worker_limit()))


def run_download(title, query, lookup, download, finish, prefs, *, allow_single=False):
    download = staged_download(download, prefs)
    stop = Event()
    while True:
        tracks = []
        try:
            with Progress("Searching...", color="green", timed=True) as line:
                tracks = with_retries(lookup, prefs.retries, stop, line.update)
                if not tracks:
                    raise ValueError("No songs found.")
                job = tracks[0]
                if len(tracks) == 1 and not job.playlist:
                    if job.score < prefs.single_threshold:
                        job.status = "Review"
                    else:
                        line.update("Downloading...", color="blue", job=job)
                        save_track(job, download, stop)
                        if finish and job.lyrics_query:
                            line.timer.stop()
                            job.progress = "Adding lyrics"
                            finish_lyrics(job, finish)
                        job.status = "Saved"
                        line.done()
        except Duplicate as error:
            print(f"Skipped · {clean(error)}")
            return
        except NeedsReview as error:
            job.status = "Review" if job.matches else "No match"
            job.message = str(error)
        except KeyboardInterrupt:
            print("Cancelled")
            return
        except Exception as error:
            message = str(error) or type(error).__name__
            if not tracks:
                failed = Track(query, None, status="Failed", message=message, query=query)
                if DownloadQueue(title, [failed], download, finish=finish).run() == "retry":
                    continue
                return
            job.status, job.message = "Failed", message

        if job.status == "Saved":
            print(clean(job.message))
            return
        workers = 1
        if len(tracks) > 1 or job.playlist:
            choice = confirm(f"Download the entire collection ({len(tracks)} tracks)?").ask()
            if choice is False and allow_single:
                lookup = lambda: [Track(query, query)]
                continue
            if not choice:
                return
            workers = playlist_workers(tracks)
        DownloadQueue(title, tracks, download, finish=finish, workers=workers).run()
        return


def ytDownload(quality, fileForm, link, prefs):
    run_download(f"YouTube  /  {fileForm.upper()}", link, lambda: youtube_tracks(link),
                 lambda job, stop, folder: youtube_download(job, stop, quality, fileForm, folder, prefs),
                 add_youtube_lyrics, prefs, allow_single="/playlist" not in link)


def spotify_download(job, stop, song, folder, prefs):
    from spotdl.download.progress_handler import ProgressHandler, SongTracker

    # SpotDL normally maps the entire transfer to 40–70% of its overall workflow.
    class TrackProgress(SongTracker):
        def yt_dlp_progress_hook(self, data):
            job.progress = youtube_progress(data, stop)

        def ffmpeg_progress_hook(self, progress):
            job.progress = f"Converting {max(0, min(100, int(progress)))}%"

    class Handler(ProgressHandler):
        def get_new_tracker(self, song):
            return TrackProgress(self, song)

    def update(tracker, message):
        if stop.is_set() and message in ("Searching for song", "Getting audio meta"):
            raise InterruptedError("Cancelled")
        job.name = tracker.song.display_name
        job.progress = message

    if song.isrc is None:
        song.isrc = ""  # SpotDL passes this directly to Mutagen, which rejects None.
    engine = copy(load_spotdl().downloader)
    engine.errors = []
    engine.settings = engine.settings.copy()
    engine.settings["output"] = str(folder / "{title}")
    engine.settings["skip_album_art"] = not prefs.artwork
    if not prefs.artwork:
        song.cover_url = None
    engine.known_songs = {}
    engine.lyrics_providers = []
    job.progress = "Getting audio"
    handler = Handler(simple_tui=True, update_callback=update, web_ui=True)
    handler.progress_tracker.songs = {}
    handler.set_song_count(1)
    engine.progress_handler = handler
    try:
        song, path = asyncio.run(engine.async_search_and_download(song))
        if not path:
            raise RuntimeError(engine.errors[-1] if engine.errors else "No audio found.")
        job.name = song.display_name
        remember_source(job, song.download_url or job.preview_url, "Spotify")
        job.source_url = song.url or job.preview_url or job.source_url
        if prefs.lyrics and Path(path).suffix.lower() != ".aac":
            job.lyrics_query = (song,)
        return Path(path)
    finally:
        handler.progress_tracker.remove(song)


def add_spotify_lyrics(job):
    if job.path and has_lyrics(job.path):
        return
    if len(job.lyrics_query) != 1:
        return add_youtube_lyrics(job)
    song = job.lyrics_query[0]
    lyrics = None
    try:
        lyrics = load_spotdl().downloader.search_lyrics(song)
    except Exception:
        lyrics = None
    if not lyrics:
        lyrics = fetch_lyrics(
            getattr(song, "name", None) or job.name,
            getattr(song, "artist", None),
            getattr(song, "duration", None),
        )
    if not lyrics or not embed_lyrics(job.path, lyrics):
        job.message = f"{job.path} · No lyrics found"


def wait_for_lookup(future, job, stop, stage, timeout):
    job.progress = stage
    start = monotonic()
    while not stop.is_set():
        if wait([future], timeout=.25).done:
            return future.result()
        elapsed = int(monotonic() - start)
        if elapsed >= timeout:
            future.cancel()
            raise TimeoutError(f"{stage} timed out after {timeout}s. Retry this song.")
    future.cancel()
    raise InterruptedError("Cancelled")


def ranked_provider():
    from spotdl.providers.audio.ytmusic import YouTubeMusic

    class RankedYouTubeMusic(YouTubeMusic):
        def get_best_result(self, results):
            # Keep the scores SpotDL normally discards when returning just a URL.
            self.scores.update(results)
            return super().get_best_result(results)

    return RankedYouTubeMusic()


class SpotifyDownloads:
    def __init__(self, prefs, codec):
        self.prefs = prefs
        self.codec = codec
        self.lookup_limit = max(2, worker_limit())
        self.pool = ThreadPoolExecutor(max_workers=self.lookup_limit)
        self.lock = Lock()
        self.pending = {}
        self.video_locks = {}
        self.searchers = local()

    def lookup(self, link):
        from spotdl.utils.search import get_simple_songs

        songs = get_simple_songs([link])
        tracks = [Track(song.display_name, song, playlist=True, preview_url=song.url,
                        collection=song.list_name or song.album_name or "Playlist") for song in songs]
        self.upcoming = iter(tracks)
        return tracks

    def metadata(self, job, stop):
        from spotdl.utils.search import reinit_song

        # Count in-flight lookups too, so prefetch cannot queue ahead of audio searches.
        with self.lock:
            for key, (track, future) in list(self.pending.items()):
                if track.status == "Skipped":
                    future.cancel()
                    del self.pending[key]
            while len(self.pending) < self.lookup_limit:
                track = next(self.upcoming, None)
                if track is None:
                    break
                if track.status != "Skipped":
                    self.pending[id(track)] = (track, self.pool.submit(reinit_song, track.target))
            if id(job) in self.pending:
                future = self.pending[id(job)][1]
            else:
                future = self.pool.submit(reinit_song, job.target)
        try:
            return wait_for_lookup(future, job, stop, "Getting Spotify metadata", 60)
        finally:
            with self.lock:
                self.pending.pop(id(job), None)

    def search(self, song):
        if not hasattr(self.searchers, "provider"):
            self.searchers.provider = ranked_provider()
        provider = self.searchers.provider
        provider.scores = {}
        url = provider.search(song)
        ranked = sorted(provider.scores.items(), key=lambda item: (item[0].url == url, item[1]), reverse=True)
        matches = []
        seen = set()
        versions = set(VERSIONS.findall(normalize(song.name)))
        for result, score in ranked:
            if result.result_id not in seen:
                seen.add(result.result_id)
                if set(VERSIONS.findall(normalize(result.name))) != versions:
                    score = max(0, score - 30)
                matches.append(Match(result.result_id, result.name, result.author, result.duration, round(score)))
            if len(matches) == 5:
                break
        return url, matches

    def download(self, job, stop, folder):
        if job.metadata is None:
            job.metadata = self.metadata(job, stop) if job.playlist else job.target
        song = copy(job.metadata)
        set_filename(job, self.prefs, folder, self.codec, song.artist, song.name)
        if job.chosen:
            song.download_url = job.chosen.url
        elif not song.download_url:
            search = self.pool.submit(self.search, song)
            song.download_url, job.matches = wait_for_lookup(search, job, stop, "Searching YouTube Music", 30)
            if not song.download_url:
                raise NeedsReview("No audio match. Check other versions or search manually.")
            threshold = self.prefs.batch_threshold if job.playlist else self.prefs.single_threshold
            if job.matches and job.matches[0].score < threshold:
                job.chosen = job.matches[0]
                job.score = job.chosen.score
                raise NeedsReview(f"Possible match: {job.chosen.title} / {job.chosen.channel}")
        # SpotDL uses the YouTube video ID for its shared temporary audio file.
        url = urllib.parse.urlsplit(song.download_url)
        video_id = urllib.parse.parse_qs(url.query).get("v", [url.path.rsplit("/", 1)[-1]])[0]
        with self.lock:
            video_lock = self.video_locks.setdefault(video_id, Lock())
        if video_lock.locked():
            job.progress = "Waiting for same audio"
        with video_lock:
            if stop.is_set():
                raise InterruptedError("Cancelled")
            return spotify_download(job, stop, song, folder, self.prefs)


def spotiDownload(quality, fileForm, link, prefs):
    codec = fileForm.lower()
    collection = bool(re.search(r"(?:/|:)(?:playlist|album|artist)(?:/|:)", link))
    downloads = SpotifyDownloads(prefs, codec)

    def lookup():
        spotdl = load_spotdl()
        engine = spotdl.downloader
        engine.settings["format"] = codec
        engine.settings["bitrate"] = f"{quality}k" if SPOTIFY_FORMATS[codec][1] else None
        if collection:
            return downloads.lookup(link)
        songs = spotdl.search([link])
        tracks = [Track(song.display_name, song, preview_url=song.url) for song in songs]
        if len(tracks) == 1 and not link.startswith(("https://", "http://", "spotify:")):
            song = songs[0]
            tracks[0].score = search_score(link, song.name, song.artist)
            tracks[0].message = f"Search: {link}"
            tracks[0].query = link
        return tracks

    def download(job, stop, folder):
        if job.chosen and job.metadata is None:
            return youtube_download(job, stop, quality, "vorbis" if codec == "ogg" else codec, folder, prefs)
        return downloads.download(job, stop, folder)

    try:
        run_download(f"Spotify  /  {fileForm.upper()}", link, lookup, download, add_spotify_lyrics, prefs)
    finally:
        downloads.pool.shutdown(wait=False, cancel_futures=True)


def catalog_matches(job):
    song = job.target
    query = job.query or f"{song['artist']} {song['title']}".strip()
    matches = []
    for match in search_candidates(query):
        score = match.score
        channel = match.channel.casefold()
        if channel.endswith(" - topic") or channel.endswith("vevo"):
            score = min(100, score + 6)
        if song.get("duration") and match.duration:
            delta = abs(match.duration - song["duration"])
            if delta <= 3:
                score = min(100, score + 4)
            elif delta > 7:
                score = max(0, score - 25)
        matches.append(Match(match.video_id, match.title, match.channel, match.duration, score))
    return sorted(matches, key=lambda match: match.score, reverse=True)


def catalog_download(job, stop, quality, codec, folder, prefs):
    if stop.is_set():
        raise InterruptedError("Cancelled")
    if not job.chosen:
        job.progress = "Searching YouTube"
        job.matches = catalog_matches(job)
        if not job.matches:
            raise NeedsReview("No audio match. Check other versions or search manually.")
        best = job.matches[0]
        threshold = prefs.batch_threshold if job.playlist else prefs.single_threshold
        job.chosen = best
        job.score = best.score
        if best.score < threshold:
            raise NeedsReview(f"Possible match: {best.title} / {best.channel}")
    return youtube_download(job, stop, quality, codec, folder, prefs)


def mediaDownload(source, quality, fileForm, link, prefs):
    codec = "vorbis" if fileForm == "ogg" else fileForm
    allow_single = source == "Youtube" and "/playlist" not in link
    run_download(f"{source}  /  {fileForm.upper()}", link, lambda: media_tracks(source, link),
                 lambda job, stop, folder: youtube_download(job, stop, quality, codec, folder, prefs),
                 add_youtube_lyrics, prefs, allow_single=allow_single)


def catalogDownload(source, quality, fileForm, link, prefs):
    codec = "vorbis" if fileForm == "ogg" else fileForm
    run_download(f"{source}  /  {fileForm.upper()}", link, lambda: catalog_tracks(source, link),
                 lambda job, stop, folder: catalog_download(job, stop, quality, codec, folder, prefs),
                 add_youtube_lyrics, prefs)


def choose_search_source(query):
    menu = select(
        f'Download "{query}" from:',
        choices=[*searchable_sources(), "Back"],
        pointer="👉",
        use_search_filter=True,
        use_jk_keys=False,
    )

    @menu.application.key_bindings.add("escape", eager=True)
    def back(event):
        event.app.exit()

    selected = menu.ask()
    return None if selected in (None, "Back") else selected


def downloaderMenu():
    prefs = preferences()
    print("Paste a link or type a song name. Add a format first to override the default, e.g. flac <link> or mp4 <youtube link>.")
    print("Type -p to list platforms, -h for help, or Esc to go back.")
    while True:
        params = ask_query(ANY, prefs)
        if not params:
            return
        quality, file_form, link = params
        if link.startswith(("http://", "https://", "spotify:")):
            source = "Spotify" if link.startswith("spotify:") else detect_source(link)
            if not source:
                print("That link is not supported. Type -p to list supported platforms.")
                continue
        else:
            source = choose_search_source(link)
            if not source:
                continue
            if source == "Spotify":
                file_form = "ogg" if file_form == "vorbis" else file_form
                if file_form not in SPOTIFY_FORMATS:
                    print(f"{file_form} is not available on Spotify.")
                    continue
            elif file_form == "ogg":
                file_form = "vorbis"
        if file_form in VIDEO_FORMATS and source != "Youtube":
            print("Video formats are only available for YouTube.")
            continue
        try:
            require_source(source, link)
        except ValueError as error:
            print(error)
            continue
        if source == "Youtube":
            ytDownload(quality, file_form, link, prefs)
        elif source == "Spotify":
            spotiDownload(quality, "ogg" if file_form == "vorbis" else file_form, link, prefs)
        elif source in DIRECT:
            mediaDownload(source, quality, file_form, link, prefs)
        elif source in CATALOG:
            catalogDownload(source, quality, file_form, link, prefs)
