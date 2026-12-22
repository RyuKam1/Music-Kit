import asyncio
import re
import threading
import webbrowser
from collections import Counter, deque
from dataclasses import dataclass
from pathlib import Path

from prompt_toolkit.application import Application
from prompt_toolkit.data_structures import Point
from prompt_toolkit.filters import Condition
from prompt_toolkit.key_binding import KeyBindings
from prompt_toolkit.layout import HSplit, Layout, Window
from prompt_toolkit.layout.controls import FormattedTextControl
from prompt_toolkit.mouse_events import MouseButton, MouseEventType
from prompt_toolkit.styles import Style
from prompt_toolkit.utils import get_cwidth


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
})
FINISHED = {"Matched", "Saved", "Skipped", "Cancelled"}
STATUS_COLORS = {
    "Review": "review", "Failed": "error", "No match": "error",
    "Working": "busy", "Saved": "ok", "Matched": "ok",
}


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


def save_track(job, download, stop):
    job.path = download(job, stop)
    if not job.path or not job.path.is_file():
        raise RuntimeError("No audio file was saved.")
    job.message = str(job.path)


def finish_lyrics(job, finish):
    try:
        finish(job)
    except Exception as error:
        job.message = f"{job.path} · Lyrics unavailable: {error}"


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
    def __init__(self, title, jobs, download, finish=None):
        self.title = title
        self.jobs = jobs
        self.download = download
        self.finish = finish
        self.finishing = set()
        self.finish_slots = asyncio.Semaphore(4)
        self.pending = deque((job, "search", "") for job in jobs if job.status == "Queued")
        self.wake = asyncio.Event()
        self.stop = threading.Event()
        self.index = self.option = self.alternative = 0
        self.details = self.editing = self.confirm_exit = False
        self.exit_pressed = None
        self.normal = Condition(lambda: not self.editing and not self.confirm_exit and not self.stop.is_set())
        self.list_control = FormattedTextControl(
            self.rows, focusable=True, show_cursor=False,
            get_cursor_position=lambda: Point(0, self.alternative if self.details else self.index),
        )
        layout = HSplit([
            Window(FormattedTextControl(self.header), height=2),
            Window(self.list_control, wrap_lines=False, always_hide_cursor=True),
            Window(FormattedTextControl(self.footer), height=3),
            *self.extra_controls(),
        ])
        self.app = Application(
            layout=Layout(layout, focused_element=self.list_control),
            key_bindings=self.bindings(), style=STYLE, full_screen=True,
            mouse_support=True, refresh_interval=.2,
        )

    def extra_controls(self):
        return []

    @property
    def job(self):
        return self.jobs[self.index]

    @property
    def width(self):
        return max(20, self.app.output.get_size().columns - 2)

    def actions(self, job):
        if job.status == "Review":
            return ("Accept", "Check", "Skip") if job.preview_url else ("Accept", "Skip")
        return {"Queued": ("Skip",), "Failed": ("Retry", "Skip")}.get(job.status, ())

    def header(self):
        counts = Counter(job.status for job in self.jobs)
        done = sum(counts[key] for key in FINISHED)
        review = counts["Review"] + counts["No match"]
        return [
            ("class:heading", f" {self.title}"),
            ("class:dim", f"    {self.index + 1} of {len(self.jobs)}\n"),
            ("class:ok", f" Done {done}/{len(self.jobs)}"),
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
        for i, job in enumerate(self.jobs):
            selected = self.index == i
            buttons = self.buttons(i, job, selected)
            status = job.progress if job.status == "Working" else job.status
            if job.status == "Review":
                status = f"{job.score}%"
            color = STATUS_COLORS.get(job.status, "dim")
            space = self.width - 5 - get_cwidth(status) - sum(len(b[1]) for b in buttons)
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
            return [("class:review", " Stopping… waiting for the current operation to finish.")]
        if self.confirm_exit:
            return [
                ("class:review", " Stop and leave unfinished tracks?\n"),
                ("class:button", " [Yes (Y)]", self.exit_click(True)),
                ("class:button", " [No (N)]", self.exit_click(False)),
            ]
        return self.track_info()

    def track_info(self):
        job = self.job
        note = job.message or (job.progress if job.status == "Working" else job.status)
        return [("", " " + fit(job.name, self.width) + "\n"),
                ("class:error" if job.status == "Failed" else "class:dim",
                 " " + fit(note, self.width) + "\n"),
                ("class:dim", " ↑↓ Song · ←→ Action · Enter · Esc Back")]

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

    def perform(self, action):
        if action == "Skip":
            self.job.status = "Skipped"
            self.details = False
            self.option = 0
        elif action == "Check":
            webbrowser.open(self.job.preview_url)
        elif action == "Accept":
            self.enqueue("accept")
        elif action == "Retry" and self.download is None:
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
            self.app.invalidate()
            try:
                job.status = await self.process(job, action, text)
            except Exception as error:
                job.status = "Cancelled" if self.stop.is_set() else "Failed"
                job.message = str(error) or type(error).__name__
            self.app.invalidate()
        await asyncio.gather(*self.finishing)
        self.app.exit()

    def run(self):
        try:
            result = self.app.run(pre_run=lambda: self.app.create_background_task(self.worker()))
        finally:
            self.stop.set()
        if result == "retry":
            return result
        counts = Counter(job.status for job in self.jobs)
        print("  ".join(f"{status}: {n}" for status, n in counts.items()))
        for job in self.jobs:
            if job.status in ("Saved", "Failed"):
                print(f"{clean(job.name)}: {clean(job.message)}")
