"""Read and write audio file metadata, lyrics, and cover art."""

from __future__ import annotations

import base64
from dataclasses import dataclass, field
from io import BytesIO
from pathlib import Path

from mutagen import File
from mutagen.asf import ASF, ASFByteArrayAttribute
from mutagen.flac import FLAC, Picture
from mutagen.id3 import (
    APIC,
    COMM,
    ID3,
    TALB,
    TCOM,
    TCON,
    TDRC,
    TIT2,
    TPE1,
    TPE2,
    TPOS,
    TRCK,
    TXXX,
    USLT,
)
from mutagen.mp4 import MP4, MP4Cover
from mutagen.oggopus import OggOpus
from mutagen.oggvorbis import OggVorbis

FILE_EXTRAS = ("aac", "aif", "alac", "mp4", "webm", "mkv")
IMAGE_TYPES = [("Images", "*.jpg *.jpeg *.png *.webp *.gif *.bmp"), ("All files", "*.*")]

FIELD_ORDER = (
    "title",
    "artist",
    "album",
    "album_artist",
    "date",
    "track",
    "disc",
    "genre",
    "composer",
    "comment",
    "lyrics",
    "description",
)
FIELD_LABELS = {
    "title": "Title",
    "artist": "Artist",
    "album": "Album",
    "album_artist": "Album artist",
    "date": "Year",
    "track": "Track",
    "disc": "Disc",
    "genre": "Genre",
    "composer": "Composer",
    "comment": "Comment",
    "lyrics": "Lyrics",
    "description": "Description",
}
FIELD_GROUPS = {
    "title": "Identity",
    "artist": "Identity",
    "album": "Identity",
    "album_artist": "Identity",
    "date": "Release",
    "track": "Release",
    "disc": "Release",
    "genre": "Release",
    "composer": "Release",
    "comment": "Text",
    "lyrics": "Text",
    "description": "Text",
}

ID3_FIELDS = {
    "title": "TIT2",
    "artist": "TPE1",
    "album": "TALB",
    "album_artist": "TPE2",
    "date": "TDRC",
    "track": "TRCK",
    "disc": "TPOS",
    "genre": "TCON",
    "composer": "TCOM",
}
ID3_FRAMES = {
    "TIT2": TIT2,
    "TPE1": TPE1,
    "TALB": TALB,
    "TPE2": TPE2,
    "TDRC": TDRC,
    "TRCK": TRCK,
    "TPOS": TPOS,
    "TCON": TCON,
    "TCOM": TCOM,
}
MP4_FIELDS = {
    "title": "©nam",
    "artist": "©ART",
    "album": "©alb",
    "album_artist": "aART",
    "date": "©day",
    "track": "trkn",
    "disc": "disk",
    "genre": "©gen",
    "composer": "©wrt",
    "comment": "©cmt",
    "lyrics": "©lyr",
    "description": "desc",
}
VORBIS_FIELDS = {
    "title": "title",
    "artist": "artist",
    "album": "album",
    "album_artist": "albumartist",
    "date": "date",
    "track": "tracknumber",
    "disc": "discnumber",
    "genre": "genre",
    "composer": "composer",
    "comment": "comment",
    "lyrics": "lyrics",
    "description": "description",
}
ASF_FIELDS = {
    "title": "Title",
    "artist": "Author",
    "album": "WM/AlbumTitle",
    "album_artist": "WM/AlbumArtist",
    "date": "WM/Year",
    "track": "WM/TrackNumber",
    "disc": "WM/PartOfSet",
    "genre": "WM/Genre",
    "composer": "WM/Composer",
    "comment": "WM/Comments",
    "lyrics": "WM/Lyrics",
    "description": "WM/SubTitleDescription",
}

LABELS = {
    "TIT2": "Title",
    "TPE1": "Artist",
    "TALB": "Album",
    "TPE2": "Album artist",
    "TDRC": "Year",
    "TYER": "Year",
    "TRCK": "Track",
    "TPOS": "Disc",
    "TCON": "Genre",
    "TCOM": "Composer",
    "TSSE": "Encoder",
    "TENC": "Encoded by",
    "COMM": "Comment",
    "USLT": "Lyrics",
    "SYLT": "Synced lyrics",
    "APIC": "Cover",
    "TXXX": "Custom text",
    "©nam": "Title",
    "©ART": "Artist",
    "©alb": "Album",
    "aART": "Album artist",
    "©day": "Year",
    "trkn": "Track",
    "disk": "Disc",
    "©gen": "Genre",
    "©wrt": "Composer",
    "©cmt": "Comment",
    "©lyr": "Lyrics",
    "©too": "Encoder",
    "desc": "Description",
    "ldes": "Long description",
    "covr": "Cover",
    "title": "Title",
    "artist": "Artist",
    "album": "Album",
    "albumartist": "Album artist",
    "date": "Year",
    "year": "Year",
    "tracknumber": "Track",
    "discnumber": "Disc",
    "genre": "Genre",
    "composer": "Composer",
    "comment": "Comment",
    "lyrics": "Lyrics",
    "description": "Description",
    "metadata_block_picture": "Cover",
    "Title": "Title",
    "Author": "Artist",
    "WM/AlbumTitle": "Album",
    "WM/AlbumArtist": "Album artist",
    "WM/Year": "Year",
    "WM/TrackNumber": "Track",
    "WM/PartOfSet": "Disc",
    "WM/Genre": "Genre",
    "WM/Composer": "Composer",
    "WM/Comments": "Comment",
    "WM/Lyrics": "Lyrics",
    "WM/SubTitleDescription": "Description",
    "WM/Picture": "Cover",
    "MUSICKIT_PLATFORM": "Source platform",
    "MUSICKIT_URL": "Source URL",
    "MUSICKIT_AUDIO": "Audio URL",
}

SOURCE_KEYS = {"MUSICKIT_PLATFORM", "MUSICKIT_URL", "MUSICKIT_AUDIO"}
COVER_KEYS = {"APIC", "covr", "metadata_block_picture", "WM/Picture"}
LYRICS_KEYS = {"USLT", "SYLT", "©lyr", "lyrics", "LYRICS", "WM/Lyrics", "unsyncedlyrics"}
DESCRIPTION_KEYS = {"desc", "ldes", "description", "DESCRIPTION", "WM/SubTitleDescription"}
BINARY_HINTS = ("APIC", "covr", "picture", "WM/Picture", "PRIV", "GEOB")


@dataclass
class Cover:
    data: bytes
    mime: str = "image/jpeg"
    width: int = 0
    height: int = 0
    desc: str = ""

    @property
    def size(self) -> int:
        return len(self.data)

    @property
    def kind(self) -> str:
        subtype = (self.mime or "image/jpeg").split("/")[-1].upper()
        return "JPEG" if subtype == "JPG" else subtype


@dataclass
class Tag:
    key: str
    label: str
    group: str
    value: str
    kind: str = "text"
    editable: bool = True
    multiline: bool = False


@dataclass
class Inventory:
    path: Path
    name: str
    size: int
    format: str
    codec: str
    duration: float
    bitrate: int
    sample_rate: int
    channels: int
    fields: dict[str, str]
    tags: list[Tag] = field(default_factory=list)
    extras: dict[str, str] = field(default_factory=dict)
    cover: Cover | None = None
    family: str = ""

    @property
    def tag_count(self) -> int:
        return len(self.tags)


def format_duration(seconds: float) -> str:
    seconds = max(0, int(seconds or 0))
    hours, rem = divmod(seconds, 3600)
    minutes, secs = divmod(rem, 60)
    if hours:
        return f"{hours}:{minutes:02}:{secs:02}"
    return f"{minutes}:{secs:02}"


def format_size(num: int) -> str:
    value = float(num or 0)
    for unit in ("B", "KB", "MB", "GB"):
        if value < 1024 or unit == "GB":
            return f"{value:.0f} {unit}" if unit == "B" else f"{value:.1f} {unit}"
        value /= 1024
    return f"{num} B"


def format_bitrate(bitrate: int) -> str:
    if not bitrate:
        return "Unknown bitrate"
    return f"{round(bitrate / 1000)} kbps"


def cover_summary(cover: Cover | None) -> str:
    if not cover:
        return "None"
    size = f"{cover.width}×{cover.height}" if cover.width and cover.height else "unknown size"
    return f"{cover.kind}  {size}  {format_size(cover.size)}"


def _text(value) -> str:
    if value is None:
        return ""
    if isinstance(value, bytes):
        try:
            return value.decode("utf-8")
        except UnicodeDecodeError:
            return value.decode("latin-1", "replace")
    if isinstance(value, (list, tuple)):
        parts = [_text(item) for item in value if _text(item)]
        return " / ".join(parts)
    if hasattr(value, "text"):
        return _text(value.text)
    return str(value)


def _first(value) -> str:
    if isinstance(value, (list, tuple)):
        return _text(value[0]) if value else ""
    return _text(value)


def _pair(value) -> str:
    if isinstance(value, (list, tuple)) and value:
        item = value[0]
        if isinstance(item, tuple) and item:
            number, total = item[0], item[1] if len(item) > 1 else 0
            return f"{number}/{total}" if total else str(number or "")
        return _text(item)
    return _text(value)


def _parse_pair(text: str):
    text = (text or "").strip()
    if not text:
        return None
    if "/" in text:
        left, right = text.split("/", 1)
        try:
            return (int(left or 0), int(right or 0))
        except ValueError:
            return (0, 0)
    try:
        return (int(text), 0)
    except ValueError:
        return (0, 0)


def _is_id3(audio) -> bool:
    tags = getattr(audio, "tags", None)
    return isinstance(tags, ID3) or getattr(tags, "__class__", type(None)).__name__ == "ID3"


def _family(audio, path: Path) -> str:
    suffix = path.suffix.lower()
    if isinstance(audio, MP4) or suffix in {".m4a", ".mp4", ".alac", ".aac"}:
        return "mp4"
    if isinstance(audio, ASF) or suffix == ".wma":
        return "asf"
    if _is_id3(audio) or suffix in {".mp3", ".wav", ".aiff", ".aif"}:
        return "id3"
    return "vorbis"


def _label_for(key: str) -> str:
    if key in LABELS:
        return LABELS[key]
    tail = key.split(":")[-1]
    if tail in LABELS:
        return LABELS[tail]
    if key.startswith("TXXX:"):
        name = key.split(":", 1)[1]
        return LABELS.get(name, name.replace("_", " ").title())
    if key.startswith("----:"):
        name = key.rsplit(":", 1)[-1]
        return LABELS.get(name, name.replace("_", " ").title())
    if key.startswith("COMM"):
        return _text_frame_label("Comment", key)
    if key.startswith("USLT") or key.startswith("SYLT"):
        return _text_frame_label("Lyrics" if key.startswith("USLT") else "Synced lyrics", key)
    if key.startswith("APIC"):
        return "Cover"
    return key


def _group_for(key: str, label: str) -> str:
    upper = key.upper()
    if any(token in key for token in COVER_KEYS) or key.startswith("APIC"):
        return "Cover"
    if key.startswith(("USLT", "SYLT", "COMM")) or any(token.lower() in key.lower() for token in LYRICS_KEYS) or label.startswith("Lyrics"):
        return "Text"
    if label in {"Description", "Long description", "Comment"} or label.startswith("Comment") or any(
        token.lower() in key.lower() for token in DESCRIPTION_KEYS
    ):
        return "Text"
    if any(source in key for source in SOURCE_KEYS) or "MUSICKIT_" in upper:
        return "Source"
    if label in {"Title", "Artist", "Album", "Album artist"}:
        return "Identity"
    if label in {"Year", "Track", "Disc", "Genre", "Composer"}:
        return "Release"
    if label in {"Encoder", "Encoded by"} or key in {"TSSE", "©too"}:
        return "Technical"
    return "Other"


def _kind_for(key: str, value: str) -> str:
    if any(token.lower() in key.lower() for token in BINARY_HINTS) or key.startswith("APIC"):
        return "cover" if "cover" in _label_for(key).lower() or key.startswith("APIC") or key in COVER_KEYS else "binary"
    if key.startswith("USLT") or key in LYRICS_KEYS or key.lower() in {"lyrics", "©lyr"}:
        return "lyrics"
    if "\n" in value or len(value) > 120:
        return "long"
    return "text"


def _measure_cover(data: bytes, mime: str = "", desc: str = "") -> Cover | None:
    if not data:
        return None
    width = height = 0
    detected = mime or "image/jpeg"
    try:
        from PIL import Image

        image = Image.open(BytesIO(data))
        width, height = image.size
        detected = Image.MIME.get(image.format, detected) or detected
    except Exception:
        pass
    return Cover(data=data, mime=detected, width=width, height=height, desc=desc)


def _ogg_picture(audio) -> Cover | None:
    values = []
    if hasattr(audio, "get"):
        values = audio.get("metadata_block_picture") or audio.get("METADATA_BLOCK_PICTURE") or []
    if not values:
        return None
    try:
        picture = Picture(base64.b64decode(values[0]))
    except Exception:
        return None
    return _measure_cover(picture.data, picture.mime, picture.desc)


def read_cover(audio) -> Cover | None:
    tags = getattr(audio, "tags", None)
    if tags is not None and hasattr(tags, "getall"):
        frames = tags.getall("APIC")
        if frames:
            frame = frames[0]
            return _measure_cover(frame.data, frame.mime, frame.desc)
    if isinstance(audio, MP4) and audio.tags and "covr" in audio.tags:
        cover = audio.tags["covr"][0]
        mime = "image/png" if getattr(cover, "imageformat", None) == MP4Cover.FORMAT_PNG else "image/jpeg"
        return _measure_cover(bytes(cover), mime)
    pictures = getattr(audio, "pictures", None)
    if pictures:
        picture = pictures[0]
        return _measure_cover(picture.data, picture.mime, picture.desc)
    if isinstance(audio, (OggVorbis, OggOpus)):
        return _ogg_picture(audio)
    if isinstance(audio, ASF) and audio.tags and "WM/Picture" in audio.tags:
        picture = audio.tags["WM/Picture"][0]
        data = getattr(picture, "value", picture)
        if isinstance(data, bytes):
            image, mime, desc = _asf_picture_parts(data)
            return _measure_cover(image, mime, desc)
    return _ogg_picture(audio)


def _asf_picture_parts(blob: bytes):
    if blob.startswith(b"\xff\xd8") or blob.startswith(b"\x89PNG"):
        return blob, "image/jpeg" if blob.startswith(b"\xff\xd8") else "image/png", ""
    if len(blob) < 5:
        return blob, "", ""
    size = int.from_bytes(blob[1:5], "little")
    offset = 5

    def read_utf16():
        nonlocal offset
        end = offset
        while end + 1 < len(blob) and blob[end:end + 2] != b"\x00\x00":
            end += 2
        text = blob[offset:end].decode("utf-16le", "replace")
        offset = min(len(blob), end + 2)
        return text

    mime = read_utf16()
    desc = read_utf16()
    image = blob[offset:offset + size] if size else blob[offset:]
    if not image:
        image = blob[offset:]
    return image or blob, mime, desc


def _asf_picture_bytes(cover: Cover) -> bytes:
    mime = (cover.mime or "image/jpeg").encode("utf-16le") + b"\x00\x00"
    desc = (cover.desc or "Cover").encode("utf-16le") + b"\x00\x00"
    return bytes([3]) + len(cover.data).to_bytes(4, "little") + mime + desc + cover.data


def _id3_editable(key, frame, kind) -> bool:
    if kind in {"cover", "binary"} or key.startswith(("APIC", "SYLT", "POPM", "PRIV", "GEOB", "MCDI")):
        return False
    return hasattr(frame, "text")


def _id3_value(frame) -> str:
    if frame is None:
        return ""
    frame_id = getattr(frame, "FrameID", "")
    if hasattr(frame, "data") and frame_id == "APIC":
        cover = _measure_cover(frame.data, frame.mime, frame.desc)
        return cover_summary(cover)
    if frame_id == "POPM":
        return f"Rating {getattr(frame, 'rating', 0)}"
    if frame_id == "SYLT":
        lines = []
        for item in getattr(frame, "text", []) or []:
            lines.append(str(item[0] if isinstance(item, tuple) else item))
        return "\n".join(line for line in lines if line)
    if hasattr(frame, "text"):
        return _text(frame.text)
    return frame_id or str(frame)


def _collect_id3(audio) -> list[Tag]:
    tags = []
    if not audio.tags:
        return tags
    for key in audio.tags.keys():
        frame = audio.tags[key]
        value = _id3_value(frame)
        label = _label_for(key)
        kind = _kind_for(key, value)
        tags.append(
            Tag(
                key=key,
                label=label,
                group=_group_for(key, label),
                value=value,
                kind=kind,
                editable=_id3_editable(key, frame, kind),
                multiline=kind in {"lyrics", "long"} or "\n" in value,
            )
        )
    return tags


def _mp4_value(key, value) -> str:
    if key == "covr":
        return cover_summary(read_cover(type("A", (), {"tags": {key: value}})()))
    if key in {"trkn", "disk"}:
        return _pair(value)
    if key.startswith("----:"):
        return _text(value)
    return _text(value)


def _collect_mp4(audio) -> list[Tag]:
    tags = []
    if not audio.tags:
        return tags
    for key, value in audio.tags.items():
        text = cover_summary(read_cover(audio)) if key == "covr" else _mp4_value(key, value)
        label = _label_for(key)
        kind = "cover" if key == "covr" else _kind_for(key, text)
        tags.append(
            Tag(
                key=key,
                label=label,
                group=_group_for(key, label),
                value=text,
                kind=kind,
                editable=kind not in {"cover", "binary"},
                multiline=kind in {"lyrics", "long"} or "\n" in text,
            )
        )
    return tags


def _collect_mapping(audio) -> list[Tag]:
    tags = []
    mapping = audio.tags if getattr(audio, "tags", None) is not None else audio
    if mapping is None:
        return tags
    keys = list(mapping.keys()) if hasattr(mapping, "keys") else []
    for key in keys:
        if str(key).lower() in {"metadata_block_picture"}:
            text = cover_summary(read_cover(audio))
            kind = "cover"
        else:
            text = _text(mapping[key])
            kind = _kind_for(str(key), text)
        label = _label_for(str(key))
        tags.append(
            Tag(
                key=str(key),
                label=label,
                group=_group_for(str(key), label),
                value=text,
                kind=kind,
                editable=kind not in {"cover", "binary"},
                multiline=kind in {"lyrics", "long"} or "\n" in text,
            )
        )
    pictures = getattr(audio, "pictures", None)
    if pictures and not any(tag.kind == "cover" for tag in tags):
        tags.append(
            Tag(
                key="pictures",
                label="Cover",
                group="Cover",
                value=cover_summary(read_cover(audio)),
                kind="cover",
                editable=False,
            )
        )
    return tags


def _field_from_tags(tags: list[Tag], names: set[str], labels: set[str]) -> str:
    for tag in tags:
        if tag.key in names or tag.label in labels or tag.key.split(":")[-1] in names:
            if tag.value:
                return tag.value
    return ""


def _fields_from_tags(tags: list[Tag], family: str) -> dict[str, str]:
    fields = {name: "" for name in FIELD_ORDER}
    mapping = {"id3": ID3_FIELDS, "mp4": MP4_FIELDS, "asf": ASF_FIELDS}.get(family, VORBIS_FIELDS)
    by_key = {tag.key: tag for tag in tags}
    lower = {tag.key.lower(): tag for tag in tags}
    for name, key in mapping.items():
        tag = by_key.get(key) or lower.get(key.lower())
        if tag and tag.kind != "cover":
            fields[name] = tag.value
    if family == "id3":
        comment_key = _preferred_id3_key([tag.key for tag in tags], "COMM")
        lyrics_key = _preferred_id3_key([tag.key for tag in tags], "USLT")
        if comment_key:
            fields["comment"] = next(tag.value for tag in tags if tag.key == comment_key)
        if lyrics_key:
            fields["lyrics"] = next(tag.value for tag in tags if tag.key == lyrics_key)
        if not fields["description"]:
            fields["description"] = _field_from_tags(
                tags, {"TXXX:description", "TXXX:synopsis"}, {"Description"}
            )
        if not fields["date"]:
            fields["date"] = _field_from_tags(tags, {"TYER", "TDRC"}, {"Year"})
    if family == "mp4":
        if not fields["description"]:
            fields["description"] = _field_from_tags(tags, {"desc", "ldes"}, {"Description", "Long description"})
        if not fields["lyrics"]:
            fields["lyrics"] = _field_from_tags(tags, {"©lyr"}, {"Lyrics"})
    if family == "vorbis":
        if not fields["lyrics"]:
            fields["lyrics"] = _field_from_tags(tags, {"lyrics", "LYRICS", "unsyncedlyrics"}, {"Lyrics"})
        if not fields["description"]:
            fields["description"] = _field_from_tags(tags, {"description", "DESCRIPTION"}, {"Description"})
        if not fields["album_artist"]:
            fields["album_artist"] = _field_from_tags(tags, {"albumartist", "album artist"}, {"Album artist"})
    return fields


def _text_frame_label(base: str, key: str) -> str:
    desc, lang = _id3_text_parts(key)
    parts = [base]
    if desc:
        parts.append(desc)
    if lang and lang != "eng":
        parts.append(lang)
    return " · ".join(parts)


def custom_tag_key(family: str, name: str) -> str:
    name = (name or "").strip()
    if not name:
        raise ValueError("Enter a tag name.")
    if family == "id3":
        if name.upper().startswith("TXXX:"):
            desc = name.split(":", 1)[1].strip()
            if not desc:
                raise ValueError("Enter a custom tag name.")
            return f"TXXX:{desc}"
        if name.upper() in ID3_FRAMES or name.upper() in {"COMM", "USLT", "SYLT", "APIC", "POPM", "TIT2", "TPE1"}:
            raise ValueError("That name is already used by a standard tag.")
        return f"TXXX:{name}"
    if family == "mp4":
        if name.startswith("----:"):
            key = name
        else:
            key = f"----:com.apple.iTunes:{name}"
    else:
        key = name
    reserved = {field_storage_key(family, field) for field in FIELD_ORDER}
    reserved.update(_canonical_keys(family))
    if key in reserved or key.lower() in {item.lower() for item in reserved}:
        raise ValueError("That name is already used by a standard tag.")
    return key


def field_storage_key(family: str, name: str) -> str:
    if family == "id3":
        if name == "comment":
            return "COMM"
        if name == "lyrics":
            return "USLT"
        if name == "description":
            return "TXXX:description"
        return ID3_FIELDS.get(name, name)
    mapping = {"mp4": MP4_FIELDS, "asf": ASF_FIELDS}.get(family, VORBIS_FIELDS)
    return mapping.get(name, name)


def cover_storage_key(family: str, path: Path | None = None) -> str:
    if family == "id3":
        return "APIC:Cover"
    if family == "mp4":
        return "covr"
    if family == "asf":
        return "WM/Picture"
    suffix = path.suffix.lower() if path else ""
    if suffix in {".ogg", ".oga", ".opus"}:
        return "metadata_block_picture"
    return "pictures"


def _canonical_keys(family: str) -> set[str]:
    mapping = {"id3": ID3_FIELDS, "mp4": MP4_FIELDS, "asf": ASF_FIELDS}.get(family, VORBIS_FIELDS)
    keys = set(mapping.values())
    if family == "id3":
        keys.update({"COMM", "USLT", "TXXX:description", "TXXX:synopsis", "TYER"})
    if family == "mp4":
        keys.update({"ldes", "©lyr", "desc"})
    return keys


def load_file(path) -> Inventory:
    path = Path(path)
    try:
        audio = File(path)
    except Exception as error:
        raise ValueError(f"Music Kit cannot read metadata from {path.name}: {error}") from error
    if audio is None:
        raise ValueError(f"Music Kit cannot read metadata from {path.name}.")

    family = _family(audio, path)
    if family == "id3":
        tags = _collect_id3(audio)
    elif family == "mp4":
        tags = _collect_mp4(audio)
    else:
        tags = _collect_mapping(audio)

    info = getattr(audio, "info", None)
    codec = path.suffix.lstrip(".").upper() or type(audio).__name__
    inventory = Inventory(
        path=path,
        name=path.name,
        size=path.stat().st_size,
        format=codec,
        codec=codec,
        duration=float(getattr(info, "length", 0) or 0),
        bitrate=int(getattr(info, "bitrate", 0) or 0),
        sample_rate=int(getattr(info, "sample_rate", 0) or 0),
        channels=int(getattr(info, "channels", 0) or 0),
        fields=_fields_from_tags(tags, family),
        tags=tags,
        cover=read_cover(audio),
        family=family,
    )
    known = _canonical_keys(family)
    extras = {}
    comment_key = _preferred_id3_key([tag.key for tag in tags], "COMM")
    lyrics_key = _preferred_id3_key([tag.key for tag in tags], "USLT")
    for tag in tags:
        if not tag.editable:
            continue
        if tag.key.startswith("SYLT"):
            continue
        if tag.key.startswith("COMM"):
            if tag.key == comment_key:
                continue
            extras[tag.key] = tag.value
            continue
        if tag.key.startswith("USLT"):
            if tag.key == lyrics_key:
                continue
            extras[tag.key] = tag.value
            continue
        key_tail = tag.key.split(":")[-1]
        if tag.key in known or key_tail in known or tag.key.startswith("APIC"):
            continue
        extras[tag.key] = tag.value
    inventory.extras = extras
    return inventory


def _ensure_tags(audio):
    if getattr(audio, "tags", None) is None:
        audio.add_tags()


def _write_id3_text(tags, frame_id, value):
    tags.delall(frame_id)
    if value:
        tags.add(ID3_FRAMES[frame_id](encoding=3, text=value))


def _id3_frame_keys(tags, prefix):
    return [key for key in list(tags.keys()) if str(key) == prefix or str(key).startswith(prefix + ":")]


def _id3_text_parts(key, fallback_lang="eng"):
    if ":" not in key:
        return "", fallback_lang
    rest = str(key).split(":", 1)[1]
    desc, _sep, lang = rest.partition(":")
    return desc, lang or fallback_lang


def _preferred_id3_key(keys, prefix):
    matches = [str(key) for key in keys if str(key) == prefix or str(key).startswith(prefix + ":")]
    if not matches:
        return None

    def rank(key):
        desc, lang = _id3_text_parts(key)
        return (desc != "", lang != "eng", key)

    return min(matches, key=rank)


def _replace_primary_id3(tags, prefix, frame):
    key = _preferred_id3_key(tags.keys(), prefix)
    if key:
        del tags[key]
    if frame is not None:
        tags.add(frame)


def _unchanged(old, new, strip=False) -> bool:
    left = old or ""
    right = new or ""
    if strip:
        return left.strip() == right.strip()
    return left == right


def _write_id3(audio, fields, extras, original: Inventory):
    _ensure_tags(audio)
    tags = audio.tags
    for name, frame_id in ID3_FIELDS.items():
        value = fields.get(name, "").strip()
        if _unchanged(original.fields.get(name, ""), value, strip=True):
            continue
        _write_id3_text(tags, frame_id, value)
        if name == "date":
            tags.delall("TYER")
    comment = fields.get("comment", "")
    if not _unchanged(original.fields.get("comment", ""), comment):
        key = _preferred_id3_key(tags.keys(), "COMM")
        desc, lang = _id3_text_parts(key) if key else ("", "eng")
        _replace_primary_id3(
            tags,
            "COMM",
            COMM(encoding=3, lang=lang, desc=desc, text=comment) if comment else None,
        )
    lyrics = fields.get("lyrics", "")
    if not _unchanged(original.fields.get("lyrics", ""), lyrics):
        key = _preferred_id3_key(tags.keys(), "USLT")
        desc, lang = _id3_text_parts(key) if key else ("", "eng")
        _replace_primary_id3(
            tags,
            "USLT",
            USLT(encoding=3, lang=lang, desc=desc, text=lyrics) if lyrics else None,
        )

    old_description = original.fields.get("description", "")
    description = fields.get("description", "")
    if not _unchanged(old_description, description):
        for desc in ("description", "synopsis"):
            key = f"TXXX:{desc}"
            existing = tags.getall(key)
            current = _text(existing[0].text) if existing else ""
            if desc == "description" or current == old_description or (existing and description == old_description):
                tags.delall(key)
                if description and (desc == "description" or existing):
                    tags.add(TXXX(encoding=3, desc=desc, text=description))

    for key, value in extras.items():
        if _unchanged(original.extras.get(key, ""), value):
            continue
        if key.startswith("TXXX:"):
            desc = key.split(":", 1)[1]
            if desc in {"description", "synopsis"}:
                continue
            tags.delall(key)
            if value:
                tags.add(TXXX(encoding=3, desc=desc, text=value))
        elif str(key).startswith("COMM"):
            if key in tags:
                del tags[key]
            if value:
                desc, lang = _id3_text_parts(key)
                tags.add(COMM(encoding=3, lang=lang, desc=desc, text=value))
        elif str(key).startswith("USLT"):
            if key in tags:
                del tags[key]
            if value:
                desc, lang = _id3_text_parts(key)
                tags.add(USLT(encoding=3, lang=lang, desc=desc, text=value))
        elif str(key).startswith(("SYLT", "POPM", "APIC")):
            continue
        elif key in tags or value:
            if key in ID3_FRAMES:
                _write_id3_text(tags, key, value)
            elif value:
                try:
                    tags[key] = value
                except Exception:
                    pass
            elif key in tags:
                del tags[key]


def _write_mp4(audio, fields, extras, original: Inventory):
    _ensure_tags(audio)
    for name, key in MP4_FIELDS.items():
        value = fields.get(name, "").strip() if name not in {"lyrics", "description", "comment"} else fields.get(name, "")
        if _unchanged(original.fields.get(name, ""), value, strip=name not in {"lyrics", "description", "comment"}):
            continue
        if name in {"track", "disc"}:
            pair = _parse_pair(value)
            if pair:
                audio[key] = [pair]
            elif key in audio:
                del audio[key]
            continue
        if value:
            audio[key] = [value]
        elif key in audio:
            del audio[key]
    old_description = original.fields.get("description", "")
    description = fields.get("description", "")
    if not _unchanged(old_description, description) and "ldes" in audio and (_text(audio.get("ldes")) == old_description or not description):
        if description:
            audio["ldes"] = [description]
        else:
            del audio["ldes"]
    for key, value in extras.items():
        if key in {"covr", "ldes"} or _unchanged(original.extras.get(key, ""), value):
            continue
        if value:
            if key.startswith("----:"):
                audio[key] = [value.encode("utf-8")]
            else:
                audio[key] = [value]
        elif key in audio:
            del audio[key]


def _write_mapping(audio, fields, extras, family: str, original: Inventory):
    _ensure_tags(audio)
    mapping = ASF_FIELDS if family == "asf" else VORBIS_FIELDS
    for name, key in mapping.items():
        value = fields.get(name, "")
        if name not in {"lyrics", "description", "comment"}:
            value = value.strip()
        if _unchanged(original.fields.get(name, ""), value, strip=name not in {"lyrics", "description", "comment"}):
            continue
        target = key
        if family != "asf":
            existing = next((item for item in audio.keys() if str(item).lower() == key.lower()), key)
            target = existing
        if value:
            audio[target] = [value] if family != "asf" else [value]
        elif target in audio:
            del audio[target]
    for key, value in extras.items():
        if key.lower() in {"metadata_block_picture", "wm/picture", "pictures"}:
            continue
        if _unchanged(original.extras.get(key, ""), value):
            continue
        if value:
            audio[key] = [value]
        elif key in audio:
            del audio[key]


def _cover_from_image(path: Path) -> Cover:
    data = path.read_bytes()
    cover = _measure_cover(data)
    if cover is None:
        raise ValueError("That image could not be read.")
    if cover.mime not in {"image/jpeg", "image/png"}:
        from PIL import Image

        image = Image.open(BytesIO(data)).convert("RGB")
        buffer = BytesIO()
        image.save(buffer, format="JPEG", quality=92)
        cover = _measure_cover(buffer.getvalue(), "image/jpeg")
    return cover


def _write_cover(audio, path: Path, cover: Cover | None, remove: bool):
    family = _family(audio, path)
    if family == "id3":
        _ensure_tags(audio)
        audio.tags.delall("APIC")
        if cover and not remove:
            audio.tags.add(
                APIC(
                    encoding=3,
                    mime=cover.mime,
                    type=3,
                    desc=cover.desc or "Cover",
                    data=cover.data,
                )
            )
        return
    if family == "mp4":
        _ensure_tags(audio)
        if remove or cover is None:
            if "covr" in audio:
                del audio["covr"]
            return
        fmt = MP4Cover.FORMAT_PNG if cover.mime == "image/png" else MP4Cover.FORMAT_JPEG
        audio["covr"] = [MP4Cover(cover.data, imageformat=fmt)]
        return
    if isinstance(audio, FLAC) or hasattr(audio, "clear_pictures"):
        audio.clear_pictures()
        if cover and not remove:
            picture = Picture()
            picture.data = cover.data
            picture.mime = cover.mime
            picture.type = 3
            picture.desc = cover.desc or "Cover"
            picture.width = cover.width
            picture.height = cover.height
            audio.add_picture(picture)
        return
    if family == "asf":
        _ensure_tags(audio)
        if "WM/Picture" in audio:
            del audio["WM/Picture"]
        if cover and not remove:
            audio["WM/Picture"] = [ASFByteArrayAttribute(_asf_picture_bytes(cover))]
        return
    key = "metadata_block_picture"
    if key in audio:
        del audio[key]
    if cover and not remove:
        picture = Picture()
        picture.data = cover.data
        picture.mime = cover.mime
        picture.type = 3
        picture.desc = cover.desc or "Cover"
        picture.width = cover.width
        picture.height = cover.height
        audio[key] = [base64.b64encode(picture.write()).decode("ascii")]


def save_file(original: Inventory, fields: dict[str, str], extras: dict[str, str], cover: Cover | None, remove_cover=False):
    path = original.path
    audio = File(path)
    if audio is None:
        raise ValueError(f"Music Kit cannot write metadata to {path.name}.")
    family = _family(audio, path)
    clean_fields = {name: fields.get(name, "") for name in FIELD_ORDER}
    if family == "id3":
        _write_id3(audio, clean_fields, extras, original)
    elif family == "mp4":
        _write_mp4(audio, clean_fields, extras, original)
    else:
        _write_mapping(audio, clean_fields, extras, family, original)
    if remove_cover or cover is not original.cover:
        _write_cover(audio, path, None if remove_cover else cover, remove_cover)
    audio.save()
    return load_file(path)


def replace_cover(path) -> Cover:
    return _cover_from_image(Path(path))


def apply_shared_fields(path, updates: dict[str, str], cover: Cover | None = None, *, replace_cover=False, remove_cover=False):
    inventory = load_file(path)
    fields = dict(inventory.fields)
    fields.update(updates)
    next_cover = inventory.cover
    if remove_cover:
        next_cover = None
    elif replace_cover:
        next_cover = cover
    return save_file(
        inventory,
        fields,
        dict(inventory.extras),
        next_cover,
        remove_cover=remove_cover,
    )


def print_import(inventory: Inventory) -> None:
    fields = inventory.fields
    rows = [
        ("File", str(inventory.path)),
        ("Title", fields.get("title") or "—"),
        ("Artist", fields.get("artist") or "—"),
        ("Album", fields.get("album") or "—"),
        ("Year", fields.get("date") or "—"),
        ("Format", f"{inventory.format}  ·  {format_bitrate(inventory.bitrate)}  ·  {format_duration(inventory.duration)}"),
        ("Cover", cover_summary(inventory.cover)),
        ("Lyrics", "Present" if fields.get("lyrics") else "None"),
        ("Description", "Present" if fields.get("description") else "None"),
        ("Tags", str(inventory.tag_count)),
    ]
    print(f"\nImported: {inventory.name}")
    width = max(len(label) for label, _ in rows)
    for label, value in rows:
        print(f"  {label.ljust(width)}  {value}")
    print("Opening the editor…\n")


def metadata_menu() -> None:
    import converter
    import settings
    from metadata_ui import open_editor

    from metadata_ui import open_batch_editor

    anchor = settings.terminal_window()
    paths = converter.selectAudioFiles(FILE_EXTRAS)
    if not paths:
        return
    inventories = []
    for path in paths:
        try:
            inventories.append(load_file(path))
        except Exception as error:
            print(f"Could not read {Path(path).name}: {error}")
    if not inventories:
        return
    if len(inventories) == 1:
        print_import(inventories[0])
        result = open_editor(inventories[0], anchor)
        print(f"Saved: {inventories[0].path}" if result == "saved" else "Editor closed.")
        return
    print(f"\nSelected {len(inventories)} songs.")
    result = open_batch_editor(inventories, anchor)
    print("Saved the selected songs." if result == "saved" else "Editor closed.")
