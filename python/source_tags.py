from mutagen import File
from mutagen.id3 import TXXX
from mutagen.mp4 import MP4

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
