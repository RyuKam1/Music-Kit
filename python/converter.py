import json
import shutil
import subprocess
import tkinter as tk
from pathlib import Path
from tkinter import filedialog

from menus import select
from progress import Progress

AUDIO_MAP = ["-map", "0:a:0", "-map_metadata", "0", "-map_chapters", "0"]

format_profiles = {
    "mp3": ["-c:a", "libmp3lame", "-b:a", "320k", "-id3v2_version", "3", "-write_id3v1", "1"],
    "flac": ["-c:a", "flac", "-compression_level", "8"],
    "m4a": ["-c:a", "aac", "-b:a", "320k", "-movflags", "+faststart"],
    "alac": ["-c:a", "alac"],
    "ogg": ["-c:a", "libvorbis", "-q:a", "10"],
    "opus": ["-c:a", "libopus", "-b:a", "256k", "-vbr", "on", "-application", "audio"],
    "wav": ["-c:a", "pcm_s24le"],
    "aiff": ["-c:a", "pcm_s24be", "-write_id3v2", "1"],
    "wma": ["-c:a", "wmav2", "-b:a", "192k"],
    "mka": ["-c:a", "flac", "-compression_level", "8"],
}

ARTWORK_FORMATS = {"mp3", "flac", "m4a", "alac", "ogg", "opus", "mka"}


def output_extension(fmt):
    return "m4a" if fmt == "alac" else fmt


def probe_streams(file_path: Path, *options) -> list[dict]:
    try:
        result = subprocess.run(
            ["ffprobe", "-v", "error", *options, "-of", "json", str(file_path)],
            capture_output=True,
            text=True,
            check=True,
            timeout=30,
        )
        return json.loads(result.stdout).get("streams", [])
    except (subprocess.SubprocessError, json.JSONDecodeError, OSError):
        return []


def get_attached_pictures(file_path: Path) -> list[int]:
    streams = probe_streams(file_path, "-show_entries", "stream=index:stream_disposition=attached_pic")
    return [
        stream["index"] for stream in streams
        if "index" in stream and stream.get("disposition", {}).get("attached_pic") == 1
    ]


def get_unique_output_path(src: Path, output_ext: str) -> Path:
    dst = src.with_suffix(f".{output_ext}")

    if dst == src or dst.exists():
        dst = src.with_name(f"{src.stem}_converted.{output_ext}")

    counter = 2

    while dst.exists():
        dst = src.with_name(
            f"{src.stem}_converted_{counter}.{output_ext}"
        )
        counter += 1

    return dst


def verify_output(file_path: Path) -> bool:
    if not file_path.is_file() or file_path.stat().st_size == 0:
        return False
    if not shutil.which("ffprobe"):
        return True
    return bool(probe_streams(file_path, "-select_streams", "a", "-show_entries", "stream=codec_type"))


def selectAudioFiles(extra_extensions=()) -> list[str]:
    supported_extensions = sorted({output_extension(fmt) for fmt in format_profiles}.union(extra_extensions))

    all_exts = " ".join(f"*.{ext}" for ext in supported_extensions)

    fileTypes = [("Supported Audio", all_exts)] + [
        (f"{ext.upper()} files", f"*.{ext}")
        for ext in supported_extensions
    ]

    root = None

    try:
        root = tk.Tk()
        root.withdraw()
        root.attributes("-topmost", True)

        filePaths = filedialog.askopenfilenames(
            title="Select audio file(s)",
            filetypes=fileTypes
        )

    except tk.TclError as e:
        print(f"File selection error: {e}")
        return []

    finally:
        if root is not None:
            try:
                root.destroy()
            except tk.TclError:
                pass

    if not filePaths:
        print("No file selected.")
        return []

    return list(filePaths)


def convert(target_format: str) -> list[str]:
    if not target_format:
        return []

    fmt = target_format.lstrip(".").lower()

    if fmt not in format_profiles:
        print(f"Unsupported format: {fmt}")
        return []

    ffmpeg = shutil.which("ffmpeg")

    if not ffmpeg:
        print("Error: FFmpeg is not installed or not available in PATH.")
        return []

    output_ext = output_extension(fmt)
    filePaths = selectAudioFiles()
    if not filePaths:
        return []

    converted_files = []
    failed_files = []
    total = len(filePaths)

    supports_artwork = fmt in ARTWORK_FORMATS

    for idx, filePath in enumerate(filePaths, start=1):
        src = Path(filePath)

        if not src.is_file():
            print(f"Skipping invalid file: {src}")
            failed_files.append(src.name)
            continue

        dst = get_unique_output_path(src, output_ext)

        cmd = [
            ffmpeg,
            "-hide_banner",
            "-loglevel", "error",
            "-nostdin",
            "-n",
            "-i", str(src),
            *AUDIO_MAP,
        ]

        picture_indexes = get_attached_pictures(src) if supports_artwork else []
        for picture_index in picture_indexes:
            cmd.extend(["-map", f"0:{picture_index}"])

        if picture_indexes:
            cmd.extend([
                "-c:v", "copy",
                "-disposition:v:0", "attached_pic",
            ])

        cmd.extend(format_profiles[fmt])
        cmd.append(str(dst))

        try:
            with Progress(f"[{idx}/{total}] Converting {src.name}...", color="magenta") as sp:
                subprocess.run(cmd, capture_output=True, text=True, check=True)

                if not verify_output(dst):
                    raise RuntimeError(
                        "Output validation failed: missing or invalid audio stream."
                    )

                sp.done(f"[{idx}/{total}] Converted {src.name}")

            print(f"Saved to: {dst}")
            converted_files.append(str(dst))

        except FileNotFoundError:
            print("Error: FFmpeg could not be executed.")
            return converted_files

        except (subprocess.CalledProcessError, RuntimeError) as e:
            message = e.stderr.strip() if isinstance(e, subprocess.CalledProcessError) and e.stderr else str(e)
            print(f"\nConversion failed for {src.name}: {message}")
            failed_files.append(src.name)
            try:
                dst.unlink(missing_ok=True)
            except OSError:
                print(f"Warning: Could not remove incomplete file: {dst}")

        except OSError as e:
            print(f"\nFile operation failed for {src.name}: {e}")
            failed_files.append(src.name)

    if failed_files:
        print("\nFailed files:")

        for name in failed_files:
            print(f"  - {name}")

    print("=" * 40)

    return converted_files


def converterMenu() -> None:
    try:
        selected = select(
            "Which file type is the target?",
            choices=list(format_profiles),
            use_search_filter=True,
            use_jk_keys=False,
            pointer="➜ "
        ).unsafe_ask()

        if not selected:
            print("\nCancelled.")
            return

    except (KeyboardInterrupt, EOFError):
        print("\nCancelled.")
        return

    convert(selected)
