import csv

import pytest

from parser_core.__main__ import main
from parser_core.config import BotConfig as Config
from parser_core.measure import measure_free, read_labels
from test_reading import raw, write_export

TEXTS = ["нужен электрик в центре", "Предлагаем ремонт под ключ", "доброе утро всем!",
         "ищу кого-то посидеть с котом", "ок", "=нужен ремонт крыши"]


@pytest.fixture
def exports(tmp_path):
    folder = tmp_path / "exports"
    folder.mkdir()
    write_export(folder / "a.json", 1,
                 [raw(i, i * 1000, t, from_id=f"user{i}") for i, t in enumerate(TEXTS, 1)])
    return folder


def label(path, labels, delimiter=","):
    with open(path, encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    for row in rows:
        row["метка"] = labels(row["текст"])
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=rows[0], delimiter=delimiter)
        writer.writeheader()
        writer.writerows(rows)


@pytest.mark.parametrize("delimiter", [",", ";"])
def test_sample_label_measure(tmp_path, exports, delimiter):
    out = tmp_path / "sample.csv"
    main(["--config", str(tmp_path / "none.json"), "sample", "--exports", str(exports),
          "--out", str(out), "--since-days", "0"])
    label(out, lambda t: "Заказ" if "нужен" in t.lower() else "не заказ", delimiter)
    rows = read_labels(out)
    assert len(rows) == len(TEXTS)
    assert "=нужен ремонт крыши" in [r[1] for r in rows]  # formula guard removed
    total = measure_free(rows, Config())[-1]
    assert "потеряно заказов 0 из 2" in total


def test_sample_does_not_overwrite_labels(tmp_path, exports):
    out = tmp_path / "sample.csv"
    out.write_text("разметка", encoding="utf-8")
    with pytest.raises(SystemExit):
        main(["sample", "--exports", str(exports), "--out", str(out)])
    assert out.read_text(encoding="utf-8") == "разметка"


def test_unknown_label_is_reported(tmp_path):
    out = tmp_path / "s.csv"
    out.write_text("id,метка,текст\n1,может быть,x\n", encoding="utf-8")
    with pytest.raises(ValueError, match="может быть"):
        read_labels(out)


def test_run_command(tmp_path, exports, capsys):
    main(["--config", str(tmp_path / "none.json"), "run", "--exports", str(exports),
          "--journal", str(tmp_path / "j.db")])
    printed = capsys.readouterr().out
    assert "сообщений: 6" in printed and "pending_ai" in printed
