"""Command line: python -m parser_core <command>."""
import argparse
import asyncio
import collections
import getpass
import sys
import time
from datetime import datetime
from pathlib import Path

from .account import login, set_api, single_instance
from .ai import AI, AIConfigError
from .bot import BotError, BotUnavailable
from .config import Config, Secrets, get_api_key, load_config, save_config, set_api_key
from .export_reader import find_exports
from .measure import measure_ai, measure_free, read_labels
from .paths import OLD_CONFIG, OLD_STATE, default
from .pipeline import REASONS, Pipeline
from .providers import COMPANIES
from .sample import collect, iter_groups, write_sample
from .state import State


LIVE_DB = default("state.db", OLD_STATE)


def make_ai(config: Config) -> AI:
    from .engine import make_ai as with_keys

    secrets = Secrets()
    keys = {name: secrets.get(company.secret) for name, company in COMPANIES.items()}
    keys["anthropic"] = get_api_key()  # it may also come from the environment
    keys = {name: key for name, key in keys.items() if key}
    if not keys:
        sys.exit("Нет ключа нейросети. Выполните: python -m parser_core set-key")
    return with_keys(keys)


def exports(args) -> list[Path]:
    paths = find_exports(args.exports)
    if not paths:
        sys.exit(f"Нет выгрузок в {args.exports}")
    return paths


async def cmd_run(args, config: Config) -> None:
    args.journal.parent.mkdir(parents=True, exist_ok=True)
    args.journal.unlink(missing_ok=True)  # every replay starts from a clean state
    state = State(args.journal)
    ai = make_ai(config) if args.ai else None
    pipeline = Pipeline(config.first_bot, state, ai)
    counts, chats, messages, asked = collections.Counter(), set(), 0, 0
    started = time.monotonic()
    for group in iter_groups(exports(args), config):
        if ai and asked >= args.limit:
            pipeline.ai = None  # the rest stays pending_ai, no more spending
        decision = await pipeline.process(group)
        asked += decision.reason in ("ai_dropped", "sent")
        counts[decision.reason] += 1
        messages += len(group.messages)
        chats.add(group.first.chat_id)
        if sum(counts.values()) % 5000 == 0:
            state.commit()
    state.close()
    total = sum(counts.values())
    print(f"Чатов: {len(chats)}, сообщений: {messages}, после склейки: {total}")
    for reason, number in counts.most_common():
        print(f"  {reason:15} {number:8}  {number / total:6.1%}")
    if ai:
        print(f"Потрачено примерно ${ai.cost():.3f}")
    print(f"Время: {time.monotonic() - started:.0f} с. Журнал: {args.journal}")


def cmd_sample(args, config: Config) -> None:
    if args.out.exists() and not args.force:
        sys.exit(f"{args.out} уже есть (там может быть разметка). Замена: --force")
    since = int(time.time()) - args.since_days * 86400 if args.since_days else 0
    rows = collect(exports(args), config, since=since, seed=args.seed)
    write_sample(rows, args.out)
    counts = collections.Counter(r[0] for r in rows)
    print(f"Записано строк: {len(rows)} в {args.out}")
    for name, number in counts.items():
        print(f"  {name:15} {number}")


async def cmd_measure(args, config: Config) -> None:
    rows = read_labels(args.sample)
    if not rows:
        sys.exit(f"В {args.sample} нет ни одной метки")
    orders = sum(r[2] for r in rows)
    print(f"Размечено: {len(rows)}, из них заказов: {orders}")
    print("\n".join(measure_free(rows, config.first_bot)))
    if args.ai:
        print("\n".join(await measure_ai(rows, config.first_bot, make_ai(config))))


def cmd_journal(args) -> None:
    if not args.journal.exists():
        sys.exit(f"Журнала {args.journal} ещё нет")
    state = State(args.journal)
    for row in reversed(state.recent(args.last)):
        date = datetime.fromtimestamp(row["date"]).strftime("%d.%m %H:%M")
        text = " ".join(row["text"].split())[:70]
        print(f"{date} | {row['chat_title']} | {row['author_name']}\n"
              f"    {REASONS.get(row['reason'], row['reason'])}: {text}")
    state.close()


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="python -m parser_core")
    parser.add_argument("--config", type=Path, default=default("config.json", OLD_CONFIG))
    sub = parser.add_subparsers(dest="command", required=True)

    run = sub.add_parser("run", help="прогнать выгрузки через воронку")
    run.add_argument("--exports", type=Path, default=Path("testdata/exports"))
    run.add_argument("--journal", type=Path, default=Path("testdata/run/journal.db"))
    run.add_argument("--ai", action="store_true", help="включить Haiku и Sonnet (платно)")
    run.add_argument("--limit", type=int, default=50, help="сколько сообщений отдать ИИ")

    sample = sub.add_parser("sample", help="собрать CSV для разметки")
    sample.add_argument("--exports", type=Path, default=Path("testdata/exports"))
    sample.add_argument("--out", type=Path, default=Path("testdata/sample.csv"))
    sample.add_argument("--since-days", type=int, default=365)
    sample.add_argument("--seed", type=int, default=1)
    sample.add_argument("--force", action="store_true")

    measure = sub.add_parser("measure", help="замерить этапы по разметке")
    measure.add_argument("--sample", type=Path, default=Path("testdata/sample.csv"))
    measure.add_argument("--ai", action="store_true", help="включить Haiku и Sonnet (платно)")

    journal = sub.add_parser("journal", help="последние решения воронки простыми словами")
    journal.add_argument("--journal", type=Path, default=LIVE_DB,
                         help="для прогона выгрузок: testdata/run/journal.db")
    journal.add_argument("--last", type=int, default=30)

    sub.add_parser("set-api", help="сохранить api_id и api_hash")
    sub.add_parser("login", help="войти в читающий аккаунт по QR-коду")

    sub.add_parser("set-key", help="сохранить ключ Anthropic в системном хранилище")
    sub.add_parser("init-config", help="создать config.json с настройками по умолчанию")

    args = parser.parse_args(argv)
    if args.command == "set-key":
        set_api_key(getpass.getpass("Ключ Anthropic (ввод не виден): ").strip())
        print("Ключ сохранён.")
        return
    if args.command == "set-api":
        try:
            set_api(args.config)
        except ValueError as e:
            sys.exit(str(e))
        except KeyboardInterrupt:
            sys.exit("\nОтменено.")
        return
    if args.command == "init-config":
        if args.config.exists():
            sys.exit(f"{args.config} уже есть")
        save_config(Config(), args.config)
        print(f"Создан {args.config}")
        return
    if args.command == "journal":
        cmd_journal(args)
        return
    config = load_config(args.config)
    try:
        if args.command == "run":
            asyncio.run(cmd_run(args, config))
        elif args.command == "login":
            with single_instance():
                asyncio.run(login(config))
        elif args.command == "sample":
            cmd_sample(args, config)
        else:
            asyncio.run(cmd_measure(args, config))
    except (AIConfigError, BotError, BotUnavailable, ValueError) as e:
        sys.exit(str(e))
    except KeyboardInterrupt:
        sys.exit(0)


if __name__ == "__main__":
    main()
