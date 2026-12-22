import shutil
import sys

from yaspin import yaspin

from download_queue import fit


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
    def __init__(self, text):
        self.text = text
        self.spinner = None
        self.result = ""

    def __enter__(self):
        if sys.stdout.isatty():
            self.spinner = yaspin(text=self._clip(self.text), color="green",
                                  stream=FrameStream(sys.stdout))
            self.spinner.start()
        else:
            print(self.text)
        return self

    @staticmethod
    def _clip(text):
        return fit(text, max(1, shutil.get_terminal_size().columns - 4))

    def update(self, text):
        if self.spinner:
            self.spinner.text = self._clip(text)
        elif text != self.text:
            print(text)
        self.text = text

    def done(self, text="All done!"):
        self.result = f"✔ {text}"

    def __exit__(self, exc_type, exc, tb):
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
