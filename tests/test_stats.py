import asyncio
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


def test_calls_by_hour_and_by_minute():
    times = [DAY + 3600 * 9 + 5, DAY + 3600 * 9 + 70, DAY + 3600 * 13]
    hours = stats.by_hour(times, DAY)
    assert hours[9] == 2 and hours[13] == 1 and sum(hours) == 3
    minutes = stats.by_minute(times, DAY + 3600 * 9)
    assert minutes[0] == 1 and minutes[1] == 1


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
