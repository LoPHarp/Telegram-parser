<div align="center">

**English** · [Русский](README.ru.md) · [Українська](README.uk.md) · [Ελληνικά](README.el.md)

<img src="media/logo.png" width="88" alt="">

# Telegram parser

**Reads your Telegram chats, finds the leads in them and sends each one to your bot as a card.**

![Python](https://img.shields.io/badge/Python-3.13-b8864f?style=flat-square&labelColor=18181a)
![PySide6](https://img.shields.io/badge/PySide6-Qt_6-b8864f?style=flat-square&labelColor=18181a)
![Telethon](https://img.shields.io/badge/Telethon-1.40+-b8864f?style=flat-square&labelColor=18181a)
![SQLite](https://img.shields.io/badge/SQLite-b8864f?style=flat-square&labelColor=18181a)
![Windows | Linux](https://img.shields.io/badge/Windows_|_Linux-b8864f?style=flat-square&labelColor=18181a)

<img src="media/en/demo.webp" width="100%" alt="A Telegram chat on the left, the program’s journal with the same messages on the right">

[Full quality video](media/en/demo.mp4) · the chats, names and leads in the video and pictures are made up

**[Full guide](GUIDE.md)** · give it to any AI assistant and it will explain everything

</div>

## Why

Chats about building and renovation get hundreds of messages a day, and only a few of them are real leads. While you scroll, somebody else has already taken the job. The program reads the chats for you and sends only what suits you, a couple of seconds after the message appears.

## What’s new

Compared with version 1.0:

| Before | Now |
|---|---|
| Claude models only | **Six companies to choose from**: Claude, OpenAI, Gemini, DeepSeek, Grok and OpenRouter. Each block has its own model, and new models appear in the list by themselves |
| Spending was one sum for the month | A **Statistics** page: a chart by the hour, spending by model, the price of one lead and advice on caching |
| The author edited or deleted the message, the card stayed old | The card **updates itself**, a deleted message gets a mark |
| The program waited in case the author would write more | The lead arrives **at once**, and follow-up messages are added to the same card |
| The window spoke Russian only | **Four languages**: English, Russian, Ukrainian and Greek, switched at the top of the window |
| A still window | A **living main screen**: messages fly into their flows, a lead lights its card up. It can be switched off |

There is also a [full guide](GUIDE.md) now. Old settings move over by themselves.

## How it works

```mermaid
flowchart LR
    A[A message in a chat] --> B[Filters<br>free]
    B --> C[Fast model<br>is this person looking<br>for a contractor?]
    C --> D[Smart model<br>does the lead suit us?]
    D --> E[A card<br>in your bot]
    B -.-> J[(Journal)]
    C -.-> J
    D -.-> J
```

Adverts, repeats and empty messages are dropped for free. A cheap model removes the small talk, and only what is left goes to a more expensive one. Every decision stays in the journal with its reason.

## What it can do

- **Flows.** Any number of sets of “chats, rules, bot”. They work at the same time and independently.
- **A chain of AI blocks.** Add blocks and change their order in the window: each has its own model, task and conditions.
- **Models of different companies.** A cheap Haiku can drop the small talk while GPT or Gemini reads the rest. The list shows what 1000 messages cost, and “Try the model” shows its answer to an example.
- **Living cards.** The author adds to the message or edits it, and the card is updated. They delete it, and the card gets a mark.
- **Learning from mistakes.** A card has “Not a lead” and “Advert” buttons, and the journal has “This was a lead”.
- **Missed messages.** Was the computer off? The program goes through what arrived without it.
- **Spending under control.** You see how much was spent by hour and by model, and what one lead cost.

## What it looks like

**Journal: every message and the reason for the decision**

<img src="media/en/journal.png" width="100%" alt="Journal: every message and the reason for the decision">

**Statistics: calls and money by the hour**

<img src="media/en/stats.png" width="100%" alt="Statistics: calls and money by the hour">

<table>
<tr>
<td width="50%"><b>Choosing a model</b><br><img src="media/en/models.png" alt="Choosing a model"></td>
<td width="50%"><b>Trying it on an example</b><br><img src="media/en/try.png" alt="Trying it on an example"></td>
</tr>
<tr>
<td width="50%"><b>AI blocks</b><br><img src="media/en/blocks.png" alt="AI blocks"></td>
<td width="50%"><b>Lead card</b><br><img src="media/en/card.png" alt="Lead card"></td>
</tr>
<tr>
<td><b>Filters</b><br><img src="media/en/filters.png" alt="Filters"></td>
<td><b>Flows</b><br><img src="media/en/home.png" alt="Flows"></td>
</tr>
</table>

## Try it without any setup

A window with made-up data. It connects to nothing and spends nothing.

```bash
git clone https://github.com/LoPHarp/Telegram-parser.git
cd Telegram-parser
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python -m app.demo
```

On Windows write `.venv\Scripts\` instead of `.venv/bin/`.

## Run it for real

```bash
.venv/bin/python -m app
```

The first start opens a wizard that takes you through the steps. You will need:

1. `api_id` and `api_hash` from [my.telegram.org](https://my.telegram.org);
2. to log in to Telegram with a QR code;
3. a key of one AI company: [Claude](https://platform.claude.com), [OpenAI](https://platform.openai.com/api-keys), [Gemini](https://aistudio.google.com/apikey), [DeepSeek](https://platform.deepseek.com/api_keys), [Grok](https://console.x.ai) or [OpenRouter](https://openrouter.ai/settings/keys), checking messages is paid;
4. a bot token from [@BotFather](https://t.me/BotFather).

Step by step and in plain words: **[full guide](GUIDE.md)**. You can give the whole file to ChatGPT, Claude or another AI, and it will walk you through.

## Privacy

- The account that reads the chats only reads: the program writes nothing on its behalf. Cards are sent by the bot.
- The Telegram login, the keys and the tokens are kept in the system’s password storage; the journal and settings stay on your computer.
- The companies whose models you chose receive only the text of messages that passed the free filters, and whatever data you put in the task yourself.

## Inside the code

| Folder | What is in it |
|---|---|
| `parser_core/` | reading chats, filters, the chain of AI blocks, cards, the database |
| `parser_core/locales/` | the interface in four languages |
| `app/` | the window, on PySide6 |
| `tests/` | automatic tests, without the network or a real AI |
| `packaging/` | building the Windows installer |

```bash
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/python -m pytest
```
