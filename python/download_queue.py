import asyncio
import re
import threading
import webbrowser
from collections import Counter, deque
from dataclasses import dataclass, field
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Lock

from mutagen import File
from mutagen.id3 import TXXX
from mutagen.mp4 import MP4
from prompt_toolkit.application import Application
from prompt_toolkit.data_structures import Point
from prompt_toolkit.filters import Condition
from prompt_toolkit.key_binding import KeyBindings
from prompt_toolkit.layout import ConditionalContainer, HSplit, Layout, Window
from prompt_toolkit.layout.controls import FormattedTextControl
from prompt_toolkit.mouse_events import MouseButton, MouseEventType
from prompt_toolkit.styles import Style
from prompt_toolkit.utils import get_cwidth
from prompt_toolkit.widgets import TextArea

from progress import Timer, progress_bar, timed_status
from song_match import Match, search_candidates
from settings import DEFAULT_FOLDER, DEFAULT_VIDEO_FOLDER


STYLE = Style.from_dict({
    "heading": "bold #67e8f9",
    "dim": "#94a3b8",
    "selected": "bg:#20364d #ffffff",
    "active": "bg:#67e8f9 #082f49 bold",
    "button": "#93c5fd bold",
    "ok": "#86efac",
    "review": "#fcd34d",
    "error": "#fda4af",
    "busy": "#67e8f9",
    "searching": "#4ade80",
    "downloading": "#60a5fa",
    "converting": "#e879f9",
})
FINISHED = {"Matched", "Saved", "Skipped", "Cancelled"}
STATUS_COLORS = {
    "Review": "review", "Failed": "error", "No match": "error",
    "Saved": "ok", "Matched": "ok",
}
STAGE_COLORS = {"Searching": "searching", "Downloading": "downloading", "Converting": "converting"}


@dataclass
class Track:
    name: str
    target: object
    status: str = "Queued"
    progress: str = ""
    message: str = ""
    path: Path | None = None
    lyrics_query: tuple | None = None
    score: int = 100
    preview_url: str = ""
    playlist: bool = False
    query: str = ""
    matches: list[Match] = field(default_factory=list)
    chosen: Match | None = None
    metadata: object = None
    collection: str = ""
    filename: str = ""
    source_platform: str = ""
    source_url: str = ""
    audio_url: str = ""


class NeedsReview(Exception):
    pass


class Duplicate(Exception):
    pass


def with_retries(operation, retries, stop, report):
    for attempt in range(retries + 1):
        if stop.is_set():
            raise InterruptedError("Cancelled")
        try:
            return operation()
        except (NeedsReview, Duplicate, InterruptedError, PermissionError, FileExistsError,
                FileNotFoundError, ValueError):
            raise
        except Exception:
            if attempt == retries:
                raise
            report(f"Retrying {attempt + 1}/{retries}")
            if stop.wait(min(2 ** attempt, 8)):
                raise InterruptedError("Cancelled")


def clock(seconds):
    if not seconds:
        return "–:––"
    minutes, seconds = divmod(round(seconds), 60)
    return f"{minutes}:{seconds:02}"


def save_track(job, download, stop):
    job.path = download(job, stop)
    if not job.path or not job.path.is_file():
        raise RuntimeError("No file was saved.")
    stamp_job(job)
    job.message = str(job.path)


def finish_lyrics(job, finish):
    try:
        finish(job)
    except Exception as error:
        job.message = f"{job.path} · Lyrics unavailable: {error}"
    stamp_job(job)


def clean(text):
    return re.sub(r"[\x00-\x1f\x7f-\x9f]", " ", str(text))


def fit(text, width):
    text = clean(text)
    if get_cwidth(text) <= width:
        return text
    used = 0
    for index, char in enumerate(text):
        used += get_cwidth(char)
        if used >= width:
            return text[:index] + "…"
    return text


class DownloadQueue:
    def __init__(self, title, jobs, download, finish=None, *, workers=1):
        self.title = title
        self.jobs = jobs
        self.download = download
        self.finish = finish
        self.workers = workers
        self.timer = Timer()
        self.track_timers = {}
        self.active = 0
        self.finishing = set()
        self.finish_slots = asyncio.Semaphore(4)
        self.pending = deque((job, "search", "") for job in jobs if job.status == "Queued")
        self.wake = asyncio.Event()
        self.stop = threading.Event()
        self.index = self.option = self.alternative = 0
        self.details = self.editing = self.confirm_exit = False
        self.search_task = None
        self.search_note = ""
        self.exit_pressed = None
        self.normal = Condition(lambda: not self.editing and not self.confirm_exit and not self.stop.is_set())
        self.list_control = FormattedTextControl(
            self.rows, focusable=True, show_cursor=False,
            get_cursor_position=lambda: Point(0, self.alternative if self.details else self.index),
        )
        self.input = TextArea(height=1, multiline=False, prompt=" Search or YouTube URL: ")
        layout = HSplit([
            Window(FormattedTextControl(self.header), height=2),
            Window(self.list_control, wrap_lines=False, always_hide_cursor=True),
            Window(FormattedTextControl(self.footer), height=3),
            ConditionalContainer(self.input, filter=Condition(lambda: self.editing)),
        ])
        self.app = Application(
            layout=Layout(layout, focused_element=self.list_control),
            key_bindings=self.bindings(), style=STYLE, full_screen=True,
            mouse_support=True, refresh_interval=.2,
        )

    @property
    def job(self):
        return self.jobs[self.index]

    @property
    def width(self):
        return max(20, self.app.output.get_size().columns - 2)

    def actions(self, job):
        if self.details:
            if self.search_task:
                return ("Search", "Back")
            if not job.matches:
                return ("Search", "Open", "Skip", "Back") if job.preview_url else ("Search", "Skip", "Back")
            if job.preview_url and all(m.url != job.preview_url for m in job.matches):
                return ("Accept", "Open", "Search", "Original", "Skip", "Back")
            return ("Accept", "Open", "Search", "Skip", "Back")
        if job.status == "Review":
            return ("Accept", "Check", "Skip")
        if job.status in ("Failed", "No match"):
            if job.playlist and job.target is None and not job.chosen:
                return ("Check", "Skip")
            return ("Retry", "Check", "Skip")
        return ("Skip",) if job.status == "Queued" else ()

    def header(self):
        if self.details:
            return [("class:heading", " Check  /  " + fit(self.job.name, self.width - 11)),
                    ("class:dim", "\n " + fit(self.search_note or self.job.message, self.width - 1))]
        counts = Counter(job.status for job in self.jobs)
        done = sum(counts[key] for key in FINISHED)
        review = counts["Review"] + counts["No match"]
        total = len(self.jobs)
        elapsed = f" · {self.timer}"
        workers = f" · {self.workers} workers" if self.workers > 1 else ""
        position = f"    {self.index + 1} of {total}"
        if get_cwidth(self.title + workers + position + elapsed) + 1 > self.width:
            position = ""
        if get_cwidth(self.title + workers + elapsed) + 1 > self.width:
            workers = ""
        title = fit(self.title, self.width - len(workers + position + elapsed) - 1)
        bar = f" {progress_bar(100 * done / total)}" if total > 1 and self.width >= 68 else ""
        return [
            ("class:heading", f" {title}"),
            ("class:dim", f"{workers}{elapsed}{position}\n"),
            ("class:ok", f" Done {done}/{total}"),
            ("class:downloading", bar),
            ("class:review", f"   Review {review}" if review else ""),
            ("class:error", f"   Failed {counts['Failed']}"),
            ("class:dim", f"   Skipped {counts['Skipped']}"),
        ]

    def mouse(self, row, action=None):
        def handle(event):
            if not self.normal():
                return
            if event.event_type == MouseEventType.SCROLL_UP:
                self.move(-1)
            elif event.event_type == MouseEventType.SCROLL_DOWN:
                self.move(1)
            elif event.event_type == MouseEventType.MOUSE_UP:
                if self.details:
                    self.alternative = row
                else:
                    self.index = row
                self.option = 0
                if action and action in self.actions(self.job):
                    self.perform(action)
        return handle

    def buttons(self, row, job, selected):
        actions = self.actions(job)
        compact = self.width < (sum(len(label) + 3 for label in actions)
                                + (0 if self.details else 20))
        return [
            ("class:active" if selected and i == self.option else "class:button",
             f" [{label[:1] if compact else label}]", self.mouse(row, label))
            for i, label in enumerate(actions)
        ]

    def rows(self):
        result = []
        if self.details:
            if self.search_task:
                return [("class:searching", " Searching YouTube…")]
            for i, match in enumerate(self.job.matches):
                selected = i == self.alternative
                style = "class:selected" if selected else ""
                label = f"{match.score:3}%  {clock(match.duration)}  {match.title}  /  {match.channel}"
                result.append((style, (" › " if selected else "   ") + fit(label, self.width - 3),
                               self.mouse(i)))
                if i + 1 < len(self.job.matches):
                    result.append(("", "\n"))
            return result or [("class:review", " No candidates. Search by name or paste a YouTube link.")]

        for i, job in enumerate(self.jobs):
            selected = self.index == i
            buttons = self.buttons(i, job, selected)
            available = self.width - 5 - sum(len(b[1]) for b in buttons)
            status = job.progress if job.status == "Working" else job.status
            if job.status == "Review":
                status = f"{job.score}%"
            if job.status == "Working":
                color = STAGE_COLORS.get(status.partition(" ")[0], "busy")
            else:
                color = STATUS_COLORS.get(job.status, "dim")
            timer = self.track_timers.get(id(job))
            if timer and job.status in ("Working", "Saved", "Matched", "Failed"):
                status = timed_status(status, timer, available - 14)
            space = available - get_cwidth(status)
            name = fit(job.name, max(4, space - 2))
            leader = "─" * max(0, space - get_cwidth(name))
            click = self.mouse(i)
            result.extend([
                ("class:selected" if selected else "", (" › " if selected else "   ") + name, click),
                ("class:dim", f" {leader} ", click),
                ("class:" + color, status, click),
                *buttons,
            ])
            if i + 1 < len(self.jobs):
                result.append(("", "\n"))
        return result

    def exit_click(self, confirm):
        def handle(event):
            if event.event_type == MouseEventType.MOUSE_DOWN:
                self.exit_pressed = confirm if event.button == MouseButton.LEFT else None
            elif event.event_type == MouseEventType.MOUSE_UP:
                if self.confirm_exit and self.exit_pressed is confirm:
                    if confirm:
                        self.quit()
                    else:
                        self.confirm_exit = False
                self.exit_pressed = None
        return handle

    def footer(self):
        if self.stop.is_set():
            return [("class:review", " Stopping… waiting for active operations to finish.")]
        if self.confirm_exit:
            return [
                ("class:review", " Stop and leave unfinished tracks?\n"),
                ("class:button", " [Yes (Y)]", self.exit_click(True)),
                ("class:button", " [No (N)]", self.exit_click(False)),
            ]
        return self.track_info()

    def track_info(self):
        job = self.job
        if self.editing:
            return [("class:dim", " Enter to search · Esc to cancel")]
        if self.details:
            match = job.matches[self.alternative] if job.matches and not self.search_task else None
            description = match.url if match else job.preview_url
            return self.detail_footer(description)
        note = job.message or (job.progress if job.status == "Working" else job.status)
        check = " · C Check" if "Check" in self.actions(job) else ""
        return [("", " " + fit(job.name, self.width) + "\n"),
                ("class:error" if job.status == "Failed" else "class:dim",
                 " " + fit(note, self.width) + "\n"),
                ("class:dim", f" ↑↓ Song · ←→ Action · Enter{check} · Esc Back")]

    def detail_footer(self, description):
        hint = " ↑↓ Candidate · ←→ Action · Enter · Esc Back"
        if self.width < 48:
            hint = f" ←→ {self.actions(self.job)[self.option]} · Enter"
        return [("", " " + fit(description, self.width) + "\n"),
                *self.buttons(self.alternative, self.job, True),
                ("class:dim", "\n" + hint)]

    def move(self, step):
        if self.details:
            self.alternative = max(0, min(len(self.job.matches) - 1, self.alternative + step))
        else:
            self.index = max(0, min(len(self.jobs) - 1, self.index + step))
        self.option = 0

    def enqueue(self, action, text=""):
        self.job.status = "Queued"
        self.job.message = ""
        self.pending.appendleft((self.job, action, text))
        self.wake.set()
        self.details = False
        self.option = 0

    def check(self):
        job = self.job
        self.details = True
        self.option = 0
        self.alternative = job.matches.index(job.chosen) if job.chosen in job.matches else 0
        self.search_note = ""
        query = job.query or job.name
        if not job.matches and (job.query or job.target) and not query.startswith(("http://", "https://", "spotify:")):
            self.submit_search(query)

    def submit_search(self, text):
        self.option = self.alternative = 0
        self.search_note = f"Search: {text}"
        self.search_task = self.app.create_background_task(self.find_candidates(self.job, text))

    async def find_candidates(self, job, text):
        try:
            job.matches = await asyncio.to_thread(search_candidates, text)
            if not job.matches:
                self.search_note = "No results. Try another name or YouTube link."
        except Exception as error:
            job.matches = []
            self.search_note = f"Search failed: {error}"
        finally:
            if self.search_task is asyncio.current_task():
                self.search_task = None
                self.alternative = self.option = 0
                self.app.invalidate()

    def perform(self, action):
        if self.search_task and action in ("Back", "Search"):
            self.search_task.cancel()
            self.search_task = None
            self.option = 0
        if action == "Skip":
            self.job.status = "Skipped"
            self.details = False
            self.option = 0
        elif action == "Check":
            self.check()
        elif action == "Back":
            self.details = False
            self.option = 0
        elif action == "Search":
            self.editing = True
            self.input.text = ""
            self.app.layout.focus(self.input)
        elif action == "Open":
            matches = self.job.matches
            webbrowser.open(matches[self.alternative].url if matches else self.job.preview_url)
        elif action == "Original":
            webbrowser.open(self.job.preview_url)
        elif action == "Accept":
            if self.details:
                self.job.chosen = self.job.matches[self.alternative]
            self.enqueue("accept")
        elif action == "Retry" and self.job.target is None and not self.job.chosen:
            # A failed lookup has no track yet and could resolve to a whole playlist.
            self.app.exit(result="retry")
        elif action == "Retry":
            self.enqueue("retry")

    def quit(self):
        if all(job.status in FINISHED for job in self.jobs):
            self.app.exit()
        elif self.confirm_exit:
            self.stop.set()
            self.wake.set()
        else:
            self.exit_pressed = None
            self.confirm_exit = True

    def bindings(self):
        keys = KeyBindings()
        normal = self.normal
        confirming = Condition(lambda: self.confirm_exit and not self.stop.is_set())
        editing = Condition(lambda: self.editing)

        @keys.add("c", filter=normal)
        def check(event):
            if "Check" in self.actions(self.job):
                self.perform("Check")

        @keys.add("escape", filter=editing, eager=True)
        @keys.add("c-c", filter=editing)
        @keys.add("enter", filter=editing, eager=True)
        def submit(event):
            text = self.input.text.strip()
            self.editing = False
            self.app.layout.focus(self.list_control)
            if text and event.key_sequence[0].key == "c-m":
                self.submit_search(text)

        @keys.add("up", filter=normal)
        @keys.add("down", filter=normal)
        @keys.add("pageup", filter=normal)
        @keys.add("pagedown", filter=normal)
        def navigate(event):
            step = {"up": -1, "down": 1, "pageup": -10, "pagedown": 10}
            self.move(step[event.key_sequence[0].key])

        @keys.add("left", filter=normal)
        @keys.add("right", filter=normal)
        @keys.add("tab", filter=normal)
        def choose(event):
            step = -1 if event.key_sequence[0].key == "left" else 1
            self.option = (self.option + step) % max(1, len(self.actions(self.job)))

        @keys.add("enter", filter=normal)
        def activate(event):
            actions = self.actions(self.job)
            if actions:
                self.perform(actions[self.option])

        @keys.add("escape", filter=normal, eager=True)
        @keys.add("c-c", filter=normal)
        def leave(event):
            if self.details:
                self.perform("Back")
            else:
                self.quit()

        @keys.add("y", filter=confirming)
        @keys.add("c-c", filter=confirming)
        def confirm(event):
            self.quit()

        @keys.add("n", filter=confirming)
        @keys.add("escape", filter=confirming)
        def cancel(event):
            self.confirm_exit = False

        return keys

    async def finish_track(self, job):
        async with self.finish_slots:
            if not self.stop.is_set():
                await asyncio.to_thread(finish_lyrics, job, self.finish)
            job.status = "Saved"
            self.app.invalidate()

    async def process(self, job, action, text):
        await asyncio.to_thread(save_track, job, self.download, self.stop)
        if self.finish and job.lyrics_query:
            job.progress = "Adding lyrics"
            task = asyncio.create_task(self.finish_track(job))
            self.finishing.add(task)
            task.add_done_callback(self.finishing.discard)
            return "Working"
        return "Saved"

    async def worker(self):
        while not self.stop.is_set():
            if not self.pending:
                self.wake.clear()
                await self.wake.wait()
                continue
            job, action, text = self.pending.popleft()
            if job.status != "Queued":
                continue
            job.status, job.progress = "Working", "Starting"
            self.active += 1
            self.timer.start()
            self.track_timers[id(job)] = Timer()
            self.track_timers[id(job)].start()
            self.app.invalidate()
            try:
                job.status = await self.process(job, action, text)
            except Duplicate as error:
                job.status, job.message = "Skipped", str(error)
            except NeedsReview as error:
                job.status = "Review" if job.matches else "No match"
                job.message = str(error)
            except Exception as error:
                job.status = "Cancelled" if self.stop.is_set() else "Failed"
                job.message = str(error) or type(error).__name__
            finally:
                self.track_timers[id(job)].stop()
                self.active -= 1
                if not self.active:
                    self.timer.stop()
            self.app.invalidate()

    async def run_workers(self):
        await asyncio.gather(*(self.worker() for _ in range(self.workers)))
        await asyncio.gather(*self.finishing)
        self.app.exit()

    def run(self):
        try:
            result = self.app.run(pre_run=lambda: self.app.create_background_task(self.run_workers()))
        finally:
            self.stop.set()
        if result == "retry":
            return result
        counts = Counter(job.status for job in self.jobs)
        summary = "  ".join(f"{status}: {n}" for status, n in counts.items())
        print(f"{summary}  · {self.timer}" if self.track_timers else summary)
        for job in self.jobs:
            if job.status in ("Saved", "Failed"):
                timer = self.track_timers.get(id(job))
                elapsed = f" ({timer})" if timer else ""
                print(f"{clean(job.name)}{elapsed}: {clean(job.message)}")


PLATFORM = "MUSICKIT_PLATFORM"
URL = "MUSICKIT_URL"
AUDIO = "MUSICKIT_AUDIO"
KEYS = (PLATFORM, URL, AUDIO)


def _text(value):
    if isinstance(value, bytes):
        return value.decode("utf-8", "replace")
    if isinstance(value, (list, tuple)):
        return _text(value[0]) if value else ""
    return str(value or "")


def write_source(path, platform, url, audio=""):
    if not path or not url:
        return False
    try:
        tags = File(path)
        if tags is None:
            return False
        values = {PLATFORM: platform or "", URL: url, AUDIO: audio or url}
        if isinstance(tags, MP4) or path.suffix.lower() in {".m4a", ".mp4", ".alac"}:
            if tags.tags is None:
                tags.add_tags()
            for key, value in values.items():
                tags[f"----:com.apple.iTunes:{key}"] = [value.encode("utf-8")]
        elif hasattr(tags, "tags") and (tags.tags is None or tags.tags.__class__.__name__ == "ID3" or path.suffix.lower() in {".mp3", ".wav", ".aiff", ".aif"}):
            if tags.tags is None:
                tags.add_tags()
            for key, value in values.items():
                tags.tags.delall(f"TXXX:{key}")
                tags.tags.add(TXXX(encoding=3, desc=key, text=value))
        else:
            for key, value in values.items():
                tags[key] = value
        tags.save()
        return True
    except Exception:
        return False


def read_source(path):
    try:
        tags = File(path)
    except Exception:
        return {}
    if tags is None:
        return {}
    found = {}
    if isinstance(tags, MP4):
        for key in KEYS:
            found[key] = _text(tags.get(f"----:com.apple.iTunes:{key}"))
    elif getattr(tags, "tags", None) is not None and hasattr(tags.tags, "getall"):
        for key in KEYS:
            frames = tags.tags.getall(f"TXXX:{key}")
            found[key] = _text(frames[0].text) if frames else ""
    else:
        for key in KEYS:
            found[key] = _text(tags.get(key))
    if not found.get(URL) and not found.get(AUDIO):
        return {}
    return {
        "platform": found.get(PLATFORM, ""),
        "url": found.get(URL, ""),
        "audio": found.get(AUDIO, "") or found.get(URL, ""),
    }


def remember_source(job, audio_url, platform=""):
    from platforms import detect_source

    job.audio_url = audio_url or job.audio_url
    job.source_url = job.source_url or job.preview_url or audio_url
    job.source_platform = platform or job.source_platform or detect_source(job.source_url) or detect_source(audio_url) or ""


def stamp_job(job):
    url = job.source_url or job.preview_url
    audio = job.audio_url or url
    if job.path and url:
        write_source(job.path, job.source_platform, url, audio)


VIDEO_SUFFIXES = {".mp4", ".webm", ".mkv"}


def output_root(prefs, suffix):
    if suffix.lower() not in VIDEO_SUFFIXES:
        return prefs.folder
    if prefs.folder.resolve() == DEFAULT_FOLDER.resolve():
        return DEFAULT_VIDEO_FOLDER
    return prefs.folder.parent / "OutputVideo"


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
        playlist_name = safe_name(job.collection, "Playlist", 80) if prefs.playlist_folders and job.playlist else ""
        if playlist_name:
            destination /= playlist_name
            if destination.resolve().parent != prefs.folder.resolve():
                raise ValueError("Invalid playlist directory.")
        destination.mkdir(parents=True, exist_ok=True)
        job.lyrics_query = None
        with TemporaryDirectory(dir=destination) as folder:
            path = download(job, stop, folder=Path(folder))
            if not path or not path.is_file() or not path.stat().st_size:
                raise RuntimeError("No file was saved.")
            if stop.is_set():
                raise InterruptedError("Cancelled")
            root = output_root(prefs, path.suffix)
            destination = root / playlist_name if playlist_name else root
            if playlist_name and destination.resolve().parent != root.resolve():
                raise ValueError("Invalid playlist directory.")
            destination.mkdir(parents=True, exist_ok=True)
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
