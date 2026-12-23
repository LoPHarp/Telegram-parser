"""Statistics from the log of calls and changes: by model, by time, the cache and rechecks."""
import time
from datetime import datetime, timedelta

from .ai import MIN_CACHE_TOKENS, prices_for
from .i18n import N_, tr
from .providers import DEFAULT_PRICES, model_name

CHARS_PER_TOKEN = 2.5  # Russian text: about two and a half letters per token
FIVE_MINUTES, HOUR = 300, 3600
MOST_DAYS = 31  # a longer time is shown by weeks
GAPS = (
    ("short", N_("меньше 5 минут")),
    ("middle", N_("от 5 минут до часа")),
    ("long", N_("больше часа")),
)


def order(model: str) -> tuple:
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
            "cache_write": 0, "cost": 0.0, "rerun_cost": 0.0, "rerun_tokens": 0,
            "unpriced": 0})
        for name in ("input", "output", "cache_read", "cache_write"):
            t[name] += r[name] or 0
        t["cost"] += r["cost"] or 0
        t["unpriced"] += r["cost"] is None  # nobody told this model's price
        if r["rerun"] == "bad":
            pass  # paid, but the answer was not in the right form and was asked again
        elif r["rerun"]:
            t["reruns"] += 1
            t["rerun_cost"] += r["cost"] or 0
            t["rerun_tokens"] += sum(r[n] or 0 for n in ("input", "output", "cache_read",
                                                          "cache_write"))
        else:
            t["messages"] += 1
            t["passed" if r["passed"] else "stopped"] += 1
    return sorted(table.values(), key=lambda t: order(t["model"]))


def checked(rows) -> int:
    """How many messages the models looked at; one that several blocks saw counts once."""
    first = [r for r in rows if not r["rerun"]]
    return len({(r["bot_id"], r["journal_id"]) if r["journal_id"] is not None else r["id"]
                for r in first})


# --- by time ---

def per_hour(times: list[int], now: float) -> float:
    """Calls per hour on average, from the first call until now (at least one hour)."""
    if not times:
        return 0.0
    return len(times) / max((now - times[0]) / HOUR, 1.0)


def day_start(moment: float) -> int:
    d = datetime.fromtimestamp(moment)
    return int(datetime(d.year, d.month, d.day).timestamp())


def _start_of(day: datetime) -> int:
    return int(datetime(day.year, day.month, day.day).timestamp())


def root_view(period: str, first: int | None, now: float) -> dict:
    """What the chart shows for a period: today by hours, longer ones by days or weeks."""
    if period == "today":
        return {"kind": "hours", "start": day_start(now)}
    today = datetime.fromtimestamp(day_start(now))
    begin = today - timedelta(days=6)
    if period == "all" and first is not None:
        begin = min(begin, datetime.fromtimestamp(day_start(first)))
    days = (today - begin).days + 1
    if days <= MOST_DAYS:
        return {"kind": "days", "start": _start_of(begin), "count": days}
    monday = begin - timedelta(days=begin.weekday())
    return {"kind": "weeks", "start": _start_of(monday),
            "count": (today - monday).days // 7 + 1}


def view_end(view: dict) -> int:
    begin = datetime.fromtimestamp(view["start"])
    if view["kind"] == "minutes":
        return view["start"] + HOUR
    days = {"hours": 1, "days": view.get("count", 7), "weeks": 7 * view.get("count", 1)}
    return _start_of(begin + timedelta(days=days[view["kind"]]))


def timeline(rows, view: dict) -> dict:
    """Calls and dollars of each model in every week, day, hour or minute of the view.

    Days and hours go by the clock on the wall, so a day with a shifted clock keeps 24 hours.
    """
    kind, begin = view["kind"], datetime.fromtimestamp(view["start"])
    if kind == "minutes":
        buckets = [{"start": view["start"] + 60 * n} for n in range(60)]
    elif kind == "hours":
        buckets = [{"start": int((begin + timedelta(hours=n)).timestamp()), "hour": n}
                   for n in range(24)]
    else:
        size = 7 if kind == "weeks" else 1
        buckets = [{"start": _start_of(begin + timedelta(days=size * n))}
                   for n in range(view["count"])]
    for bucket in buckets:
        bucket["models"] = {}
    end = view_end(view)
    for r in rows:
        if not view["start"] <= r["ts"] < end:
            continue
        moment = datetime.fromtimestamp(r["ts"])
        if kind == "minutes":
            index = (r["ts"] - view["start"]) // 60
        elif kind == "hours":
            index = moment.hour
        else:
            index = (moment.date() - begin.date()).days // (7 if kind == "weeks" else 1)
        count, cost = buckets[index]["models"].get(r["model"], (0, 0.0))
        buckets[index]["models"][r["model"]] = (count + 1, cost + (r["cost"] or 0))
    models = sorted({m for b in buckets for m in b["models"]}, key=order)
    return view | {"buckets": buckets, "models": models}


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


RULE = N_("Правило простыми словами: если модель вызывается чаще, чем раз в 5 минут, "
          "выгоден кэш на 5 минут. Если паузы от 5 минут до часа, но вызовов больше 2-3 в час, "
          "выгоден кэш на час. Если вызовы редкие, кэш не нужен: запись в кэш дороже обычного "
          "запроса, и окупается только когда из кэша потом читают.")
MODE_NAMES = {"none": N_("без кэша"), "5m": N_("кэш на 5 минут"), "1h": N_("кэш на 1 час")}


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
        why = tr("Вызовов пока не было, советовать не из чего.")
    elif too_short:
        why = (tr("Начало запроса, которое повторяется, примерно {} токенов, а кэш работает "
                  "только от {}. Кэш здесь ничего не даст.", round(tokens), MIN_CACHE_TOKENS))
    elif best == "none":
        why = tr("Паузы между вызовами длинные: кэш успевает пропасть, запись в него не окупается.")
    else:
        why = (tr("С ним эта часть запросов стоила бы ${:.4f} вместо ${:.4f}: экономия ${:.4f}, "
                  "около ${:.2f} в месяц.", costs[best], costs['none'], saving,
                  saving / days * 30))
    current = {r["ttl"] for r in rows[-20:]} if rows else set()
    return {"model": rows[0]["model"] if rows else "", "calls": len(times),
            "per_hour": per_hour(times, now), "gaps": gaps(times), "tokens": round(tokens),
            "costs": costs, "best": best, "best_name": tr(MODE_NAMES[best]), "saving": saving,
            "month_saving": saving / days * 30, "why": why,
            "current": current.pop() if len(current) == 1 else "mixed" if current else ""}


# --- rechecks after edits ---

CASES = {
    "a": N_("Отсеял первый блок, спросили заново с него"),
    "b": N_("Отсеял один из следующих блоков, спросили заново с него"),
    "c": N_("Был заказ, последний блок спросили заново, чтобы обновить карточку"),
    "free": N_("Отсеяли бесплатные фильтры, проверили всё заново"),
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
              "wasted": 0, "cases": {key: {"name": tr(name), "count": 0, "orders": 0}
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
