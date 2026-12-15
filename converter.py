
import json
import shutil
import subprocess
from pathlib import Path
import tkinter as tk
from tkinter import filedialog
import questionary
from yaspin import yaspin

# format_profiles = {
#     "mp3": [
#         "-map", "0", "-c:v", "copy", "-map_metadata", "0",
#         "-c:a", "libmp3lame", "-b:a", "320k", "-q:a", "0",
#         "-id3v2_version", "3"
#     ],
#     "flac": [
#         "-map", "0", "-c:v", "copy", "-map_metadata", "0",
#         "-c:a", "flac", "-compression_level", "8"
#     ],
#     "m4a": [
#         "-map", "0", "-c:v", "copy", "-map_metadata", "0",
#         "-c:a", "aac", "-b:a", "320k",
#         "-disposition:v", "attached_pic"
#     ],
#     "alac": [
#         "-map", "0", "-c:v", "copy", "-map_metadata", "0",
#         "-c:a", "alac",
#         "-disposition:v", "attached_pic"
#     ],
#     "ogg": [
#         "-map", "0:a", "-map_metadata", "0",
#         "-c:a", "libvorbis", "-q:a", "10"
#     ],
#     "opus": [
#         "-map", "0:a", "-map_metadata", "0",
#         "-c:a", "libopus", "-b:a", "256k", "-vbr", "on"
#     ],
#     "wav": [
#         "-map", "0:a", "-map_metadata", "0",
#         "-c:a", "pcm_s24le"
#     ]
# }

AUDIO_MAP = ["-map", "0:a:0", "-map_metadata", "0", "-map_chapters", "0"]

format_profiles = {
    "mp3": {
        "name": "MP3",
        "ext": "mp3",
        "container": "mp3",
        "codec": "libmp3lame",
        "lossy": True,
        "quality": "320k CBR",
        "args": [
            "-c:a", "libmp3lame",
            "-b:a", "320k",
            "-id3v2_version", "3",
            "-write_id3v1", "1",
        ],
        "cover": "id3_apic",
        "lyrics": "id3_uslt",
        "metadata": "id3",
        "notes": "Maximum standard MP3 bitrate. Broad compatibility.",
    },

    "flac": {
        "name": "FLAC",
        "ext": "flac",
        "container": "flac",
        "codec": "flac",
        "lossy": False,
        "quality": "Lossless",
        "args": [
            "-c:a", "flac",
            "-compression_level", "8",
        ],
        "cover": "flac_picture",
        "lyrics": "vorbis_comments",
        "metadata": "vorbis_comments",
        "notes": "Lossless. Compression level affects size and speed, not audio quality.",
    },

    "m4a": {
        "name": "M4A (AAC)",
        "ext": "m4a",
        "container": "ipod",
        "codec": "aac",
        "lossy": True,
        "quality": "320k",
        "args": [
            "-c:a", "aac",
            "-b:a", "320k",
            "-movflags", "+faststart",
        ],
        "cover": "mp4_covr",
        "lyrics": "mp4_lyr",
        "metadata": "mp4_atoms",
        "notes": "AAC audio in an MP4 container. Excellent compatibility.",
    },

    "alac": {
        "name": "ALAC",
        "ext": "m4a",
        "container": "ipod",
        "codec": "alac",
        "lossy": False,
        "quality": "Lossless",
        "args": [
            "-c:a", "alac",
        ],
        "cover": "mp4_covr",
        "lyrics": "mp4_lyr",
        "metadata": "mp4_atoms",
        "notes": "Apple Lossless. Uses .m4a, not .alac.",
    },

    "ogg": {
        "name": "Ogg Vorbis",
        "ext": "ogg",
        "container": "ogg",
        "codec": "libvorbis",
        "lossy": True,
        "quality": "VBR quality 10",
        "args": [
            "-c:a", "libvorbis",
            "-q:a", "10",
        ],
        "cover": "vorbis_picture",
        "lyrics": "vorbis_comments",
        "metadata": "vorbis_comments",
        "notes": "Highest Vorbis quality setting. Large files.",
    },

    "opus": {
        "name": "Opus",
        "ext": "opus",
        "container": "ogg",
        "codec": "libopus",
        "lossy": True,
        "quality": "256k VBR",
        "args": [
            "-c:a", "libopus",
            "-b:a", "256k",
            "-vbr", "on",
            "-application", "audio",
        ],
        "cover": "vorbis_picture",
        "lyrics": "vorbis_comments",
        "metadata": "vorbis_comments",
        "notes": "High-quality VBR. Opus internally operates at 48 kHz.",
    },

    "wav": {
        "name": "WAV",
        "ext": "wav",
        "container": "wav",
        "codec": "pcm_s24le",
        "lossy": False,
        "quality": "Uncompressed PCM",
        "args": [
            "-c:a", "pcm_s24le",
        ],
        "cover": "id3_optional",
        "lyrics": "id3_optional",
        "metadata": "limited",
        "notes": "Uncompressed PCM. Bit depth should adapt to source.",
    },

    "aiff": {
        "name": "AIFF",
        "ext": "aiff",
        "container": "aiff",
        "codec": "pcm_s24be",
        "lossy": False,
        "quality": "Uncompressed PCM",
        "args": [
            "-c:a", "pcm_s24be",
            "-write_id3v2", "1",
        ],
        "cover": "id3_optional",
        "lyrics": "id3_uslt",
        "metadata": "id3",
        "notes": "Professional uncompressed audio. Big-endian PCM.",
    },

    "wma": {
        "name": "WMA",
        "ext": "wma",
        "container": "asf",
        "codec": "wmav2",
        "lossy": True,
        "quality": "192k",
        "args": [
            "-c:a", "wmav2",
            "-b:a", "192k",
        ],
        "cover": "asf_picture",
        "lyrics": "asf_lyrics",
        "metadata": "asf",
        "notes": "Legacy Windows format. Compatibility-oriented.",
    },

    "mka": {
        "name": "Matroska Audio (FLAC)",
        "ext": "mka",
        "container": "matroska",
        "codec": "flac",
        "lossy": False,
        "quality": "Lossless",
        "args": [
            "-c:a", "flac",
            "-compression_level", "8",
        ],
        "cover": "attached_picture",
        "lyrics": "container_dependent",
        "metadata": "matroska_tags",
        "notes": "Flexible container. Less compatible with ordinary music players.",
    },
}


# Formats where FFmpeg can map embedded artwork as an attached picture.
# Other formats are converted without explicitly mapping artwork streams.
ARTWORK_FORMATS = {
    "mp3",
    "flac",
    "m4a",
    "alac",
    "ogg",
    "opus",
    "mka",
}


def get_attached_pictures(file_path: Path) -> list[int]:
    """Find embedded cover artwork stream indexes using FFprobe."""

    ffprobe = shutil.which("ffprobe")

    if not ffprobe:
        return []

    cmd = [
        ffprobe,
        "-v", "error",
        "-show_entries", "stream=index:stream_disposition=attached_pic",
        "-of", "json",
        str(file_path),
    ]

    try:
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            check=True,
            timeout=30,
        )

        data = json.loads(result.stdout)

        return [
            stream["index"]
            for stream in data.get("streams", [])
            if stream.get("disposition", {}).get("attached_pic") == 1
        ]

    except (
        subprocess.CalledProcessError,
        subprocess.TimeoutExpired,
        json.JSONDecodeError,
        OSError,
        KeyError,
        TypeError,
    ):
        return []


def get_unique_output_path(src: Path, output_ext: str) -> Path:
    """Generate an output path without overwriting existing files."""

    dst = src.with_suffix(f".{output_ext}")

    # Avoid replacing the original file when source and target extensions match.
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
    """Check that FFmpeg produced a valid file containing an audio stream."""

    ffprobe = shutil.which("ffprobe")

    if not file_path.exists() or file_path.stat().st_size == 0:
        return False

    # If FFprobe is unavailable, retain basic file existence validation.
    if not ffprobe:
        return True

    cmd = [
        ffprobe,
        "-v", "error",
        "-select_streams", "a",
        "-show_entries", "stream=codec_type",
        "-of", "json",
        str(file_path),
    ]

    try:
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            check=True,
            timeout=30,
        )

        data = json.loads(result.stdout)

        return bool(data.get("streams"))

    except (
        subprocess.CalledProcessError,
        subprocess.TimeoutExpired,
        json.JSONDecodeError,
        OSError,
    ):
        return False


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

    profile = format_profiles[fmt]
    output_ext = profile["ext"]

    # Generate file selection filters from actual output extensions.
    supported_extensions = sorted({
        item["ext"] for item in format_profiles.values()
    })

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

    converted_files = []
    failed_files = []
    total = len(filePaths)

    # Artwork is mapped only when the target profile supports it.
    supports_artwork = fmt in ARTWORK_FORMATS

    for idx, filePath in enumerate(filePaths, start=1):
        src = Path(filePath)

        if not src.is_file():
            print(f"Skipping invalid file: {src}")
            failed_files.append(src.name)
            continue

        dst = get_unique_output_path(src, output_ext)

        # Build the base FFmpeg command.
        cmd = [
            ffmpeg,
            "-hide_banner",
            "-loglevel", "error",
            "-nostdin",
            "-n",
            "-i", str(src),
            *AUDIO_MAP,
        ]

        # Detect and map embedded cover artwork.
        picture_indexes = []

        if supports_artwork and profile.get("cover"):
            picture_indexes = get_attached_pictures(src)

        for picture_index in picture_indexes:
            cmd.extend(["-map", f"0:{picture_index}"])

        # Copy artwork without re-encoding it.
        if picture_indexes:
            cmd.extend([
                "-c:v", "copy",
                "-disposition:v:0", "attached_pic",
            ])

        # Apply the selected format's encoding profile.
        cmd.extend(profile["args"])

        # Never overwrite an existing output.
        cmd.append(str(dst))

        try:
            with yaspin(
                text=f"[{idx}/{total}] Converting {src.name}...",
                color="green"
            ) as sp:

                result = subprocess.run(
                    cmd,
                    capture_output=True,
                    text=True,
                    check=True,
                )

                if not verify_output(dst):
                    raise RuntimeError(
                        "Output validation failed: missing or invalid audio stream."
                    )

                sp.ok("✔")

            print(f"Saved to: {dst}")
            converted_files.append(str(dst))

        except FileNotFoundError:
            print("Error: FFmpeg could not be executed.")
            return converted_files

        except subprocess.CalledProcessError as e:
            error_message = e.stderr.strip() if e.stderr else "Unknown FFmpeg error."

            print(f"\nConversion failed for: {src.name}")
            print(f"FFmpeg error: {error_message}")

            failed_files.append(src.name)

            # Remove incomplete output files.
            if dst.exists():
                try:
                    dst.unlink()
                except OSError:
                    print(f"Warning: Could not remove incomplete file: {dst}")

        except RuntimeError as e:
            print(f"\nConversion validation failed for: {src.name}")
            print(e)

            failed_files.append(src.name)

            if dst.exists():
                try:
                    dst.unlink()
                except OSError:
                    print(f"Warning: Could not remove invalid file: {dst}")

        except OSError as e:
            print(f"\nFile operation failed for {src.name}: {e}")
            failed_files.append(src.name)

    # Display batch summary.
    print("\n" + "=" * 40)
    print("CONVERSION SUMMARY")
    print("=" * 40)
    print(f"Total files: {total}")
    print(f"Successful: {len(converted_files)}")
    print(f"Failed: {len(failed_files)}")

    if failed_files:
        print("\nFailed files:")

        for name in failed_files:
            print(f"  - {name}")

    print("=" * 40)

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

        if not selected:
            print("\nCancelled.")
            return

    except (KeyboardInterrupt, EOFError):
        print("\nCancelled.")
        return

    convert(selected)
