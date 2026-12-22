"""The names inside {{…}} in prompts and card templates, in every language of the program.

The program keeps the Russian names; {{text}} and {{block 1: title}} mean the same as {{текст}}
and {{блок 1: title}}. So schemes written in one language go on working after a switch.
"""
import re

from .i18n import N_, every, tr

MARK = re.compile(r"\{\{\s*([^{}]+?)\s*\}\}")
NAMES = [N_("текст"), N_("автор"), N_("ник автора"), N_("чат"), N_("время"),
         N_("ссылка на сообщение"), N_("ссылка на автора"), N_("есть фото"),
         N_("примеры отметок"), N_("заголовок"), N_("написать человеку"),
         N_("перейти к сообщению"), N_("пометка о пропущенном")]
ANSWER = N_("ответ блока {}")
FIELD = N_("блок {}: {}")
OWN = ("ответ блока ", "блок ")  # how the names of the blocks' answers begin


def _pattern(template: str) -> re.Pattern:
    parts = [re.escape(part.lower()) for part in template.split("{}")]
    return re.compile(parts[0] + r"(\d+)" + r"(.*)".join(parts[1:]) + "$", re.DOTALL)


_KNOWN = {other.lower(): name for name in NAMES for other in every(name)}
_ANSWERS = [_pattern(t) for t in every(ANSWER)]
_FIELDS = [_pattern(t) for t in every(FIELD)]


def canonical(name: str) -> str:
    """The program's own name of a mark written in any language."""
    name = name.strip().lower()
    if name in _KNOWN:
        return _KNOWN[name]
    for pattern in _ANSWERS:
        if found := pattern.match(name):
            return ANSWER.format(found.group(1))
    for pattern in _FIELDS:
        if found := pattern.match(name):
            return FIELD.format(found.group(1), found.group(2).strip())
    return name


def shown(name: str) -> str:
    """The mark's name in the chosen language, for the window's buttons."""
    if name in NAMES:
        return tr(name)
    if found := _ANSWERS[0].match(name):
        return tr(ANSWER, found.group(1))
    if found := _FIELDS[0].match(name):
        return tr(FIELD, found.group(1), found.group(2).strip())
    return name


def translated(text: str) -> str:
    """A starting prompt or template with its marks in the chosen language."""
    return MARK.sub(lambda found: "{{" + shown(canonical(found.group(1))) + "}}", text)
