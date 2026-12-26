import asyncio
import shutil
from pathlib import Path
from threading import Event

import questionary

import converter
import downloader
from download_queue import DownloadQueue, FINISHED, clean, clock, fit
from menus import confirm, select
from progress import Progress
from redownload_core import Job, Settings, process
from settings import preferences, worker_limit


ACTIONS = {
    "Review": ("Accept", "Check", "Decline"),
    "No match": ("Retry", "Check", "Skip"),
    "Failed": ("Retry", "Check", "Skip"),
    "Matched": ("Check",),
    "Saved": ("Check",),
}


class QueueView(DownloadQueue):
    def __init__(self, paths, settings, *, initial=None):
        self.settings = settings
        mode = {"copy": "Copies", "replace": "Replace + backup", "dry": "Dry run"}[settings.mode]
        jobs = [initial] if initial else [Job(Path(path)) for path in paths]
        workers = 1 if len(jobs) == 1 else max(1, min(len(jobs), worker_limit()))
        super().__init__(f"Redownloader  /  {mode}", jobs, process, workers=workers)

    async def process(self, job, action, text):
        prefs = self.settings.prefs
        threshold = prefs.single_threshold if len(self.jobs) == 1 else prefs.batch_threshold
        return await asyncio.to_thread(self.download, job, self.settings, self.stop, action, text,
                                       threshold=threshold)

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
        if self.details:
            return self.detail_footer(description)
        actions = self.actions(job)
        short_help = f" ←→ {actions[self.option]} · Enter" if actions else " ↑↓ Song · Esc Back"
        note = job.message or (match.url if match else str(job.path))
        help_text = " ↑↓ Song · ←→ Action · Enter · C Check · Esc Back"
        return [
            ("", " " + fit(description, self.width) + "\n"),
            ("class:error" if job.status == "Failed" else "class:dim",
             " " + fit(note, self.width) + "\n"),
            ("class:dim", short_help if self.width < 50 else help_text),
        ]

    def submit_search(self, text):
        self.job.chosen = None
        self.enqueue("manual", text)

    def perform(self, action):
        job = self.job
        if action == "Check":
            self.details = True
            self.option = 0
            self.alternative = job.matches.index(job.chosen) if job.chosen in job.matches else 0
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


def run_redownload(paths, settings):
    if len(paths) != 1:
        QueueView(paths, settings).run()
        return

    job = Job(Path(paths[0]))
    try:
        with Progress("Working...", color="green", timed=True) as line:
            job.status = process(job, settings, Event(), threshold=settings.prefs.single_threshold,
                                 on_download=lambda: line.update("Downloading...", color="blue", job=job))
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
    prefs = preferences()
    codec = prefs.codec("Youtube")
    if mode != "dry":
        if not shutil.which("ffprobe") or not shutil.which("ffmpeg"):
            print("FFmpeg and FFprobe are required for verified downloads. Dry run is available.")
            return
        codec = select(
            f"Output format (lossy formats use {prefs.quality} kbps):",
            choices=[
                questionary.Choice(f"{name} — {description}" if name != description.lower() else name, name)
                for name, (description, _) in downloader.YT_FORMATS.items()
                if name != "aac"
            ],
            default=codec,
            use_search_filter=True,
            use_jk_keys=False,
            pointer="➜ ",
        ).ask()
        if not codec:
            return
    if mode == "replace" and not confirm(
        "Replace verified tracks and back up the originals? File extensions may change.",
        default=False,
    ).ask():
        return
    quality = prefs.quality if downloader.YT_FORMATS[codec][1] else 0
    run_redownload(paths, Settings(mode, codec, quality, prefs))
