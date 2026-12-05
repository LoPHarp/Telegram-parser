"""Measures every stage against the hand-labelled CSV."""
import asyncio
import csv
from pathlib import Path

from .ai import AI, AIUnavailable
from .config import BotConfig as Config
from .filters import Filters
from .state import State

YES = {"заказ", "да", "1", "+"}
NO = {"не заказ", "нет", "0", "-"}


def read_labels(path: Path) -> list[tuple[str, str, bool]]:
    """Returns (id, text, is_order) for labelled rows."""
    with open(path, encoding="utf-8-sig", newline="") as f:
        header = f.readline()
        f.seek(0)
        delimiter = max(",;\t", key=header.count)  # editors re-save with ; or tab
        rows, bad = [], []
        for row in csv.DictReader(f, delimiter=delimiter):
            label = " ".join(row["метка"].lower().split())
            if not label:
                continue
            if label not in YES | NO:
                bad.append(f"{row['id']}: {label!r}")
                continue
            text = row["текст"]
            if text[:1] == "'" and text[1:2] in "=+-@":
                text = text[1:]
            rows.append((row["id"], text, label in YES))
    if bad:
        raise ValueError("Непонятные метки (нужно «заказ» или «не заказ»): " + ", ".join(bad))
    return rows


def free_verdict(filters: Filters, text: str) -> str | None:
    """Text-only stages. Duplicates and blacklist depend on history, not on text."""
    if len(text) < filters.config.min_length:
        return "too_short"
    if filters.stop_word(text):
        return "stop_word"
    if filters.ad_reason(text):
        return "ad_pattern"
    if not filters.has_keywords(text):
        return "no_keywords"
    return None


def report(name: str, rows: list, passed: set[str]) -> str:
    orders = [r for r in rows if r[2]]
    noise = [r for r in rows if not r[2]]
    lost = [r[0] for r in orders if r[0] not in passed]
    extra = [r[0] for r in noise if r[0] in passed]
    line = (f"{name}: потеряно заказов {len(lost)} из {len(orders)}, "
            f"пропущено лишнего {len(extra)} из {len(noise)}")
    if lost:
        line += f"\n    потерянные id: {', '.join(lost)}"
    return line


def measure_free(rows: list, config: Config) -> list[str]:
    filters = Filters(config, State())
    verdicts = {r[0]: free_verdict(filters, r[1]) for r in rows}
    lines = []
    for code in ("too_short", "stop_word", "ad_pattern", "no_keywords"):
        passed = {i for i, v in verdicts.items() if v != code}
        lines.append(report(f"этап {code} отдельно", rows, passed))
    lines.append(report("все бесплатные вместе", rows,
                        {i for i, v in verdicts.items() if v is None}))
    return lines


async def measure_ai(rows: list, config: Config, ai: AI) -> list[str]:
    """Each model sees every row, so each stage is measured on its own."""
    filters = Filters(config, State())
    free = {r[0] for r in rows if free_verdict(filters, r[1]) is None}
    limit = asyncio.Semaphore(4)
    seeking, matched, failed = set(), set(), []

    async def one(row):
        ident, text, _ = row
        async with limit:
            try:
                if await ai.seeking(text):
                    seeking.add(ident)
                verdict = await ai.assess(text)
                if verdict.match and verdict.confidence >= config.sonnet_min_confidence:
                    matched.add(ident)
            except AIUnavailable as e:
                failed.append(f"{ident} ({e})")

    await asyncio.gather(*(one(r) for r in rows))
    done = [r for r in rows if not any(f.startswith(r[0] + " ") for f in failed)]
    lines = [
        report("Haiku отдельно", done, seeking),
        report("Sonnet отдельно", done, matched),
        report("вся воронка", done, free & seeking & matched),
    ]
    if failed:
        lines.append("не получилось проверить: " + ", ".join(failed))
    lines.append(f"потрачено примерно ${ai.cost():.3f}")
    return lines
