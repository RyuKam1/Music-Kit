import json
import os
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from tempfile import TemporaryDirectory, mkdtemp
from threading import Event

import mutagen
from rapidfuzz import fuzz

import downloader
from download_queue import with_retries
from platforms import DIRECT, detect_source
from settings import Preferences
from song_match import (BATCH_THRESHOLD, REMASTER, SINGLE_THRESHOLD, VERSIONS, YT_OPTIONS,
                        Match, clean_name, normalize, youtube_entries)
from source_tags import read_source, write_source


@dataclass(frozen=True)
class Settings:
    mode: str
    codec: str = "mp3"
    quality: int = 320
    prefs: Preferences = field(default_factory=Preferences)


@dataclass(frozen=True)
class Song:
    filename: str
    title: str = ""
    artist: str = ""
    album: str = ""
    duration: float = 0

    def queries(self):
        terms = [self.filename]
        if self.title:
            terms.append(f"{self.artist} {self.title}".strip())
        if self.artist:
            terms.append(f"{self.artist} {self.filename}")
        if self.title and self.album:
            terms.append(f"{self.title} {self.album}")
        seen = set()
        for term in terms:
            key = normalize(term)
            if key and key not in seen:
                seen.add(key)
                yield term


@dataclass
class Job:
    path: Path
    status: str = "Queued"
    progress: str = ""
    song: Song | None = None
    matches: list[Match] = field(default_factory=list)
    rejected: set[str] = field(default_factory=set)
    next_query: int = 0
    chosen: Match | None = None
    message: str = ""
    original_stat: os.stat_result | None = None
    source_platform: str = ""
    source_url: str = ""
    audio_url: str = ""

    @property
    def name(self):
        return self.path.stem

    @property
    def score(self):
        return self.matches[0].score if self.matches else 0


def read_song(path):
    filename = clean_name(path.stem) or path.stem
    song = Song(filename)
    try:
        audio = mutagen.File(path, easy=True)
        if audio is not None:
            def tag(name):
                values = audio.get(name)
                return str(values[0]).strip() if values else ""

            song = Song(filename, tag("title"), tag("artist") or tag("albumartist"),
                        tag("album"), getattr(audio.info, "length", 0) or 0)
    except (mutagen.MutagenError, OSError, ValueError, TypeError):
        pass
    if song.title and song.artist and song.duration:
        return song
    # Some containers (e.g. Matroska or WAV) don't expose easy tags in Mutagen.
    try:
        result = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration:format_tags",
             "-of", "json", str(path)], capture_output=True, encoding="utf-8",
            timeout=10, check=True,
        )
        info = json.loads(result.stdout)["format"]
        tags = {key.lower(): value for key, value in info.get("tags", {}).items()}
        return Song(filename, song.title or tags.get("title", ""),
                    song.artist or tags.get("artist") or tags.get("album_artist", ""),
                    song.album or tags.get("album", ""),
                    song.duration or float(info.get("duration", 0)))
    except (subprocess.SubprocessError, KeyError, OSError, ValueError, TypeError):
        return song


def score_match(song, entry, threshold=BATCH_THRESHOLD):
    title = entry.get("title") or ""
    channel = entry.get("channel") or entry.get("uploader") or ""
    duration = entry.get("duration") or 0
    target = normalize(clean_name(song.title or song.filename))
    artist = normalize(song.artist)
    video = normalize(clean_name(title))
    uploader = normalize(channel).removesuffix(" topic")
    remastered = bool(REMASTER.search(video))
    wants_remaster = bool(REMASTER.search(target))
    if remastered and not wants_remaster:
        video = REMASTER.sub("", video).strip()
    titles = [video]
    if artist and video.startswith(artist + " "):
        titles.append(video[len(artist) + 1:])
    if not song.title and uploader:
        titles.append(f"{video} {uploader}")
    similarity = max(fuzz.token_sort_ratio(target, t) for t in titles)
    points, weight = similarity * .4, 40
    artist_score = 0
    if artist:
        channel_score = fuzz.ratio(artist.replace(" ", ""),
                                   uploader.removesuffix("vevo").replace(" ", ""))
        artist_score = max(channel_score, 75 if f" {artist} " in f" {video} " else 0)
        points += artist_score * .3
        weight += 30
    delta = None
    if song.duration and duration:
        delta = abs(song.duration - duration)
        points += max(0, 20 - max(0, delta - 3) * 2)
        weight += 20
    if channel:
        if channel.casefold().endswith(" - topic") or entry.get("channel_is_verified"):
            points += 10
        weight += 10
    score = round(100 * points / weight)
    if (artist and artist_score < 75) or similarity < SINGLE_THRESHOLD or (delta is not None and delta > 7):
        score = min(score, min(SINGLE_THRESHOLD, threshold) - 1)
    elif not artist or artist_score < 85 or similarity < 88 or delta is None:
        score = min(score, threshold - 1)
    if set(VERSIONS.findall(target)) != set(VERSIONS.findall(video)):
        score = max(0, score - 30)
    if remastered != wants_remaster:
        score = max(0, score - (20 if wants_remaster else 4))
    return Match(entry["id"], title, channel, duration, score)


def search_youtube(query, song, threshold=BATCH_THRESHOLD):
    return [score_match(song, entry, threshold) for entry in youtube_entries(query)]


def find_matches(job, stop, manual="", threshold=BATCH_THRESHOLD, retries=0):
    def search(text):
        return with_retries(lambda: search_youtube(text, job.song, threshold), retries, stop,
                            lambda message: setattr(job, "progress", message))

    queries = list(job.song.queries())
    found = {m.video_id: m for m in job.matches if m.video_id not in job.rejected}
    if manual:
        job.progress = "Searching manually"
        results = search(manual)
        if not results:
            job.message = "No manual results. Try another name or video link."
            return
        found = {m.video_id: m for m in results}
        job.rejected.difference_update(found)
    else:
        while job.next_query < len(queries) and not stop.is_set():
            job.progress = f"Searching {job.next_query + 1}/{len(queries)}"
            results = search(queries[job.next_query])
            job.next_query += 1
            for match in results:
                if match.video_id not in job.rejected:
                    found[match.video_id] = match
            if any(m.score >= threshold for m in found.values()):
                break
    job.matches = sorted(found.values(), key=lambda m: m.score, reverse=True)


def download_track(job, settings, folder, stop):
    import yt_dlp

    def progress(data):
        job.progress = downloader.youtube_progress(data, stop)

    paths = []
    template = str(folder).replace("%", "%%") + os.sep + "track.%(ext)s"
    options = downloader.youtube_audio_options(settings.quality, settings.codec, template,
                                               artwork=settings.prefs.artwork)
    options.update(YT_OPTIONS, progress_hooks=[progress], post_hooks=[paths.append])
    job.progress = "Downloading"
    with yt_dlp.YoutubeDL(options) as client:
        info = client.extract_info(job.chosen.url, download=True)
    if len(paths) != 1 or not Path(paths[0]).is_file():
        raise RuntimeError("Download did not produce a single audio file.")
    path = Path(paths[0])
    audio_url = info.get("webpage_url") or job.chosen.url
    write_source(path, job.source_platform or detect_source(audio_url) or "Youtube",
                 job.source_url or audio_url, audio_url)
    if settings.prefs.lyrics and settings.codec != "aac" and not stop.is_set():
        job.progress = "Adding lyrics"
        artist = info.get("artist") or job.song.artist or job.chosen.channel.removesuffix(" - Topic")
        lyrics = downloader.fetch_lyrics(info.get("track") or info.get("title"), artist,
                                         info.get("duration"))
        if lyrics:
            try:
                downloader.embed_lyrics(path, lyrics)
            except (mutagen.MutagenError, OSError, ValueError, TypeError):
                pass  # Optional lyrics should not block an otherwise valid download.
        write_source(path, job.source_platform or detect_source(audio_url) or "Youtube",
                     job.source_url or audio_url, audio_url)
    return path, info.get("duration") or job.chosen.duration


def verify_audio(path, expected):
    probe = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "a:0", "-show_entries",
         "stream=codec_type:format=duration", "-of", "default=nw=1:nk=1", str(path)],
        capture_output=True, text=True, timeout=30,
    )
    lines = probe.stdout.splitlines()
    if probe.returncode or len(lines) < 2 or lines[0] != "audio":
        raise ValueError("Missing or unreadable audio stream.")
    duration = float(lines[-1])
    if duration <= 0 or (expected and abs(expected - duration) > max(5, expected * .02)):
        raise ValueError("Downloaded duration does not match the original track.")
    decode = subprocess.run(
        ["ffmpeg", "-nostdin", "-v", "error", "-xerror", "-i", str(path),
         "-map", "0:a:0", "-f", "null", "-"],
        capture_output=True, timeout=120,
    )
    if decode.returncode:
        raise ValueError("Audio failed the decode check.")


def save_new(source, destination):
    destination.parent.mkdir(exist_ok=True)
    candidate = destination
    number = 2
    while True:
        try:
            output = candidate.open("xb")
            break
        except FileExistsError:
            candidate = destination.with_stem(f"{destination.stem} ({number})")
            number += 1
    try:
        with output, source.open("rb") as stream:
            shutil.copyfileobj(stream, output)
    except BaseException:
        candidate.unlink(missing_ok=True)
        raise
    return candidate


def install_track(job, staged, mode, stop):
    source = job.path
    target = source.with_suffix(staged.suffix)

    def unchanged():
        # Reading metadata and creating the backup can change access time.
        before, now = job.original_stat, source.stat()
        return (os.path.samestat(before, now) and before.st_size == now.st_size
                and before.st_mtime_ns == now.st_mtime_ns)

    if mode == "copy":
        return save_new(staged, source.parent / "Redownloaded" / target.name)
    if mode != "replace" or source.is_symlink() or not unchanged():
        raise ValueError("Original changed or is a link. Replacement cancelled.")
    if source != target and target.exists():
        raise FileExistsError(f"Already exists: {target.name}. Use copy mode.")
    backup = save_new(source, source.parent / "Originals" / source.name)
    if stop.is_set() or not unchanged():
        raise InterruptedError("Replacement cancelled; original kept.")
    if target == source:
        staged.replace(source)
    else:
        saved = save_new(staged, target)
        if stop.is_set() or not unchanged():
            raise InterruptedError("Original kept; new file saved separately.")
        source.unlink()
        target = saved
    job.message = f"Backup: {backup}"
    return target


def process(job, settings, stop: Event, action="search", manual="", *,
            threshold=BATCH_THRESHOLD, on_download=None):
    job.message = ""
    if job.song is None:
        job.original_stat = job.path.stat()
        job.song = read_song(job.path)
        saved = read_source(job.path)
        job.source_platform = saved.get("platform", "")
        job.source_url = saved.get("url", "")
        job.audio_url = saved.get("audio", "")
    stored = stored_source(job)
    if stored and action != "accept" and not manual and action != "decline":
        job.chosen = stored
        job.matches = [stored]
        job.message = f"Saved source: {job.source_platform or stored.channel} · {stored.url}"
        if settings.mode == "dry":
            return "Matched"
        if stop.is_set():
            return "Cancelled"
        if on_download:
            on_download()
        return save_download(job, settings, stop)
    if action != "accept":
        find_matches(job, stop, manual, threshold, settings.prefs.retries)
        if not job.matches:
            return "No match"
        best = job.matches[0]
        if manual or action == "decline" or best.score < threshold:
            return "Review"
        job.chosen = best
    if settings.mode == "dry":
        return "Matched"
    if stop.is_set():
        return "Cancelled"
    if on_download:
        on_download()
    return save_download(job, settings, stop)


def stored_source(job):
    audio = job.audio_url or ""
    platform = job.source_platform or detect_source(job.source_url) or detect_source(audio)
    if not audio and platform in DIRECT:
        audio = job.source_url
    if not audio:
        return None
    return Match("", job.song.title or job.name, job.source_platform or platform or "Saved source",
                 job.song.duration, 100, source_url=audio)


def save_download(job, settings, stop):
    with TemporaryDirectory(prefix=".music-kit-", dir=job.path.parent) as workspace:
        def fetch():
            folder = Path(mkdtemp(dir=workspace))
            staged, duration = download_track(job, settings, folder, stop)
            job.progress = "Verifying"
            verify_audio(staged, duration)
            return staged

        staged = with_retries(fetch, settings.prefs.retries, stop,
                              lambda message: setattr(job, "progress", message))
        if stop.is_set():
            return "Cancelled"
        saved = install_track(job, staged, settings.mode, stop)
        job.message = f"{saved}  {job.message}".strip()
    return "Saved"
