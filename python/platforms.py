import json
import re
import urllib.parse
import urllib.request
from html import unescape
from urllib.parse import parse_qs, urlsplit

from download_queue import Track
from song_match import QuietLogger, search_score

USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) MusicKit/0.1"
ITUNES = "https://itunes.apple.com"

# Direct sources download audio from the pasted link. Catalog sources only read
# the title and artist, then match that song on YouTube.
DIRECT = {
    "Youtube": {
        "hosts": ("youtube.com", "youtu.be", "youtube-nocookie.com", "music.youtube.com", "m.youtube.com"),
        "search": "ytsearch1:",
    },
    "SoundCloud": {
        "hosts": ("soundcloud.com", "snd.sc", "on.soundcloud.com", "m.soundcloud.com"),
        "search": "scsearch1:",
    },
    "TikTok": {"hosts": ("tiktok.com", "vm.tiktok.com", "vt.tiktok.com", "m.tiktok.com")},
    "Instagram": {"hosts": ("instagram.com", "instagr.am")},
    "Facebook": {"hosts": ("facebook.com", "fb.watch", "fb.com", "m.facebook.com")},
    "Bandcamp": {"hosts": ("bandcamp.com",)},
    "Mixcloud": {"hosts": ("mixcloud.com",)},
    "Audiomack": {"hosts": ("audiomack.com",)},
}
CATALOG = {
    "Spotify": {"hosts": ("spotify.com", "open.spotify.com"), "search": True},
    "Apple Music": {"hosts": ("music.apple.com", "itunes.apple.com", "geo.music.apple.com"), "search": True},
    "Tidal": {"hosts": ("tidal.com", "listen.tidal.com")},
    "Deezer": {"hosts": ("deezer.com", "deezer.page.link", "dzr.page.link")},
}
MENU = (
    "Youtube", "Spotify", "SoundCloud", "Apple Music", "Tidal", "Deezer",
    "TikTok", "Instagram", "Facebook", "Bandcamp", "Mixcloud", "Audiomack",
)
ANY = "Paste any link"


def is_url(text):
    return text.startswith(("http://", "https://"))


def host_of(url):
    host = (urlsplit(url).hostname or "").lower()
    return host[4:] if host.startswith("www.") else host


def host_matches(host, allowed):
    return any(host == item or host.endswith("." + item) for item in allowed)


def source_hosts(source):
    spec = DIRECT.get(source) or CATALOG.get(source) or {}
    return spec.get("hosts", ())


def detect_source(url):
    host = host_of(url)
    for source in MENU:
        if host_matches(host, source_hosts(source)):
            return source
    return None


def require_source(source, text):
    if text.startswith("spotify:") and source == "Spotify":
        return
    if not is_url(text):
        spec = DIRECT.get(source) or CATALOG.get(source) or {}
        if spec.get("search"):
            return
        raise ValueError(f"{source} needs a link.")
    found = detect_source(text)
    if found != source:
        names = ", ".join(MENU)
        if found:
            raise ValueError(f"That link is from {found}. Choose {found}, or pick {source} and paste a {source} link.")
        raise ValueError(f"That link is not supported. Supported sources: {names}.")


def fetch(url, data=None):
    request = urllib.request.Request(url, data=data, headers={"User-Agent": USER_AGENT, "Accept": "application/json,text/html"})
    with urllib.request.urlopen(request, timeout=20) as response:
        return response.read().decode("utf-8", "replace")


def fetch_json(url):
    return json.loads(fetch(url))


def page_title(html):
    match = re.search(r'<meta property="og:title" content="(.*?)"', html, re.I)
    if match:
        return unescape(match.group(1))
    match = re.search(r"<title>(.*?)</title>", html, re.I | re.S)
    return unescape(match.group(1)).strip() if match else ""


def iso_seconds(value):
    match = re.fullmatch(r"PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", value or "")
    if not match:
        return 0
    hours, minutes, seconds = (int(part or 0) for part in match.groups())
    return hours * 3600 + minutes * 60 + seconds


def catalog_track(title, artist, url, *, duration=0, collection="", playlist=False, query=""):
    name = f"{artist} - {title}" if artist else title
    track = Track(name or url, {"title": title, "artist": artist, "duration": duration, "url": url},
                  preview_url=url, playlist=playlist, collection=collection, query=query or f"{artist} {title}".strip())
    if query:
        track.score = search_score(query, title, artist)
        track.message = f"Search: {query}"
    return track


def media_tracks(source, link):
    require_source(source, link)
    spec = DIRECT[source]
    searching = not is_url(link)
    if source == "Youtube" and not searching and "list=" not in link and "/playlist" not in link:
        return [Track(link, link, preview_url=link)]

    import yt_dlp
    query = f"{spec['search']}{link}" if searching else link
    with yt_dlp.YoutubeDL({"extract_flat": True, "quiet": True, "logger": QuietLogger()}) as client:
        info = client.extract_info(query, download=False)
    if not info:
        return []

    entries = [entry for entry in (info.get("entries") or []) if entry]
    if searching:
        entry = next((item for item in entries if item.get("url") or item.get("id") or item.get("webpage_url")), None)
        if not entry and (info.get("url") or info.get("webpage_url")):
            entry = info
        if not entry:
            return []
        url = entry.get("webpage_url") or entry.get("url") or link
        title = entry.get("title") or url
        artist = entry.get("artist") or entry.get("uploader") or entry.get("channel") or ""
        return [Track(title, url, score=search_score(link, title, artist), query=link,
                      preview_url=url, message=f"Search: {link} · {artist}".strip(" ·"))]

    if info.get("_type") != "playlist" and not entries:
        url = info.get("webpage_url") or link
        return [Track(info.get("title") or url, url, preview_url=url)]

    collection = info.get("title") or info.get("id") or source
    tracks = []
    for index, entry in enumerate(entries or [info], 1):
        url = entry.get("webpage_url") or entry.get("url")
        slug = urlsplit(str(url or "")).path.rstrip("/").rsplit("/", 1)[-1].replace("-", " ")
        name = entry.get("title") or slug or f"Track {index}"
        if not url or entry.get("availability") == "private" or name in ("[Private video]", "[Deleted video]"):
            tracks.append(Track(name, None, status="No match", message="Unavailable",
                                playlist=True, collection=collection))
        else:
            if not str(url).startswith("http"):
                url = entry.get("webpage_url") or link
            tracks.append(Track(name, url, playlist=True, preview_url=url, collection=collection))
    return tracks


def apple_country(url):
    parts = [part for part in urlsplit(url).path.split("/") if part]
    return parts[0].lower() if parts and re.fullmatch(r"[a-z]{2}", parts[0], re.I) else "us"


def apple_lookup(ids, country, entity=None):
    query = {"id": ",".join(str(item) for item in ids), "country": country}
    if entity:
        query["entity"] = entity
        query["limit"] = 200
    data = fetch_json(f"{ITUNES}/lookup?{urllib.parse.urlencode(query)}")
    return data.get("results") or []


def apple_song(result, *, playlist=False, collection="", query=""):
    title = result.get("trackName") or result.get("trackCensoredName") or "Track"
    artist = result.get("artistName") or ""
    url = result.get("trackViewUrl") or ""
    duration = (result.get("trackTimeMillis") or 0) / 1000
    return catalog_track(title, artist, url, duration=duration, collection=collection, playlist=playlist, query=query)


def apple_page_tracks(url, collection):
    html = fetch(url)
    match = re.search(r'<script[^>]*id="serialized-server-data"[^>]*>(.*?)</script>', html, re.S)
    if not match:
        raise ValueError("Apple Music did not list the songs on that page.")
    found = []

    def walk(node):
        if isinstance(node, dict):
            identity = str(node.get("id") or "")
            if node.get("title") and node.get("artistName") and identity.startswith("track-lockup"):
                track_id = identity.rsplit(" - ", 1)[-1]
                found.append((track_id, node["title"], node["artistName"], (node.get("duration") or 0) / 1000))
                return
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)

    walk(json.loads(match.group(1)).get("data"))
    if not found:
        raise ValueError("No songs found on that Apple Music page.")
    tracks = []
    seen = set()
    for track_id, title, artist, duration in found:
        if track_id in seen:
            continue
        seen.add(track_id)
        song_url = f"https://music.apple.com/{apple_country(url)}/song/{track_id}"
        tracks.append(catalog_track(title, artist, song_url, duration=duration,
                                    collection=collection, playlist=True))
    return tracks


def apple_tracks(link):
    require_source("Apple Music", link)
    if not is_url(link):
        data = fetch_json(f"{ITUNES}/search?{urllib.parse.urlencode({'term': link, 'entity': 'song', 'media': 'music', 'limit': 1})}")
        results = [item for item in data.get("results") or [] if item.get("kind") == "song"]
        if not results:
            return []
        return [apple_song(results[0], query=link)]

    country = apple_country(link)
    path = urlsplit(link).path
    song_id = parse_qs(urlsplit(link).query).get("i", [""])[0]
    playlist = re.search(r"/playlist/[^/]+/(pl\.[A-Za-z0-9-]+)", path)
    album = re.search(r"/(?:album|song)/[^/]+/(?:id)?(\d+)", path) or re.search(r"/(?:album|song)/(?:id)?(\d+)", path)
    if "/playlist/" in path and not playlist:
        raise ValueError("Library playlists stay inside the Apple Music app. Paste a public playlist, album, or song link.")
    if playlist:
        html_title = re.sub(r"\s+on Apple Music$", "", page_title(fetch(link)) or "Playlist")
        return apple_page_tracks(link, html_title)
    if song_id or (album and "/song/" in path):
        track_id = song_id or album.group(1)
        results = [item for item in apple_lookup([track_id], country) if item.get("kind") == "song"]
        if not results:
            raise ValueError("Apple Music did not return that song.")
        return [apple_song(results[0])]
    if album and "/album/" in path:
        results = apple_lookup([album.group(1)], country, entity="song")
        collection = next((item.get("collectionName") for item in results if item.get("wrapperType") == "collection"), "Album")
        songs = [item for item in results if item.get("kind") == "song"]
        if not songs:
            raise ValueError("Apple Music did not return songs for that album.")
        return [apple_song(item, playlist=True, collection=collection) for item in songs]
    raise ValueError("Paste an Apple Music song, album, or public playlist link.")


def tidal_id(link, kind):
    match = re.search(rf"/(?:browse/)?{kind}/(?:[^/]+/)?([0-9a-f-]+)", urlsplit(link).path, re.I)
    return match.group(1) if match else ""


def tidal_tracks(link):
    require_source("Tidal", link)
    if tidal_id(link, "album") or tidal_id(link, "playlist"):
        raise ValueError("Tidal album and playlist pages do not list their tracks. Paste a Tidal track link.")
    track_id = tidal_id(link, "track")
    if not track_id or not track_id.isdigit():
        raise ValueError("Paste a Tidal track link.")
    html = fetch(f"https://tidal.com/track/{track_id}")
    block = re.search(r'<script type="application/ld\+json">(.*?)</script>', html, re.S)
    if not block:
        raise ValueError("Tidal did not return that track.")
    data = json.loads(block.group(1))
    title = data.get("name") or page_title(html) or "Track"
    artists = data.get("byArtist") or []
    artist = ", ".join(item.get("name") for item in artists if item.get("name"))
    album = (data.get("inAlbum") or {}).get("name") or ""
    return [catalog_track(title, artist, f"https://tidal.com/track/{track_id}",
                          duration=iso_seconds(data.get("duration")), collection=album)]


def deezer_json(url):
    data = fetch_json(url)
    if isinstance(data, dict) and data.get("error"):
        message = data["error"].get("message") if isinstance(data["error"], dict) else data["error"]
        raise ValueError(f"Deezer did not return that item: {message}")
    return data


def deezer_pages(url):
    items = []
    while url:
        data = deezer_json(url)
        items.extend(data.get("data") or [])
        url = data.get("next")
    return items


def deezer_song(item, *, playlist=False, collection=""):
    title = item.get("title") or "Track"
    artist = (item.get("artist") or {}).get("name") or ""
    album = collection or (item.get("album") or {}).get("title") or ""
    url = item.get("link") or f"https://www.deezer.com/track/{item.get('id')}"
    return catalog_track(title, artist, url, duration=item.get("duration") or 0,
                         collection=album, playlist=playlist)


def resolve_deezer(link):
    if host_of(link) not in ("deezer.page.link", "dzr.page.link"):
        return link
    request = urllib.request.Request(link, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=20) as response:
        return response.geturl()


def deezer_id(link, kind):
    match = re.search(rf"/{kind}/(\d+)", urlsplit(link).path)
    return match.group(1) if match else ""


def deezer_tracks(link):
    require_source("Deezer", link)
    link = resolve_deezer(link)
    if detect_source(link) != "Deezer":
        raise ValueError("That Deezer short link did not open a Deezer page.")
    track_id = deezer_id(link, "track")
    album_id = deezer_id(link, "album")
    playlist_id = deezer_id(link, "playlist")
    if track_id:
        return [deezer_song(deezer_json(f"https://api.deezer.com/track/{track_id}"))]
    if album_id:
        album = deezer_json(f"https://api.deezer.com/album/{album_id}")
        songs = deezer_pages(f"https://api.deezer.com/album/{album_id}/tracks?limit=100")
        if not songs:
            raise ValueError("Deezer did not return songs for that album.")
        return [deezer_song(item, playlist=True, collection=album.get("title") or "Album") for item in songs]
    if playlist_id:
        playlist = deezer_json(f"https://api.deezer.com/playlist/{playlist_id}")
        songs = deezer_pages(f"https://api.deezer.com/playlist/{playlist_id}/tracks?limit=100")
        if not songs:
            raise ValueError("Deezer did not return songs for that playlist.")
        return [deezer_song(item, playlist=True, collection=playlist.get("title") or "Playlist") for item in songs]
    raise ValueError("Paste a Deezer track, album, or playlist link.")


def catalog_tracks(source, link):
    if source == "Apple Music":
        return apple_tracks(link)
    if source == "Tidal":
        return tidal_tracks(link)
    if source == "Deezer":
        return deezer_tracks(link)
    raise ValueError(f"{source} catalog lookup is not available.")
