import json

from helpers import msg
from parser_core.export_reader import iter_all, iter_export
from parser_core.splicer import Splicer


def write_export(path, chat_id, messages):
    path.write_text(json.dumps({"name": "Чат", "type": "private_supergroup", "id": chat_id,
                                "messages": messages}, ensure_ascii=False), encoding="utf-8")
    return path


def raw(msg_id, date, text="", **extra):
    return {"id": msg_id, "type": "message", "date_unixtime": str(date), "from": "Анна",
            "from_id": "user1", "text": text, **extra}


def test_reads_text_variants_captions_and_service(tmp_path):
    path = write_export(tmp_path / "a.json", 5, [
        {"id": 1, "type": "service", "date_unixtime": "10", "actor": "X", "actor_id": "user9",
         "text": ""},
        raw(2, 20, ["нужен ", {"type": "bold", "text": "электрик"}]),
        raw(3, 30, "подпись под фото", photo="(File not included)"),
        raw(4, 40, "", rich_message={"blocks": [{"type": "p", "text": "первый"},
                                                {"type": "list", "items": [{"text": "второй"}]}]}),
    ])
    service, formatted, caption, rich = iter_export(path)
    assert service.is_service and service.author_id == "user9"
    assert formatted.text == "нужен электрик" and formatted.chat_id == 5
    assert caption.has_media and caption.text == "подпись под фото"
    assert rich.text == "первый\nвторой"


def test_chats_are_merged_by_time(tmp_path):
    a = write_export(tmp_path / "a.json", 1, [raw(1, 10), raw(2, 30)])
    b = write_export(tmp_path / "b.json", 2, [raw(1, 20)])
    assert [m.date for m in iter_all([a, b])] == [10, 20, 30]


def feed(splicer, messages):
    groups = []
    for m in messages:
        groups += splicer.add(m)
    return groups + splicer.flush_all()


def test_glues_one_author_until_silence():
    groups = feed(Splicer(25), [
        msg("нужен ремонт ванной", 1, 0),
        msg("чужое сообщение", 2, 5, author="user2"),
        msg("Лимасол, 5 кв.м", 3, 20),
        msg("бюджет 1500", 4, 40),
        msg("это уже другое", 5, 100),
    ])
    texts = sorted(g.text for g in groups)
    assert "нужен ремонт ванной\nЛимасол, 5 кв.м\nбюджет 1500" in texts
    assert "это уже другое" in texts and len(groups) == 3


def test_same_author_in_another_chat_is_separate():
    assert len(feed(Splicer(25), [msg("a", 1, 0, chat=1), msg("b", 2, 1, chat=2)])) == 2


def test_album_is_one_message():
    groups = feed(Splicer(25), [
        msg("", 1, 0, grouped_id=7, has_media=True),
        msg("подпись", 2, 0, grouped_id=7, has_media=True),
    ])
    assert len(groups) == 1 and groups[0].text == "подпись" and groups[0].msg_ids == [1, 2]


def test_chatty_author_cannot_hold_a_group_forever():
    groups = feed(Splicer(25, max_seconds=60), [msg("x", i, i * 20) for i in range(8)])
    assert len(groups) == 2


def test_flush_due_releases_after_the_quiet_window():
    splicer = Splicer(25)
    assert splicer.add(msg("a", 1, 0)) == []
    assert splicer.flush_due(24) == []
    assert len(splicer.flush_due(25)) == 1
