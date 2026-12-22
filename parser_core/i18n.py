"""The program's languages. The texts in the code are Russian; the other languages are tables.

tr("Нашлось {} сообщений", 5) looks the text up in the chosen language and fills in the values.
A text that is not in the table stays Russian, so a forgotten one never breaks the window.
"""
import locale
import os

from .locales import el, en, uk

LANGUAGES = {"en": "English", "ru": "Русский", "uk": "Українська", "el": "Ελληνικά"}
SOURCE = "ru"
TABLES = {"en": en.TEXTS, "uk": uk.TEXTS, "el": el.TEXTS}
_current = SOURCE


def language() -> str:
    return _current


def set_language(code: str) -> None:
    global _current
    _current = code if code in LANGUAGES else SOURCE


def system_language() -> str:
    """The computer's language if the program knows it, otherwise English."""
    names = [os.environ.get(name, "") for name in ("LC_ALL", "LC_MESSAGES", "LANG")]
    try:
        import ctypes

        number = ctypes.windll.kernel32.GetUserDefaultUILanguage()
        names.insert(0, locale.windows_locale.get(number, ""))
    except AttributeError:  # not Windows
        pass
    name = next(filter(None, names), "")
    return name[:2].lower() if name[:2].lower() in LANGUAGES else "en"


def tr(text: str, *values, to: str | None = None) -> str:
    """to: a language other than the current one."""
    found = TABLES.get(to or _current, {}).get(text, text)
    return found.format(*values) if values else found


def N_(text: str) -> str:
    """Marks a text that is translated later, where it is shown: tr(CONSTANT)."""
    return text


def every(text: str) -> list[str]:
    """The text in all languages, the source first."""
    return [text] + [table.get(text, text) for table in TABLES.values()]


def plural(number: int, one: str, few: str, many: str) -> str:
    """The word that goes with the number: 1 чат, 2 чата, 5 чатов."""
    key = f"{one}|{few}|{many}"
    forms = tr(key).split("|")
    if len(forms) == 2:  # English and Greek
        return forms[0] if number == 1 else forms[1]
    tail, two = number % 10, number % 100
    if tail == 1 and two != 11:
        return forms[0]
    return forms[1] if 2 <= tail <= 4 and not 12 <= two <= 14 else forms[2]
