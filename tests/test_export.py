import json

from helpers import msg
from parser_core.export import export
from parser_core.models import Group
from parser_core.state import State


def read(path):
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def test_three_files(tmp_path):
    state = State(tmp_path / "папка с пробелом.db", keep_payload=True)
    order = Group([msg("нужен электрик", 1, author_username="ivan",
                       chat_type="public_supergroup"), msg("центр", 2)])
    state.log(order, "sent", "Электрик", json.dumps({"match": True, "confidence": 0.9}))
    state.log(Group([msg("Предлагаем ремонт", 3)]), "ad_pattern", "предлагаем")
    state.log(Group([msg("Жду", 4)]), "pending_ai")
    fixed = state.log(Group([msg("Освежить дом", 5)]), "ai_not_match")
    state.correct(fixed)
    card = state.add_card(order, "[]")
    state.mark(card, "no")
    state.commit()
    export(tmp_path / "папка с пробелом.db", tmp_path / "journal")

    folder = tmp_path / "journal"
    assert sorted(p.name for p in folder.iterdir()) == \
        ["all.jsonl", "dropped.jsonl", "orders.jsonl"]
    orders, dropped = read(folder / "orders.jsonl"), read(folder / "dropped.jsonl")
    assert [r["text"] for r in orders] == ["нужен электрик\nцентр", "Освежить дом"]
    assert [r["result"] for r in dropped] == ["ad_pattern"]
    assert len(read(folder / "all.jsonl")) == 4
    first = orders[0]
    assert first["mark"] == "не заказ" and first["ai"]["confidence"] == 0.9
    assert first["link"] == "https://t.me/c/10/1" and first["author_link"] == "https://t.me/ivan"
    assert [m["text"] for m in first["messages"]] == ["нужен электрик", "центр"]
