import re
from dataclasses import dataclass
from urllib.parse import parse_qs, urlsplit

from rapidfuzz import fuzz


SINGLE_THRESHOLD = 80
BATCH_THRESHOLD = 90
VERSIONS = re.compile(r"\b(?:live|remix|cover|karaoke|instrumental|slowed|sped up|"
                      r"nightcore|acoustic|extended|edit)\b")
REMASTER = re.compile(r"\b(?:(?:\d{4}|[248]k) )?remaster(?:ed)?(?: \d{4})?\b")


def normalize(text):
    return re.sub(r"[\W_]+", " ", text.casefold()).strip()


def clean_name(text):
    text = re.sub(r"^\s*\d{1,3}(?:\s*[-.)]\s+|_+)(?=\S)", "", text).replace("_", " ")
    text = re.sub(r"\b(?:\d{2,3}\s*kbps|official (?:music )?(?:audio|video)|"
                  r"lyrics? video|official visualizer|hd|hq)\b", " ", text, flags=re.I)
    text = re.sub(r"\[\s*\]|\(\s*\)", "", text)
    return " ".join(text.split()).strip(" -") or text.strip()


def search_score(query, title, artist=""):
    wanted = normalize(clean_name(query))
    full = normalize(clean_name(title))
    if not wanted or not full:
        return 0
    if not REMASTER.search(wanted):
        full = REMASTER.sub("", full).strip()
    artist = normalize(artist).removesuffix(" topic")
    candidates = [full]
    if artist:
        if full.startswith(artist + " "):
            candidates.append(full[len(artist) + 1:])
        else:
            candidates.append(f"{artist} {full}")
    score = round(max(fuzz.token_sort_ratio(wanted, name) for name in candidates))
    if set(VERSIONS.findall(full)) != set(VERSIONS.findall(wanted)):
        score = max(0, score - 30)
    return score


@dataclass(frozen=True)
class Match:
    video_id: str
    title: str
    channel: str
    duration: float
    score: int
    source_url: str = ""

    @property
    def url(self):
        return self.source_url or f"https://www.youtube.com/watch?v={self.video_id}"


def youtube_url(text):
    if not re.match(r"^https?://", text, re.I):
        return None
    parts = urlsplit(text)
    host = (parts.hostname or "").removeprefix("www.")
    if host == "youtu.be":
        video_id = parts.path.strip("/")
    elif host in ("youtube.com", "music.youtube.com", "m.youtube.com"):
        if parts.path == "/watch":
            video_id = parse_qs(parts.query).get("v", [""])[0]
        else:
            video_id = re.sub(r"^/(?:shorts|embed|live)/", "", parts.path)
    else:
        video_id = ""
    if not re.fullmatch(r"[\w-]{11}", video_id, re.ASCII):
        raise ValueError("Paste a YouTube video link or enter a song name.")
    return f"https://www.youtube.com/watch?v={video_id}"


class QuietLogger:
    def debug(self, message):
        pass

    warning = error = debug


YT_OPTIONS = {
    "quiet": True, "no_warnings": True, "logger": QuietLogger(),
    "noplaylist": True, "socket_timeout": 12, "retries": 1, "extractor_retries": 1,
}


def youtube_entries(query):
    import yt_dlp

    url = youtube_url(query)
    with yt_dlp.YoutubeDL({**YT_OPTIONS, "extract_flat": "in_playlist"}) as client:
        result = client.extract_info(url or f"ytsearch5:{query}", download=False)
    entries = [result] if url else (result or {}).get("entries") or []
    return [entry for entry in entries
            if entry and entry.get("id") and entry.get("title") and not entry.get("is_live")]


def search_candidates(query):
    matches = []
    direct_link = youtube_url(query)
    for entry in youtube_entries(query):
        channel = entry.get("channel") or entry.get("uploader") or ""
        score = 100 if direct_link else search_score(query, entry["title"], channel)
        matches.append(Match(entry["id"], entry["title"], channel, entry.get("duration") or 0, score))
    return sorted(matches, key=lambda match: match.score, reverse=True)
