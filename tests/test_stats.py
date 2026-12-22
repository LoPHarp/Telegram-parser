import asyncio
import time
from datetime import datetime

import pytest

from parser_core import stats
from parser_core.ai import DEFAULT_PRICES, Call
from parser_core.state import State

HAIKU, SONNET = "claude-haiku-5-5", "claude-sonnet-5-5"
DAY = int(datetime(2026, 12, 21).timestamp())


def add(state, ts, model=SONNET, rerun="", passed=True, cache_read=0, cache_write=0,
        prefix=5000):
    call = Call(model, 1000, 100, cache_read, cache_write, "none", prefix)
    state.add_call(ts, "b", 1, 1, call, call.cost(), passed, rerun)


def test_gaps_are_sorted_into_three_buckets():
    times = [0, 60, 400, 4500, 4510]
    assert stats.gaps(times) == {"short": 2, "middle": 1, "long": 1}


def test_timeline_by_hour_and_by_minute():
    state = State()
    for ts in (DAY + 60, DAY + 3600 * 9 + 5, DAY + 3600 * 9 + 125):
        add(state, ts)
    add(state, DAY + 3600 * 9 + 6, HAIKU)
    day = stats.timeline(state.calls(), {"kind": "hours", "start": DAY})
    assert [b["hour"] for b in day["buckets"]] == list(range(24))
    assert day["models"] == [HAIKU, SONNET]
    count, cost = day["buckets"][9]["models"][SONNET]
    assert count == 2 and cost == pytest.approx(2 * (1000 * 2 + 100 * 10) / 1e6)
    assert sum(c for b in day["buckets"] for c, _ in b["models"].values()) == 4
    minutes = stats.timeline(state.calls(), {"kind": "minutes", "start": DAY + 3600 * 9})
    assert len(minutes["buckets"]) == 60
    assert [i for i, b in enumerate(minutes["buckets"]) if b["models"]] == [0, 2]


def test_long_time_is_shown_by_weeks_and_short_by_days():
    now = DAY + 3600 * 12
    assert stats.root_view("today", None, now) == {"kind": "hours", "start": DAY}
    assert stats.root_view("week", DAY - 90 * 86400, now)["count"] == 7
    assert stats.root_view("all", None, now)["count"] == 7
    assert stats.root_view("all", DAY - 20 * 86400, now)["kind"] == "days"
    long = stats.root_view("all", DAY - 200 * 86400, now)
    assert long["kind"] == "weeks" and long["start"] <= DAY - 200 * 86400
    assert stats.view_end(long) > now


@pytest.mark.skipif(not hasattr(time, "tzset"), reason="the time zone cannot be changed")
def test_clock_shift_keeps_24_hours_and_whole_days(monkeypatch):
    monkeypatch.setenv("TZ", "Europe/Kyiv")
    time.tzset()
    try:
        for shifted, hours in (((2026, 10, 25), 25), ((2026, 3, 29), 23)):
            start = int(time.mktime((*shifted, 0, 0, 0, 0, 0, -1)))
            view = {"kind": "hours", "start": start}
            assert stats.view_end(view) - start == hours * 3600
            state = State()
            for n in range(hours):
                add(state, start + n * 3600)
            day = stats.timeline(state.calls(), view)
            assert len(day["buckets"]) == 24
            assert sum(b["models"][m][0] for b in day["buckets"] for m in b["models"]) == hours
            days = stats.timeline(state.calls(), {"kind": "days", "start": start, "count": 2})
            assert days["buckets"][0]["models"] and not days["buckets"][1]["models"]
    finally:
        monkeypatch.undo()
        time.tzset()


def test_per_hour_and_totals():
    now = DAY + 10 * 3600
    times = [DAY - 86400 * 3, DAY + 3600, DAY + 7200]
    assert stats.totals(times, now) == {"today": 2, "week": 3, "all": 3}
    assert stats.per_hour([now - 1800, now - 900], now) == 2  # at least one hour counted
    assert stats.per_hour(times, now) == pytest.approx(3 / 82)


def test_frequent_calls_want_the_short_cache():
    times = [i * 60 for i in range(100)]  # every minute
    costs = stats.cache_costs(times, 2000, DEFAULT_PRICES[SONNET])
    assert costs["5m"] < costs["1h"] < costs["none"]


def test_calls_every_twenty_minutes_want_the_hour_cache():
    times = [i * 1200 for i in range(30)]
    costs = stats.cache_costs(times, 2000, DEFAULT_PRICES[SONNET])
    assert costs["1h"] < costs["none"] < costs["5m"]  # the 5-minute cache only adds writes


def test_rare_calls_want_no_cache():
    times = [i * 7200 for i in range(10)]
    costs = stats.cache_costs(times, 2000, DEFAULT_PRICES[SONNET])
    assert costs["none"] == min(costs.values())


def test_advice_knows_that_a_short_start_is_not_cached():
    state = State()
    for i in range(50):
        add(state, i * 60, HAIKU, prefix=600)  # 240 tokens: below the minimum
    advice = stats.cache_advice(state.calls(), 50 * 60)
    assert advice["best"] == "none" and "512" in advice["why"]
    state = State()
    for i in range(50):
        add(state, i * 60, prefix=5000)
    advice = stats.cache_advice(state.calls(), 50 * 60)
    assert advice["best"] == "5m" and advice["saving"] > 0 and "в месяц" in advice["why"]


def test_measured_cache_size_wins_over_the_guess():
    state = State()
    add(state, 0, cache_write=3000, prefix=100)
    add(state, 60, cache_read=3000, prefix=100)
    assert stats.prefix_tokens(state.calls()) == 3000


def test_model_table_counts_reruns_apart():
    state = State()
    add(state, 1, HAIKU, passed=True)
    add(state, 2, HAIKU, passed=False)
    add(state, 3, SONNET)
    add(state, 4, SONNET, rerun="edit")
    haiku, sonnet = stats.by_model(state.calls())
    assert (haiku["name"], haiku["messages"], haiku["passed"], haiku["stopped"]) == (
        "Haiku", 2, 1, 1)
    assert sonnet["messages"] == 1 and sonnet["reruns"] == 1
    assert sonnet["rerun_cost"] == pytest.approx(sonnet["cost"] / 2)


def test_rechecks_tell_what_edits_gave_and_cost():
    state = State()
    for before, after, block in (("ai_dropped", "sent", 1), ("ai_dropped", "ai_dropped", 2),
                                 ("sent", "sent", 2), ("sent", "ai_dropped", 2)):
        state.add_change(1, "b", 1, "edit", before, after, block)
    state.add_change(2, "b", 2, "glue", "too_short", "sent", 0)
    state.add_change(3, "b", 3, "delete", "sent", "sent")
    add(state, 1)
    add(state, 2, rerun="edit")
    result = stats.rechecks(state.changes(), state.calls())
    assert (result["edited"], result["glued"], result["deleted"]) == (4, 1, 1)
    assert result["became_orders"] == 2 and result["lost_orders"] == 1
    assert result["wasted"] == 1
    assert result["cases"]["a"]["orders"] == 1 and result["cases"]["c"]["count"] == 2
    assert result["models"][0]["growth"] == pytest.approx(2.0)
