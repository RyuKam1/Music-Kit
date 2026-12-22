import re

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
