import shutil
import sys
from contextlib import contextmanager
from time import monotonic

from yaspin import yaspin


class Timer:
    def __init__(self):
        self.started = None
        self.elapsed = 0

    def start(self):
        if self.started is None:
            self.started = monotonic()

    def stop(self):
        if self.started is not None:
            self.elapsed += monotonic() - self.started
            self.started = None

    def __str__(self):
        seconds = self.elapsed
        if self.started is not None:
            seconds += monotonic() - self.started
        minutes, seconds = divmod(int(seconds), 60)
        hours, minutes = divmod(minutes, 60)
        return (f"{hours}:" if hours else "") + f"{minutes:02}:{seconds:02}"


def progress_bar(percent):
    filled = max(0, min(10, int(percent // 10)))
    return "[" + "█" * filled + "░" * (10 - filled) + "]"


def timed_status(status, timer, width):
    elapsed = f" · {timer}"
    stage, _, value = status.rpartition(" ")
    if (value.endswith("%") and value[:-1].isdigit()
            and len(status) + len(elapsed) + 13 <= width):
        status = f"{stage} {progress_bar(int(value[:-1]))} {value}"
    return status + elapsed if len(status) + len(elapsed) <= width else status


class FrameStream:
    def __init__(self, stream):
        self.stream = stream
        self.first_frame = True

    def __getattr__(self, name):
        return getattr(self.stream, name)

    def write(self, text):
        if text in ("\r\x1b[K", "\x1b[?25l", "\x1b[?25h"):
            # Suppress Yaspin's separate clear and cursor writes to prevent flicker.
            return len(text)
        if text.startswith("\r"):
            if self.first_frame:
                text = "\x1b[?25l" + text
                self.first_frame = False
            text += "\x1b[K"
        return self.stream.write(text)


class Progress:
    def __init__(self, text, *, color="cyan", transient=False, timed=False):
        self.text = text
        self.color = color
        self.transient = transient
        self.spinner = None
        self.result = ""
        self.timer = Timer() if timed else None
        self.job = None

    def __str__(self):
        text = self.job.progress if self.job and self.job.progress else self.text
        return timed_status(text, self.timer, shutil.get_terminal_size().columns - 4)

    def __enter__(self):
        if self.timer:
            self.timer.start()
        if sys.stdout.isatty():
            # Yaspin renders str(text) on every frame, even between download callbacks.
            self.spinner = yaspin(text=self if self.timer else self._clip(self.text), color=self.color,
                                  stream=FrameStream(sys.stdout))
            self.spinner.start()
        elif not self.transient:
            print(self.text)
        return self

    @staticmethod
    def _clip(text):
        width = max(1, shutil.get_terminal_size().columns - 4)
        if text.isascii() and text.isprintable() and len(text) <= width:
            return text
        from download_queue import fit
        return fit(text, width)

    @contextmanager
    def paused(self):
        if not self.spinner:
            yield
            return
        with self.spinner.hidden():
            sys.stdout.write("\r\x1b[K")
            sys.stdout.flush()
            yield

    def update(self, text, *, color=None, job=None):
        self.job = job
        if color is not None:
            self.color = color
        if self.spinner:
            if color is not None:
                self.spinner.color = color
            if not self.timer:
                self.spinner.text = self._clip(text)
        elif text != self.text and not self.transient:
            print(text)
        self.text = text

    def done(self, text="All done!"):
        if self.timer:
            self.timer.stop()
            text += f" · {self.timer}"
        self.result = f"✔ {text}"

    def __exit__(self, exc_type, exc, tb):
        if self.timer:
            self.timer.stop()
        if self.spinner:
            result = ""
            try:
                self.spinner.stop()
                if self.result and not exc_type:
                    result = self._clip(self.result)
            finally:
                sys.stdout.write("\r" + result + "\x1b[K\x1b[?25h" + ("\n" if result else ""))
                sys.stdout.flush()
        elif self.result and not exc_type:
            print(self.result)
