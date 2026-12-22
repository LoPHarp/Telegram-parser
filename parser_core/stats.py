"""Statistics from the log of calls and changes: by model, by time, the cache and rechecks."""
import time
from datetime import datetime, timedelta

from .ai import DEFAULT_PRICES, MIN_CACHE_TOKENS, prices_for

CHARS_PER_TOKEN = 2.5  # Russian text: about two and a half letters per token
FIVE_MINUTES, HOUR = 300, 3600
GAPS = (("short", "меньше 5 минут"), ("middle", "от 5 минут до часа"), ("long", "больше часа"))
MODEL_NAMES = {"claude-haiku-5-5": "Haiku", "claude-sonnet-5-5": "Sonnet",
               "claude-opus-5-5": "Opus"}


def model_name(model: str) -> str:
    return MODEL_NAMES.get(model, model)


def _order(model: str) -> tuple:
    known = list(DEFAULT_PRICES)
    return (known.index(model) if model in known else len(known), model)


# --- by model ---

def by_model(rows) -> list[dict]:
    """rows: calls. First checks and repeated ones (after an edit) are counted apart."""
    table: dict[str, dict] = {}
    for r in rows:
        t = table.setdefault(r["model"], {
            "model": r["model"], "name": model_name(r["model"]), "messages": 0, "passed": 0,
            "stopped": 0, "reruns": 0, "input": 0, "output": 0, "cache_read": 0,
            "cache_write": 0, "cost": 0.0, "rerun_cost": 0.0, "rerun_tokens": 0})
        for name in ("input", "output", "cache_read", "cache_write"):
            t[name] += r[name] or 0
        t["cost"] += r["cost"] or 0
        if r["rerun"]:
            t["reruns"] += 1
            t["rerun_cost"] += r["cost"] or 0
            t["rerun_tokens"] += sum(r[n] or 0 for n in ("input", "output", "cache_read",
                                                          "cache_write"))
        else:
            t["messages"] += 1
            t["passed" if r["passed"] else "stopped"] += 1
    return sorted(table.values(), key=lambda t: _order(t["model"]))


# --- by time ---

def per_hour(times: list[int], now: float) -> float:
    """Calls per hour on average, from the first call until now (at least one hour)."""
    if not times:
        return 0.0
    return len(times) / max((now - times[0]) / HOUR, 1.0)


def day_start(moment: float) -> int:
    d = datetime.fromtimestamp(moment)
    return int(datetime(d.year, d.month, d.day).timestamp())


def by_hour(times: list[int], day: int) -> list[int]:
    """Calls in each of the 24 hours of the day that starts at `day` (local time)."""
    counts = [0] * 24
    end = int((datetime.fromtimestamp(day) + timedelta(days=1)).timestamp())
    for ts in times:
        if day <= ts < end:
            counts[datetime.fromtimestamp(ts).hour] += 1
    return counts


def by_minute(times: list[int], hour: int) -> list[int]:
    """Calls in each minute of the hour that starts at `hour`."""
    counts = [0] * 60
    for ts in times:
        if hour <= ts < hour + HOUR:
            counts[(ts - hour) // 60] += 1
    return counts


def totals(times: list[int], now: float) -> dict[str, int]:
    today = day_start(now)
    week = int((datetime.fromtimestamp(today) - timedelta(days=6)).timestamp())
    return {"today": sum(ts >= today for ts in times), "week": sum(ts >= week for ts in times),
            "all": len(times)}


def gaps(times: list[int]) -> dict[str, int]:
    """How long the model waited between two calls in a row."""
    result = {key: 0 for key, _ in GAPS}
    for before, after in zip(times, times[1:]):
        gap = after - before
        result["short" if gap < FIVE_MINUTES else "middle" if gap < HOUR else "long"] += 1
    return result


# --- the cache ---

def prefix_tokens(rows) -> float:
    """The start of the request that the cache could keep, in tokens.

    Measured where the cache worked; otherwise guessed from its length in letters.
    """
    measured = [r["cache_read"] + r["cache_write"] for r in rows
                if (r["cache_read"] or 0) + (r["cache_write"] or 0) > 0]
    if measured:
        return sum(measured) / len(measured)
    chars = [r["prefix_chars"] or 0 for r in rows]
    return (sum(chars) / len(chars) / CHARS_PER_TOKEN) if chars else 0.0


def cache_costs(times: list[int], tokens: float, price: dict) -> dict[str, float]:
    """What the cacheable start of the requests cost (dollars) with each kind of cache.

    Each call reads the cache if the previous one was recent enough (a read keeps the
    cache alive for another 5 minutes or hour), otherwise writes it anew.
    """
    per = tokens / 1_000_000
    result = {"none": len(times) * per * price["input"], "5m": 0.0, "1h": 0.0}
    for mode, life, write in (("5m", FIVE_MINUTES, "write_5m"), ("1h", HOUR, "write_1h")):
        for number, ts in enumerate(times):
            fresh = number and ts - times[number - 1] < life
            result[mode] += per * (price["cache_read"] if fresh else price[write])
    return result


RULE = ("Правило простыми словами: если модель вызывается чаще, чем раз в 5 минут, "
        "выгоден кэш на 5 минут. Если паузы от 5 минут до часа, но вызовов больше 2-3 в час, "
        "выгоден кэш на час. Если вызовы редкие, кэш не нужен: запись в кэш дороже обычного "
        "запроса, и окупается только когда из кэша потом читают.")
MODE_NAMES = {"none": "без кэша", "5m": "кэш на 5 минут", "1h": "кэш на 1 час"}


def cache_advice(rows, now: float, prices: dict | None = None) -> dict:
    """For one model: the pauses, what each cache would have cost, and the advice."""
    times = [r["ts"] for r in rows]
    price = prices_for(rows[0]["model"], prices) if rows else DEFAULT_PRICES["claude-haiku-5-5"]
    tokens = prefix_tokens(rows)
    costs = cache_costs(times, tokens, price)
    days = max((now - times[0]) / 86400, 1.0) if times else 1.0
    too_short = tokens < MIN_CACHE_TOKENS
    best = "none" if too_short or not times else min(costs, key=costs.get)
    saving = costs["none"] - costs[best]
    if not times:
        why = "Вызовов пока не было, советовать не из чего."
    elif too_short:
        why = (f"Начало запроса, которое повторяется, примерно {round(tokens)} токенов, а кэш "
               f"работает только от {MIN_CACHE_TOKENS}. Кэш здесь ничего не даст.")
    elif best == "none":
        why = "Паузы между вызовами длинные: кэш успевает пропасть, запись в него не окупается."
    else:
        why = (f"С ним эта часть запросов стоила бы ${costs[best]:.4f} вместо "
               f"${costs['none']:.4f}: экономия ${saving:.4f}, около ${saving / days * 30:.2f} "
               "в месяц.")
    current = {r["ttl"] for r in rows[-20:]} if rows else set()
    return {"model": rows[0]["model"] if rows else "", "calls": len(times),
            "per_hour": per_hour(times, now), "gaps": gaps(times), "tokens": round(tokens),
            "costs": costs, "best": best, "best_name": MODE_NAMES[best], "saving": saving,
            "month_saving": saving / days * 30, "why": why,
            "current": current.pop() if len(current) == 1 else "mixed" if current else ""}


# --- rechecks after edits ---

CASES = {
    "a": "Haiku отсеяла, спросили заново с Haiku",
    "b": "Haiku пропустила, Sonnet отсеяла, спросили заново только Sonnet",
    "c": "Был заказ, Sonnet спросили заново, чтобы обновить карточку",
    "free": "Отсеяли бесплатные фильтры, проверили всё заново",
}


def _case(change) -> str:
    if change["before"] == "sent":
        return "c"
    if change["before"] == "ai_dropped":
        return "a" if change["from_block"] == 1 else "b"
    return "free"


def rechecks(changes, calls) -> dict:
    """What edits, continuations and deletions cost and what they gave."""
    result = {"edited": 0, "glued": 0, "deleted": 0, "became_orders": 0, "lost_orders": 0,
              "wasted": 0, "cases": {key: {"name": name, "count": 0, "orders": 0}
                                     for key, name in CASES.items()}}
    for c in changes:
        if c["kind"] == "delete":
            result["deleted"] += 1
            continue
        result["glued" if c["kind"] == "glue" else "edited"] += 1
        if c["from_block"] is None:
            continue  # rechecks are off: only the card's text changed, nobody was asked
        case = result["cases"][_case(c)]
        case["count"] += 1
        if c["after"] == "sent":
            case["orders"] += 1
            if c["before"] != "sent":
                result["became_orders"] += 1
        elif c["before"] == "sent":
            result["lost_orders"] += 1
        else:
            result["wasted"] += 1  # asked again, and nothing changed
    models = by_model(calls)
    result["models"] = [{"name": m["name"], "reruns": m["reruns"],
                         "tokens": m["rerun_tokens"], "cost": m["rerun_cost"],
                         "growth": (m["cost"] / (m["cost"] - m["rerun_cost"])
                                    if m["cost"] > m["rerun_cost"] else 1.0)}
                        for m in models]
    result["cost"] = sum(m["rerun_cost"] for m in models)
    return result


def since_of(period: str, now: float | None = None) -> int:
    """"today", "week" or "all"."""
    now = time.time() if now is None else now
    if period == "today":
        return day_start(now)
    if period == "week":
        return int((datetime.fromtimestamp(day_start(now)) - timedelta(days=6)).timestamp())
    return 0
