import asyncio
import re
import shutil
import webbrowser
from pathlib import Path
from threading import Event

import questionary
from prompt_toolkit.filters import Condition
from prompt_toolkit.layout import ConditionalContainer
from prompt_toolkit.widgets import TextArea

import converter
import downloader
from download_queue import DownloadQueue, FINISHED, clean, fit
from menus import confirm, select
from progress import Progress
from redownload_core import Job, Settings, process
from song_match import BATCH_THRESHOLD, SINGLE_THRESHOLD


ACTIONS = {
    "Review": ("Accept", "Check", "Decline"),
    "No match": ("Retry", "Check", "Skip"),
    "Failed": ("Retry", "Check", "Skip"),
    "Matched": ("Check",),
    "Saved": ("Check",),
}


def clock(seconds):
    if not seconds:
        return "–:––"
    minutes, seconds = divmod(round(seconds), 60)
    return f"{minutes}:{seconds:02}"


class QueueView(DownloadQueue):
    def __init__(self, paths, settings, *, initial=None):
        self.settings = settings
        mode = {"copy": "Copies", "replace": "Replace + backup", "dry": "Dry run"}[settings.mode]
        jobs = [initial] if initial else [Job(Path(path)) for path in paths]
        super().__init__(f"Redownloader  /  {mode}", jobs, process)

    async def process(self, job, action, text):
        threshold = SINGLE_THRESHOLD if len(self.jobs) == 1 else BATCH_THRESHOLD
        return await asyncio.to_thread(self.download, job, self.settings, self.stop, action, text,
                                       threshold=threshold)

    def extra_controls(self):
        self.input = TextArea(height=1, multiline=False, prompt=" Search or YouTube URL: ")
        return [ConditionalContainer(self.input, filter=Condition(lambda: self.editing))]

    def actions(self, job):
        if self.details:
            if not job.matches:
                return ("Search", "Skip", "Back")
            if job.status in FINISHED:
                return ("Open", "Back")
            return ("Accept", "Open", "Search", "Skip", "Back")
        return ACTIONS.get(job.status, ())

    def header(self):
        if self.details:
            job = self.job
            song = job.song
            original = job.path.name
            if song:
                original = f"{song.artist}  {song.title or song.filename}  {clock(song.duration)}"
            return [("class:heading", " Check  /  " + fit(job.path.name, self.width - 11)),
                    ("", "\n Original: " + fit(original, self.width - 11))]
        return super().header()

    def rows(self):
        result = []
        if self.details:
            for i, match in enumerate(self.job.matches):
                selected = i == self.alternative
                style = "class:selected" if selected else ""
                label = f"{match.score:3}%  {clock(match.duration)}  {match.title}  /  {match.channel}"
                result.append((style, (" › " if selected else "   ") + fit(label, self.width - 3),
                               self.mouse(i)))
                if i + 1 < len(self.job.matches):
                    result.append(("", "\n"))
            return result or [("class:review", " No candidates. Search by name or paste a video link.")]

        return super().rows()

    def track_info(self):
        job = self.job
        if self.editing:
            return [("class:dim", " Enter to search · Esc to cancel")]
        match = job.chosen or (job.matches[0] if job.matches else None)
        if self.details and job.matches:
            match = job.matches[self.alternative]
        description = job.path.name
        if match:
            description = f"{match.title}  /  {match.channel}  {clock(match.duration)}"
            if job.song and job.song.duration and match.duration:
                description += f"  ({match.duration - job.song.duration:+.0f}s)"
        result = [("", " " + fit(description, self.width) + "\n")]
        actions = self.actions(job)
        short_help = f" ←→ {actions[self.option]} · Enter" if actions else " ↑↓ Song · Esc Back"
        if self.details:
            result.extend(self.buttons(self.alternative, job, True))
            help_text = " ↑↓ Candidate · ←→ Action · Enter · Esc Back"
            result.append(("class:dim", "\n" + (short_help if self.width < 48 else help_text)))
        else:
            note = job.message or (match.url if match else str(job.path))
            help_text = " ↑↓ Song · ←→ Action · Enter · C Check · Esc Back"
            result.extend([
                ("class:error" if job.status == "Failed" else "class:dim",
                 " " + fit(note, self.width) + "\n"),
                ("class:dim", short_help if self.width < 50 else help_text),
            ])
        return result

    def perform(self, action):
        job = self.job
        if action == "Check":
            self.details = True
            self.option = 0
            self.alternative = job.matches.index(job.chosen) if job.chosen in job.matches else 0
        elif action == "Back":
            self.details = False
            self.option = 0
        elif action == "Search":
            self.editing = True
            self.input.text = ""
            self.app.layout.focus(self.input)
        elif action == "Open":
            webbrowser.open(job.matches[self.alternative].url)
        elif action == "Retry":
            if job.chosen:
                self.enqueue("accept")
            else:
                job.next_query = 0
                job.matches.clear()
                job.rejected.clear()
                self.enqueue("search")
        elif action == "Accept":
            job.chosen = job.matches[self.alternative if self.details else 0]
            self.enqueue("accept")
        elif action == "Decline":
            job.rejected.add(job.matches.pop(0).video_id)
            self.enqueue("decline")
        else:
            super().perform(action)

    def bindings(self):
        keys = super().bindings()
        editing = Condition(lambda: self.editing)

        @keys.add("c", filter=self.normal)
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
                self.job.chosen = None
                self.enqueue("manual", text)

        return keys


def run_redownload(paths, settings):
    if len(paths) != 1:
        QueueView(paths, settings).run()
        return

    job = Job(Path(paths[0]))
    try:
        with Progress("Searching...") as line:
            job.status = process(job, settings, Event(), threshold=SINGLE_THRESHOLD,
                                 on_download=lambda: line.update("Downloading..."))
            if job.status in FINISHED:
                line.done()
    except KeyboardInterrupt:
        print("Cancelled")
        return
    except Exception as error:
        job.status, job.message = "Failed", str(error) or type(error).__name__

    if job.status == "Matched":
        print(f"{job.chosen.score}% · {clean(job.chosen.title)} · {job.chosen.url}")
    elif job.status == "Saved":
        print(clean(job.message))
    else:
        QueueView(paths, settings, initial=job).run()


def valid_bitrate(text):
    value = text.strip()
    if not value or (re.fullmatch(r"[0-9]{2,3}", value) and 32 <= int(value) <= 320):
        return True
    return "Enter 32–320 kbps, or press Enter for 320."


def redownloaderMenu():
    paths = converter.selectAudioFiles(("aac", "aif", "webm"))
    if not paths:
        return
    print(f"{len(paths)} file(s) selected.")
    mode = select(
        "Save redownloads separately?",
        choices=[
            questionary.Choice("Yes — save copies in Redownloaded/", "copy", shortcut_key="y"),
            questionary.Choice("No — replace and back up originals in Originals/", "replace", shortcut_key="n"),
            questionary.Choice("Dry run — search only, no files written", "dry", shortcut_key="d"),
        ],
        use_shortcuts=True,
        use_jk_keys=False,
        pointer="➜ ",
    ).ask()
    if not mode:
        return
    codec, quality = "mp3", 320
    if mode != "dry":
        if not shutil.which("ffprobe") or not shutil.which("ffmpeg"):
            print("FFmpeg and FFprobe are required for verified downloads. Dry run is available.")
            return
        codec = select(
            "Output format:",
            choices=[
                questionary.Choice(f"{name} — {description}" if name != description.lower() else name, name)
                for name, (description, _) in downloader.YT_FORMATS.items()
                if name != "aac"
            ],
            use_search_filter=True,
            use_jk_keys=False,
            pointer="➜ ",
        ).ask()
        if not codec:
            return
        quality = 0
        if downloader.YT_FORMATS[codec][1]:
            rate = questionary.autocomplete(
                "Bitrate in kbps (32–320, Tab for presets, Enter for 320):",
                choices=[rate for rate in downloader.QUALITIES if rate != "0"],
                mouse_support=True,
                match_middle=False,
                validate=valid_bitrate,
                validate_while_typing=False,
            ).ask()
            if rate is None:
                return
            quality = int(rate.strip() or "320")
    if mode == "replace" and not confirm(
        "Replace verified tracks and back up the originals? File extensions may change.",
        default=False,
    ).ask():
        return
    run_redownload(paths, Settings(mode, codec, quality))
