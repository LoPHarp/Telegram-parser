# Telegram-parser

Ищет в Telegram-чатах заказы для строительной бригады. Договорённости и план: [CLAUDE.md](CLAUDE.md).

Сейчас готов этап 1: воронка фильтров на выгрузках чатов, без Telegram и интерфейса.

## Установка

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
```

## Команды

| Команда | Что делает |
|---|---|
| `.venv/bin/python -m parser_core run` | прогоняет `testdata/exports/` через бесплатные фильтры, пишет журнал в `testdata/run/journal.db` |
| `.venv/bin/python -m parser_core sample` | собирает `testdata/sample.csv` для разметки |
| `.venv/bin/python -m parser_core measure` | замеряет фильтры по разметке |
| `.venv/bin/python -m parser_core set-key` | сохраняет ключ Anthropic в системном хранилище |
| `.venv/bin/python -m parser_core measure --ai` | замеряет ещё Haiku и Sonnet (платно) |
| `.venv/bin/python -m parser_core init-config` | создаёт `config.json`, где меняются списки слов, пороги и описание бригады |
| `.venv/bin/python -m parser_core set-bot` | сохраняет токен бота и выбирает, в какой чат слать карточки |
| `.venv/bin/python -m parser_core bot-test` | присылает две проверочные карточки и принимает нажатия кнопок |
| `.venv/bin/python -m parser_core set-api` | сохраняет `api_id` и `api_hash` с my.telegram.org |
| `.venv/bin/python -m parser_core login` | вход в читающий аккаунт по QR-коду |
| `.venv/bin/python -m parser_core chats` | выбор чатов, которые слушать |
| `.venv/bin/python -m parser_core listen` | слушает чаты, догоняет пропущенное, шлёт заказы боту |
| `.venv/bin/python -m parser_core journal` | показывает последние решения воронки простыми словами |
| `.venv/bin/python -m pytest` | тесты |

## Разметка

В колонке «метка» ставится `1` (заказ) или `0` (не заказ). Пустые строки не считаются.
