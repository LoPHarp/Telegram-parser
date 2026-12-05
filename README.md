# Telegram-parser

Читает выбранные Telegram-чаты и присылает в бот сообщения, похожие на заказы.

## Установка

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
```

## Команды

| Команда | Что делает |
|---|---|
| `.venv/bin/python -m app` | окно программы |
| `.venv/bin/python -m app.demo` | то же окно с выдуманными данными, ни к чему не подключается |
| `.venv/bin/python -m parser_core listen` | то же без окна, в терминале |
| `.venv/bin/python -m parser_core journal` | последние решения фильтров |
| `.venv/bin/python -m pytest` | тесты |
