"""Measures every stage against the hand-labelled CSV."""
import asyncio
import csv
from pathlib import Path

from .ai import AI
from .config import BotConfig as Config
from .filters import Filters
from .models import Group, Message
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
    """Runs the scheme's whole chain on every row: what each block lets through."""
    from .pipeline import Pipeline  # it imports this module's neighbours

    filters = Filters(config, State())
    free = {r[0] for r in rows if free_verdict(filters, r[1]) is None}
    limit = asyncio.Semaphore(4)
    reached = [set() for _ in config.blocks]  # rows each block let through
    failed = []

    async def one(row):
        ident, text, _ = row
        async with limit:
            pipeline = Pipeline(config, State(), ai, retry_delays=(2, 8))
            group = Group([Message(chat_id=0, chat_title="", msg_id=0, date=0, author_id=None,
                                   author_name="", text=text)])
            decision = await pipeline._ask_ai(group)
            if decision.reason == "pending_ai":
                failed.append(f"{ident} ({decision.detail})")
                return
            for number in range(len(decision.steps or [])):
                if decision.reason == "sent" or number < len(decision.steps) - 1:
                    reached[number].add(ident)

    await asyncio.gather(*(one(r) for r in rows))
    done = [r for r in rows if not any(f.startswith(r[0] + " ") for f in failed)]
    lines = [report(f"блок {n} «{b.name}»", done, reached[n - 1])
             for n, b in enumerate(config.blocks, 1)]
    lines.append(report("вся воронка", done, free & (reached[-1] if reached else free)))
    if failed:
        lines.append("не получилось проверить: " + ", ".join(failed))
    lines.append(f"потрачено примерно ${ai.cost():.3f}")
    return lines
