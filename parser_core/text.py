import hashlib
import re

_URL = re.compile(r"(?:https?://|www\.|t\.me/)\S+", re.IGNORECASE)
# No dots or commas between digits: those are dates and prices.
_PHONE = re.compile(r"(?<![\w+.,])\+?\(?\d(?:[ \u00a0\-()]{0,2}\d){7,14}(?![\w]|[.,]\d)")


def normalize(text: str) -> str:
    """Lower case, ё as е, punctuation and emoji removed, spaces collapsed."""
    text = text.lower().replace("ё", "е").replace("’", "'")
    text = re.sub(r"[^\w\s']", " ", text)
    return " ".join(text.split())


def text_hash(text: str, extra: str = "") -> str:
    return hashlib.sha256(f"{normalize(text)}\0{extra}".encode()).hexdigest()


def count_links(text: str) -> int:
    return len(_URL.findall(text))


def count_phones(text: str) -> int:
    found = _PHONE.findall(_URL.sub(" ", text))
    return sum(_looks_like_phone(f) for f in found)


def _looks_like_phone(candidate: str) -> bool:
    digits = re.sub(r"\D", "", candidate)
    if candidate.startswith("+") or digits.startswith("00"):
        return True
    if digits.startswith("0"):
        return len(digits) >= 10  # 0XX XXX XX XX
    if digits.startswith("357"):
        return len(digits) == 11
    # Local numbers are 8 digits; "1500 - 2000" starts with other digits or is spaced out.
    return len(digits) == 8 and digits[:2] in ("22", "23", "24", "25", "26", "94", "95",
                                                "96", "97", "99") and " - " not in candidate


# Russian and Ukrainian verb prefixes: «шпакл» must also find «зашпаклевать»
_PREFIXES = ("пере", "пред", "обо", "отъ", "воз", "вос", "раз", "рас", "роз", "про", "под",
             "під", "від", "при", "за", "по", "от", "вы", "ви", "на", "до", "из", "об", "со",
             "зі", "у", "с", "з")
_PREFIXED = re.compile(r"[а-яіїєґ]{4,}")  # short and English stems stay strict


def stem_pattern(stems: list[str], prefixes: bool = False,
                 whole_up_to: int = 0) -> re.Pattern | None:
    """Matches any of the stems at the start of a word, optionally after verb prefixes.

    Stems of at most `whole_up_to` letters match only as whole words.
    """
    plain, prefixed = [], []
    for stem in filter(None, map(normalize, stems)):
        part = re.escape(stem).replace(r"\ ", r"\s+")
        if len(stem) <= whole_up_to:
            part += r"(?!\w)"
        (prefixed if prefixes and _PREFIXED.match(stem) else plain).append(part)
    groups = []
    if plain:
        groups.append("|".join(plain))
    if prefixed:
        groups.append(f"(?:{'|'.join(_PREFIXES)}){{0,2}}(?:{'|'.join(prefixed)})")
    if not groups:
        return None
    return re.compile(r"(?<!\w)(?:" + "|".join(groups) + r")")
