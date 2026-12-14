import subprocess
import sys
from pathlib import Path
import tkinter as tk
from tkinter import filedialog
import questionary
from yaspin import yaspin

format_profiles = {
    "mp3": [
        "-map", "0", "-c:v", "copy", "-map_metadata", "0",
        "-c:a", "libmp3lame", "-b:a", "320k", "-q:a", "0",
        "-id3v2_version", "3"
    ],
    "flac": [
        "-map", "0", "-c:v", "copy", "-map_metadata", "0",
        "-c:a", "flac", "-compression_level", "8"
    ],
    "m4a": [
        "-map", "0", "-c:v", "copy", "-map_metadata", "0",
        "-c:a", "aac", "-b:a", "320k",
        "-disposition:v", "attached_pic"
    ],
    "alac": [
        "-map", "0", "-c:v", "copy", "-map_metadata", "0",
        "-c:a", "alac",
        "-disposition:v", "attached_pic"
    ],
    "ogg": [
        "-map", "0:a", "-map_metadata", "0",
        "-c:a", "libvorbis", "-q:a", "10"
    ],
    "opus": [
        "-map", "0:a", "-map_metadata", "0",
        "-c:a", "libopus", "-b:a", "256k", "-vbr", "on"
    ],
    "wav": [
        "-map", "0:a", "-map_metadata", "0",
        "-c:a", "pcm_s24le"
    ]
}


def convert(target_format: str) -> list[str]:
    if not target_format:
        return []

    fmt = target_format.lstrip(".").lower()
    if fmt not in format_profiles:
        print(f"Unsupported format: {fmt}")
        return []

    all_exts = " ".join(f"*.{ext}" for ext in format_profiles)
    fileTypes = [("Supported Audio", all_exts)] + [
        (f"{ext.upper()} files", f"*.{ext}") for ext in format_profiles
    ]

    root = tk.Tk()
    root.withdraw()
    root.attributes("-topmost", True)
    filePaths = filedialog.askopenfilenames(
        title="Select audio file(s)",
        filetypes=fileTypes
    )
    root.destroy()

    if not filePaths:
        print("No file selected.")
        return []

    converted_files = []
    total = len(filePaths)

    for idx, filePath in enumerate(filePaths, start=1):
        src = Path(filePath)
        output_ext = "m4a" if fmt == "alac" else fmt
        dst = src.with_suffix(f".{output_ext}")

        if dst == src:
            dst = src.with_name(f"{src.stem}_converted.{output_ext}")

        cmd = [
            "ffmpeg",
            "-hide_banner",
            "-loglevel", "error",
            "-y",
            "-i", str(src),
            *format_profiles[fmt],
            str(dst)
        ]

        try:
            with yaspin(text=f"[{idx}/{total}] Converting {src.name}...", color="green") as sp:
                subprocess.run(cmd, check=True)
                sp.ok("✔")
            print(f"Saved to: {dst}")
            converted_files.append(str(dst))
        except FileNotFoundError:
            print("Error: ffmpeg is not installed or not in PATH.")
            return []  # Exit immediately since FFmpeg won't work for remaining files
        except subprocess.CalledProcessError:
            print(f"Conversion failed for: {src.name}")
            # Continues to the next file instead of aborting the whole batch

    return converted_files



def converterMenu() -> None:
    try:
        selected = questionary.select(
            "Which file type is the target?",
            choices=list(format_profiles.keys()),
            use_search_filter=True,
            use_jk_keys=False,
            pointer="➜ "
        ).unsafe_ask()
    except KeyboardInterrupt:
        print("\nCancelled.")
        return

    convert(selected)
