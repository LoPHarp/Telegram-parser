"""Builds a CSV for manual labelling: likely orders, near misses and noise."""
import csv
import json
import random
import re
from dataclasses import replace
from pathlib import Path

from .config import Config
from .export_reader import iter_all
from .filters import Filters
from .models import Group
from .splicer import Splicer
from .state import State
from .text import normalize

# stratum: how many rows
QUOTAS = {
    "request": 70,       # passed the filters and reads like a request
    "keywords_only": 25, # passed the filters, no request wording
    "ad": 25,            # cut as advertisement
    "cut_request": 30,   # no keywords but reads like a request: possible false cuts
    "cut_random": 20,    # no keywords, anything
    "other_cut": 10,     # too short or duplicate
}

REQUEST = re.compile(
    r"(?<!\w)(нужен|нужна|нужно|нужны|надо|ищу|ищем|кто может|кто нибудь|кто то может|"
    r"подскажите|посоветуйте|порекомендуйте|требуется|потрібен|потрібна|шукаю|підкажіть|"
    r"порадьте|looking for|need|anyone|can someone|recommend)(?!\w)"
)

COLUMNS = ["id", "метка", "текст", "чат", "дата"]


def stratum(reason: str | None, text: str) -> str | None:
    asks = REQUEST.search(normalize(text)) is not None
    if reason is None:
        return "request" if asks else "keywords_only"
    if reason == "ad_pattern":
        return "ad"
    if reason == "no_keywords":
        return "cut_request" if asks else "cut_random"
    if reason in ("too_short", "duplicate"):
        return "other_cut"
    return None


def iter_groups(paths: list[Path], config: Config):
    splicer = Splicer(config.splice_quiet_seconds, config.first_bot.splice_max_seconds)
    for msg in iter_all(paths):
        yield from splicer.add(msg)
    yield from splicer.flush_all()


def collect(paths: list[Path], config: Config, since: int = 0, seed: int = 1) -> list[tuple]:
    """Reservoir sampling per stratum, so memory does not grow with the chat."""
    rng = random.Random(seed)
    # the strata need the word list even when the filter is switched off
    filters = Filters(replace(config.first_bot, keywords_enabled=True), State())
    picked: dict[str, list[tuple[str, Group, str | None]]] = {name: [] for name in QUOTAS}
    seen = dict.fromkeys(QUOTAS, 0)
    texts: set[str] = set()
    for group in iter_groups(paths, config):
        if group.first.date < since:
            continue
        dropped = filters.check(group)
        reason = dropped[0] if dropped else None
        text = group.text
        name = stratum(reason, text)
        key = normalize(text)
        if not name or not key or (key in texts and reason != "duplicate"):
            continue
        texts.add(key)
        seen[name] += 1
        row = (name, group, reason)
        if len(picked[name]) < QUOTAS[name]:
            picked[name].append(row)
        elif (slot := rng.randrange(seen[name])) < QUOTAS[name]:
            picked[name][slot] = row
    rows = [row for bucket in picked.values() for row in bucket]
    rng.shuffle(rows)  # so the labeller cannot guess the stratum from the order
    return rows


def _safe_cell(text: str) -> str:
    """Spreadsheets treat these as formulas."""
    return "'" + text if text.startswith(("=", "+", "-", "@")) else text


def write_sample(rows: list[tuple], csv_path: Path) -> None:
    from datetime import datetime

    csv_path.parent.mkdir(parents=True, exist_ok=True)
    meta = {}
    with open(csv_path, "w", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(COLUMNS)
        for number, (name, group, reason) in enumerate(rows, 1):
            m = group.first
            date = datetime.fromtimestamp(m.date).strftime("%d.%m.%Y %H:%M")
            writer.writerow([number, "", _safe_cell(group.text), m.chat_title, date])
            meta[number] = {"stratum": name, "reason": reason, "chat_id": m.chat_id,
                            "msg_ids": group.msg_ids, "author_id": m.author_id}
    meta_path = csv_path.with_name(csv_path.stem + "_meta.json")
    meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")
