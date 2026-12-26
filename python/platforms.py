import json
import re
import urllib.parse
import urllib.request
from html import unescape
from urllib.parse import parse_qs, urlsplit

from rapidfuzz import fuzz

from download_queue import Track
from song_match import QuietLogger, normalize, search_score

USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) MusicKit/0.1"
ITUNES = "https://itunes.apple.com"

# Direct sources download audio from the pasted link. Catalog sources only read
# the title and artist, then match that song on YouTube.
DIRECT = {
    "Youtube": {
        "hosts": ("youtube.com", "youtu.be", "youtube-nocookie.com", "music.youtube.com", "m.youtube.com"),
        "search": "ytsearch5:",
    },
    "SoundCloud": {
        "hosts": ("soundcloud.com", "snd.sc", "on.soundcloud.com", "m.soundcloud.com"),
        "search": "scsearch8:",
    },
    "TikTok": {"hosts": ("tiktok.com", "vm.tiktok.com", "vt.tiktok.com", "m.tiktok.com")},
    "Instagram": {"hosts": ("instagram.com", "instagr.am")},
    "Facebook": {"hosts": ("facebook.com", "fb.watch", "fb.com", "m.facebook.com")},
    "Bandcamp": {"hosts": ("bandcamp.com",), "search": True},
    "Mixcloud": {"hosts": ("mixcloud.com",), "search": True},
    "Audiomack": {"hosts": ("audiomack.com",)},
}
CATALOG = {
    "Spotify": {"hosts": ("spotify.com", "open.spotify.com"), "search": True},
    "Apple Music": {"hosts": ("music.apple.com", "itunes.apple.com", "geo.music.apple.com"), "search": True},
    "Tidal": {"hosts": ("tidal.com", "listen.tidal.com")},
    "Deezer": {"hosts": ("deezer.com", "deezer.page.link", "dzr.page.link"), "search": True},
}


def searchable_sources():
    return [name for name in MENU if (DIRECT.get(name) or CATALOG.get(name) or {}).get("search")]
MENU = (
    "Youtube", "Spotify", "SoundCloud", "Apple Music", "Tidal", "Deezer",
    "TikTok", "Instagram", "Facebook", "Bandcamp", "Mixcloud", "Audiomack",
)
ANY = "Paste any link"


def is_url(text):
    return text.startswith(("http://", "https://"))


def as_download_link(text):
    text = (text or "").strip()
    if text.startswith("spotify:") or is_url(text):
        return text
    if re.match(r"^(?:www\.)?(?:[a-z0-9-]+\.)+[a-z]{2,}(?:[/:?#]|$)", text, re.I):
        url = "https://" + text
        if detect_source(url):
            return url
    return ""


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
            raise ValueError(f"That link is from {found}, not {source}.")
        raise ValueError(f"That link is not supported. Supported sources: {names}.")


ALLOWED_FETCH = (
    "itunes.apple.com", "music.apple.com", "tidal.com", "api.deezer.com", "deezer.com",
    "deezer.page.link", "dzr.page.link", "bandcamp.com", "api.mixcloud.com",
)


def fetch(url, data=None):
    parts = urlsplit(url)
    host = (parts.hostname or "").lower().removeprefix("www.")
    if parts.scheme != "https" or not any(host == item or host.endswith("." + item) for item in ALLOWED_FETCH):
        raise ValueError("That metadata link is not allowed.")
    headers = {"User-Agent": USER_AGENT, "Accept": "application/json,text/html"}
    if data:
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(url, data=data, headers=headers)
    with urllib.request.urlopen(request, timeout=20) as response:
        final = urlsplit(response.geturl())
        final_host = (final.hostname or "").lower().removeprefix("www.")
        if final.scheme != "https" or not any(final_host == item or final_host.endswith("." + item) for item in ALLOWED_FETCH):
            raise ValueError("That metadata link redirected to an unsupported site.")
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


EXTRA_VERSION = re.compile(r"\b(?:mashup|tribute|podcast|bootleg|flip|minimix|mini mix|dj set)\b")


def artist_in_query(query, artist):
    name = normalize(artist).removesuffix(" topic").removesuffix(" vevo").strip()
    wanted = normalize(query)
    return bool(name) and (wanted == name or wanted.startswith(name + " ") or wanted.endswith(" " + name) or f" {name} " in f" {wanted} ")


def search_rank(query, title, artist=""):
    score = search_score(query, title, artist)
    if artist_in_query(query, artist):
        score = min(100, score + 8)
    text = normalize(f"{title} {artist}")
    if EXTRA_VERSION.search(text) and not EXTRA_VERSION.search(normalize(query)):
        score = max(0, score - 30)
    return score


def pick_search_match(query, rows):
    ranked = []
    for index, row in enumerate(rows):
        title, artist, url = row
        if not url or not str(url).startswith("http"):
            continue
        ranked.append((search_rank(query, title, artist), artist_in_query(query, artist), -index, title, artist, url))
    if not ranked:
        return None
    ranked.sort(reverse=True)
    score, _, _, title, artist, url = ranked[0]
    if score >= 80 and not artist_in_query(query, artist) and credited_title(query, title, artist):
        score = 74
    return score, title, artist, url


def credited_title(query, title, artist):
    words = normalize(query).split()
    title_text = normalize(title)
    artist_text = normalize(artist)
    raw = title.casefold()
    for size in range(1, len(words)):
        for credit, rest in ((" ".join(words[:size]), " ".join(words[size:])),
                             (" ".join(words[-size:]), " ".join(words[:-size]))):
            if not rest or credit in artist_text or credit not in title_text or rest not in title_text:
                continue
            if f"{credit} -" in raw or f"- {credit}" in raw or f"{credit} –" in raw or f"– {credit}" in raw:
                return True
    return False


def catalog_track(title, artist, url, *, duration=0, collection="", playlist=False, query=""):
    name = f"{artist} - {title}" if artist else title
    track = Track(name or url, {"title": title, "artist": artist, "duration": duration, "url": url},
                  preview_url=url, playlist=playlist, collection=collection, query=query or f"{artist} {title}".strip())
    if query:
        track.score = search_score(query, title, artist)
        track.message = f"Search: {query}"
    return track


def single_link(source, link):
    parts = [part for part in urlsplit(link).path.split("/") if part]
    host = host_of(link)
    if source == "Youtube":
        return "list=" not in link and "/playlist" not in link
    if source == "SoundCloud":
        return len(parts) == 2 and parts[1] not in {"sets", "likes", "reposts", "tracks", "albums", "popular-tracks"}
    if source == "Bandcamp":
        return "/track/" in urlsplit(link).path
    if source == "Mixcloud":
        return len(parts) == 2 and parts[1] not in {"playlists", "favorites", "listen-later"}
    if source == "Audiomack":
        return "/song/" in urlsplit(link).path
    if source == "TikTok":
        return host in {"vm.tiktok.com", "vt.tiktok.com"} or "/video/" in urlsplit(link).path
    if source == "Instagram":
        return any(part in urlsplit(link).path for part in ("/p/", "/reel/", "/reels/", "/tv/"))
    if source == "Facebook":
        return host == "fb.watch" or any(part in urlsplit(link).path for part in ("/videos/", "/reel/", "/watch"))
    return False


def media_tracks(source, link):
    require_source(source, link)
    spec = DIRECT[source]
    searching = not is_url(link)
    if not searching and single_link(source, link):
        return [Track(link, link, preview_url=link)]

    if searching and source == "Bandcamp":
        return bandcamp_search(link)
    if searching and source == "Mixcloud":
        return mixcloud_search(link)
    if searching and not isinstance(spec.get("search"), str):
        raise ValueError(f"{source} needs a link.")

    import yt_dlp
    query = f"{spec['search']}{link}" if searching else link
    with yt_dlp.YoutubeDL({"extract_flat": True, "quiet": True, "logger": QuietLogger()}) as client:
        info = client.extract_info(query, download=False)
    if not info:
        return []

    entries = [entry for entry in (info.get("entries") or []) if entry]
    if searching:
        rows = []
        for entry in entries or ([info] if info.get("url") or info.get("webpage_url") else []):
            url = entry.get("webpage_url") or entry.get("url") or ""
            if url and not str(url).startswith("http"):
                url = entry.get("webpage_url") or ""
            title = entry.get("title") or url
            artist = entry.get("artist") or entry.get("uploader") or entry.get("channel") or ""
            rows.append((title, artist, url))
        picked = pick_search_match(link, rows)
        if not picked:
            return []
        score, title, artist, url = picked
        return [Track(title, url, score=score, query=link, preview_url=url,
                      message=f"Search: {link} · {artist}".strip(" ·"))]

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


def apple_page_tracks(url, collection, html=None):
    html = html or fetch(url)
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
        data = fetch_json(f"{ITUNES}/search?{urllib.parse.urlencode({'term': link, 'entity': 'song', 'media': 'music', 'limit': 8})}")
        results = [item for item in data.get("results") or [] if item.get("kind") == "song"]
        picked = pick_search_match(link, [
            (item.get("trackName") or "", item.get("artistName") or "", item.get("trackViewUrl") or "https://music.apple.com")
            for item in results
        ])
        if not picked:
            return []
        chosen = next(item for item in results
                      if (item.get("trackName") or "") == picked[1] and (item.get("artistName") or "") == picked[2])
        track = apple_song(chosen, query=link)
        track.score = picked[0]
        return [track]

    country = apple_country(link)
    path = urlsplit(link).path
    song_id = parse_qs(urlsplit(link).query).get("i", [""])[0]
    playlist = re.search(r"/playlist/[^/]+/(pl\.[A-Za-z0-9-]+)", path)
    album = re.search(r"/(?:album|song)/[^/]+/(?:id)?(\d+)", path) or re.search(r"/(?:album|song)/(?:id)?(\d+)", path)
    if "/playlist/" in path and not playlist:
        raise ValueError("Library playlists stay inside the Apple Music app. Paste a public playlist, album, or song link.")
    if playlist:
        html = fetch(link)
        html_title = re.sub(r"\s+on Apple Music$", "", page_title(html) or "Playlist")
        return apple_page_tracks(link, html_title, html)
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


def bandcamp_search(query):
    payload = json.dumps({"search_text": query, "search_filter": "t", "full_page": True}).encode()
    data = json.loads(fetch("https://bandcamp.com/api/bcsearch_public_api/1/autocomplete_elastic", payload))
    rows = []
    for item in (data.get("auto") or {}).get("results") or []:
        if item.get("type") != "t":
            continue
        rows.append((item.get("name") or "", item.get("band_name") or "", item.get("item_url_path") or ""))
    picked = pick_search_match(query, rows)
    if not picked:
        return []
    score, title, artist, url = picked
    if score >= 80 and not artist_in_query(query, artist):
        rivals = [row for row in rows if normalize(row[0]) == normalize(title) and normalize(row[1]) != normalize(artist)]
        if rivals:
            score = 74
    name = f"{artist} - {title}" if artist else title
    return [Track(name, url, score=score, query=query, preview_url=url,
                  message=f"Search: {query} · {artist}".strip(" ·"))]


def mixcloud_search(query):
    data = fetch_json("https://api.mixcloud.com/search/?" + urllib.parse.urlencode({
        "q": query, "type": "cloudcast", "limit": 10,
    }))
    rows = []
    for item in data.get("data") or []:
        artist = (item.get("user") or {}).get("name") or ""
        rows.append((item.get("name") or "", artist, item.get("url") or ""))
    picked = pick_search_match(query, rows)
    if not picked:
        return []
    score, title, artist, url = picked
    if EXTRA_VERSION.search(normalize(url.replace("-", " ").replace("/", " "))) and not EXTRA_VERSION.search(normalize(query)):
        score = min(score, 74)
    score = min(score, 79)
    name = f"{artist} - {title}" if artist else title
    return [Track(name, url, score=score, query=query, preview_url=url,
                  message=f"Search: {query} · {artist}".strip(" ·"))]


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
        final = response.geturl()
    if detect_source(final) != "Deezer":
        raise ValueError("That Deezer short link did not open a Deezer page.")
    return final


def deezer_id(link, kind):
    match = re.search(rf"/{kind}/(\d+)", urlsplit(link).path)
    return match.group(1) if match else ""


def deezer_artist_name(item):
    return (item.get("artist") or {}).get("name") or ""


def deezer_artist_remainder(query, artist):
    wanted, name = normalize(query), normalize(artist)
    if not name or name == wanted:
        return ""
    if wanted.startswith(name + " "):
        return wanted[len(name):].strip()
    if wanted.endswith(" " + name):
        return wanted[:-len(name)].strip()
    return ""


def deezer_named_artists(query, songs):
    wanted = normalize(query)
    words = query.split()
    probes = []
    for size in range(len(words), 0, -1):
        probes.append(" ".join(words[:size]))
        if size < len(words):
            probes.append(" ".join(words[-size:]))
    seen, found = set(), []
    for probe in probes:
        key = normalize(probe)
        if not key or key in seen or key == wanted:
            continue
        seen.add(key)
        data = deezer_json("https://api.deezer.com/search/artist?" + urllib.parse.urlencode({"q": probe, "limit": 5}))
        for item in data.get("data") or []:
            name = normalize(item.get("name") or "")
            rest = deezer_artist_remainder(query, name)
            if len(name) < 3 or not rest or name in found or fuzz.ratio(key, name) < 86:
                continue
            titles = songs if " " in name else [song for song in songs if normalize(deezer_artist_name(song)) == name]
            if max((fuzz.token_sort_ratio(rest, normalize(song.get("title") or "")) for song in titles), default=0) >= 70:
                found.append(name)
        if found or len(seen) >= 8:
            break
    return found


def deezer_search_tracks(query):
    songs, url = [], "https://api.deezer.com/search?" + urllib.parse.urlencode({"q": query, "limit": 25})
    # Deezer can report matches and still return an empty first page.
    for _ in range(3):
        data = deezer_json(url)
        songs.extend(item for item in data.get("data") or [] if item.get("type", "track") == "track")
        if songs or not data.get("next"):
            break
        url = data["next"]
    named = deezer_named_artists(query, songs) if songs else []
    if songs and not named and len(query.split()) > 2 and data.get("next"):
        url = data["next"]
        data = deezer_json(url)
        songs.extend(item for item in data.get("data") or [] if item.get("type", "track") == "track")
        named = deezer_named_artists(query, songs)
    for _ in range(4 if named else 0):
        matched = [item for item in songs if normalize(deezer_artist_name(item)) in named]
        if any(search_score(query, item.get("title") or "", deezer_artist_name(item)) >= 80 for item in matched):
            break
        if not data.get("next"):
            break
        url = data["next"]
        data = deezer_json(url)
        songs.extend(item for item in data.get("data") or [] if item.get("type", "track") == "track")
    if not songs:
        return []

    pool = [item for item in songs if normalize(deezer_artist_name(item)) in named] or songs

    def rank(item):
        title = item.get("title") or ""
        artist = deezer_artist_name(item)
        score = search_score(query, title, artist)
        if named and normalize(artist) not in named:
            score = min(score, 69)
        return score

    best = max(pool, key=rank)
    track = catalog_track(best.get("title") or query, deezer_artist_name(best),
                          best.get("link") or query, duration=best.get("duration") or 0,
                          collection=(best.get("album") or {}).get("title") or "", query=query)
    track.score = rank(best)
    if named and normalize(deezer_artist_name(best)) not in named:
        track.message = f"Search: {query} · Deezer did not return that artist"
    return [track]


def deezer_tracks(link):
    require_source("Deezer", link)
    if not is_url(link):
        return deezer_search_tracks(link)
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
