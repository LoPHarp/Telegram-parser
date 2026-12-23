**English** · [Русский](GUIDE.ru.md) · [Українська](GUIDE.uk.md) · [Ελληνικά](GUIDE.el.md)

# Telegram parser: the full guide

Everything is described here: what the program does, how to install it, what each button means and what to do when something does not work. You do not have to read it all.

What changed in the latest update is written [on the main page](README.md#whats-new).

## Don’t feel like reading? Give this file to an AI

1. Download the file: open [GUIDE.md](https://github.com/LoPHarp/Telegram-parser/blob/main/GUIDE.md) on GitHub and press the download button above the text on the right.
2. Attach it to a chat with any AI assistant: ChatGPT, Claude, Gemini or another one.
3. Paste this text and add your question:

```text
I have attached the guide to a program called “Telegram parser”. Help me with it.
Explain in plain words and go one step at a time: give a step, wait for my answer, give the next one.
Rely on the guide. If the answer is not in it, say so, do not invent buttons or settings.
My system: (Windows or Linux).
My question: 
```

> [!WARNING]
> Never paste your `api_hash`, AI key, bot token, password or login QR code into a chat with an AI. They are not needed to help you. Cover them on screenshots too.

**Questions you can ask:** “Take me through the installation from scratch”, “Write a description of my work for the ‘Does the lead suit us’ block”, “No leads arrive, help me find out why”, “How do I spend less on AI?”

<details>
<summary><b>Notes for the AI assistant</b></summary>

- First find out the operating system and the step the person is stuck on. Give one step at a time and check the result.
- Take the names of buttons and sections from this file word for word. The interface is in English, Russian, Ukrainian or Greek; the guide exists in the same four languages. If the person’s window is in another language, ask them to switch it at the top of the window or use the guide in that language.
- Do not ask for `api_hash`, an AI key, a bot token, a password, a QR code or the `config.json` file. If the person has sent a secret anyway, advise them to replace it: the key on its company’s site, the token through @BotFather.
- Do not advise deleting the data folder before a copy of it has been made: it holds the journal and the settings.
- If no leads arrive, go through [No leads arrive](#no-leads-arrive) from top to bottom.
- Before you suggest anything that costs money (an expensive model, checking changed messages again, checking past days), warn about the cost.
- Do not claim anything that is not in the file. The code is open and can be checked.

</details>

## Contents

- [The program in short](#the-program-in-short)
- [Glossary](#glossary)
- [What you will need](#what-you-will-need)
- [Installation](#installation)
- [First start](#first-start)
- [The main window](#the-main-window)
- [A flow: six sections](#a-flow-six-sections)
- [How to teach the program to choose better](#how-to-teach-the-program-to-choose-better)
- [What it costs](#what-it-costs)
- [General settings](#general-settings)
- [No leads arrive](#no-leads-arrive)
- [Error messages](#error-messages)
- [Common questions](#common-questions)
- [Where the data is kept](#where-the-data-is-kept)
- [Updating, moving and removing](#updating-moving-and-removing)
- [For developers](#for-developers)

## The program in short

The program runs on your computer and reads the Telegram chats you are a member of. From the stream of messages it picks the ones where somebody is looking for a contractor, and sends them to you as a card through your own bot.

The path of every message:

1. **Filters, free.** They remove bots, short messages, repeats and adverts.
2. **A fast AI, cheap.** It answers one question: is this person looking for a contractor?
3. **A smart AI, more expensive.** It decides whether the lead suits you and writes a title.
4. **A card.** It arrives in Telegram with the text, the author, the chat and links.

Everything that was dropped stays in the journal with the reason. Nothing disappears silently.

By default the program is set up for renovation and building work, but the tasks for the AI can be rewritten for any service.

**What the program does not do:** it does not write to people on your behalf, does not join chats, does not mark messages as read.

## Glossary

| Word | What it is |
|---|---|
| **Flow** | A set of settings: which chats to listen to, how to choose, where to send. You can have any number of flows |
| **Card** | A message from the bot with a lead it has found |
| **Lead** | A message from a person who needs a job done |
| **Bot** | Your own bot in Telegram. It only delivers the cards |
| **Reading account** | The ordinary Telegram account you signed in to the program with. The program sees only its chats |
| **Block** | One question to one AI model. Blocks go one after another in a chain |
| **Mark** | A place in the task that gets filled in, for example `{{text}}`. The program puts the text of the message there |
| **Journal** | A list of all the messages read and the decisions made |
| **Bot token** | A long code from @BotFather, the password to the bot |
| **AI tokens** | Small pieces of text you pay for. They have nothing to do with the bot token |
| **Cache** | Remembering the identical start of a request, so you do not pay for it in full every time |

## What you will need

| What | Where to get it | Cost |
|---|---|---|
| A computer with Windows 10/11 or Linux | | |
| Python 3.13 | [python.org](https://www.python.org/downloads/) | free |
| A Telegram account that is a member of the chats you need | | free |
| `api_id` and `api_hash` | [my.telegram.org](https://my.telegram.org) | free |
| A Telegram bot | [@BotFather](https://t.me/BotFather) | free |
| An AI key and money on the account | one company of your choice: [Claude](https://platform.claude.com), [OpenAI](https://platform.openai.com/api-keys), [Gemini](https://aistudio.google.com/apikey), [DeepSeek](https://platform.deepseek.com/api_keys), [Grok](https://console.x.ai), [OpenRouter](https://openrouter.ai/settings/keys) | paid, by use |

For leads to arrive all the time, the computer must be on and connected to the internet.

> [!NOTE]
> The program signs in to Telegram as one more device. Telegram may restrict an account if it decides the account is being used against the rules. The program only reads and pauses between requests, but nobody can give you a guarantee. If this worries you, use a separate account.

## Installation

You can simply have a look first: the command with `app.demo` opens a window with made-up data. There is nothing to set up and no money is spent.

### Windows

1. Install Python from [python.org](https://www.python.org/downloads/). In the first window of the installer tick **Add python.exe to PATH**.
2. On the [project page](https://github.com/LoPHarp/Telegram-parser) press **Code → Download ZIP** and unpack the archive, for example into Documents.
3. Open the unpacked folder, click the address bar, type `cmd` and press Enter. A black window opens.
4. Run these one by one:

```bat
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
.venv\Scripts\python -m app.demo
```

5. Do you like it? Close the demo and start the real program:

```bat
.venv\Scripts\python -m app
```

### Linux

```bash
git clone https://github.com/LoPHarp/Telegram-parser.git
cd Telegram-parser
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python -m app.demo   # look at it with made-up data
.venv/bin/python -m app        # run it for real
```

If `.venv` is not created on Ubuntu or Debian, install the `python3-venv` package. Passwords are kept in the system keyring: GNOME Keyring or KWallet. Ordinary desktops already have one.

### Starting it next time

Installation is needed only once. After that open the same folder and run just the last command, `python -m app` from `.venv`.

## First start

A wizard opens. If you close it halfway, next time it goes on from the unfinished step. On the first screen you can choose the language: the button is in the top right corner.

### Step 1. Telegram access data

1. Press **Open my.telegram.org** and sign in with your phone number. The code comes to Telegram itself, not by SMS.
2. Open **API development tools**. If you are asked to create an application, any name will do.
3. Copy `api_id` (a number) and `api_hash` (32 letters and digits) into the program.

This is not the password to your account, but nobody needs to see it.

### Step 2. Signing in to Telegram

1. On your phone: **Settings → Devices → Link Desktop Device**.
2. Point the camera at the code in the window. The code refreshes by itself.
3. If the account has a cloud password, the program will ask for it.

A new device appears in Telegram’s list of devices. From that list you can disconnect the program at any time.

### Step 3. AI key

1. Choose the company whose models will read the messages. If you don’t know which one to take, leave Claude: the program has been tested with it.
2. Press the button that opens its website, sign up and add money to the account. The minimum amount is enough to begin with.
3. Create a key, copy the whole of it and paste it into the program. The site shows a key only once.
4. Press **Check and save**.

Subscriptions to the Claude and ChatGPT chats do not work here: access for programs (API) is paid separately. Keys of other companies can be added later in **General settings → AI keys**.

### Step 4. The first flow

Think of a name, for example “Leads”. You can change it later.

### Step 5. Where to send leads

1. Open [@BotFather](https://t.me/BotFather), send `/newbot`, think of a name and an address that ends in `bot`.
2. Copy the token from the answer and paste it into the program.
3. Open your bot and press **Start**.
4. The program sees the message and asks whether to send leads there. Press **Yes, send here**.

**To let the whole team see the leads**, add the bot to a group and write there `@your_bot_name hello`. If the group has topics, write in the right one: the cards will arrive in that topic.

### Step 6. Where to look for leads

Turn on the chats you need. There is a search. The list holds only the groups and channels the account is a member of. Joined a new chat? Press **Refresh the list**.

### Done

What is left is to decide whether to start the program with Windows and whether the computer may fall asleep. Press **Start working**.

> [!IMPORTANT]
> Now describe the work you take: **the flow → AI blocks → “Does the lead suit us”**. Until there is a description, the program sends every message where somebody is looking for a contractor. How to write it is [shown below](#how-to-teach-the-program-to-choose-better).

**The history of a chat is not read when you connect it**: the program begins with new messages. To look at past days, use [checking again](#settings).

## The main window

**At the top right** there are the language, the **Statistics** button, the state of the connection and the cog wheel of the general settings.

**The language** (EN, RU, UK or EL) is switched at once, without a restart. The window, the cards in Telegram and the reasons in the journal are shown in the chosen language. The tasks of the AI blocks and the names of the flows stay as you wrote them.

| State | What it means |
|---|---|
| Connected | Everything works |
| No flow is running | All flows are off or not set up yet |
| Connecting to Telegram… | Wait a few seconds |
| No connection to Telegram | Check the internet, the program will try again by itself |
| Telegram sign-in lost: sign in again | Press the words and sign in again |
| Setup is not finished | Press the words, the wizard opens |

**The cards of the flows** show how many leads were sent, how many chats are connected and how many messages were processed. The switch turns a flow on and off. A flow that is off receives no messages and spends no money.

**The background is alive.** When a message arrives, it flies into its flow. A lead is bronze: the card lights up and its counter goes up. While the window is minimised or behind other windows, nothing is drawn. You can turn it off: **cog wheel → Computer → Animations**.

**The cross does not close the program** if your system has icons near the clock: the window hides there and the work goes on. To quit, right-click the icon and choose **Quit**.

## A flow: six sections

Click the card of a flow, and a menu appears on the left.

### Chats

The chats and channels the flow listens to. In a group with topics you can choose separate topics. If none is chosen, all of them are read.

### Filters

Free checks before the AI. The more they drop, the less you spend.

| Filter | What it does | By default |
|---|---|---|
| Messages from bots | Skips what bots write | on |
| Short messages | Drops texts shorter than the limit | on, 10 characters |
| Duplicates | Sends the same text from different chats once a day | on |
| Advert | Drops “we offer”, “discounts”, three or more links, two or more phone numbers | on |
| Words → Look for | Checks only messages with words from the list | **off** |
| Words → Ignore | Drops messages with words from the list at once | the list is empty |

You can write part of a word: “clean” finds both “cleaner” and “cleaning”. In the “Ignore” list words of up to three letters are matched only as whole words, so that “car” does not drop “carpenter”.

The **Look for** filter is off on purpose. It saves a lot, but people word their requests in every possible way, and any word that is not on the list means a lost lead. The built-in list holds Russian, Ukrainian and English words.

### AI blocks

A chain of blocks. A message goes from top to bottom, and each block can stop it. If it has passed them all, a card arrives.

A new flow has two blocks:

| Block | Model | Question |
|---|---|---|
| Looking for a contractor? | Haiku 5.5, fast and cheap | Is the person looking for somebody to do a job? |
| Does the lead suit us | Sonnet 5.6, smarter and more expensive | Does it suit us? It also writes the title, the kind of work, the area, the budget |

This is with a Claude key. If the first key you added is another company’s, a new flow takes two of its models: a cheap one and a smart one.

What a block has inside:

- **Name.** Just for you, it is shown in the journal.
- **AI model.** Click it to open the list of models with prices. Models of different companies can be combined in one flow: for example, Haiku in the first block and GPT or Gemini in the second. If it says “Needs a key”, add that company’s key first. New models appear in the list by themselves, you do not have to update the program for that.
- **Try the model.** The button at the bottom right. It asks the model a real question with an example and shows the answer, the time and the price. It costs as much as one message, usually less than a cent.
- **Cache.** Only Claude models have this setting. Saves on the identical start of a request. You can leave it on automatic.
- **Task for the AI.** Ordinary text with marks. On the right you see exactly what the AI will receive.
- **The answer by fields.** The AI fills in fields, for example “lead: yes”, “confidence: 0.8”. Without them the block drops nothing.
- **Let through only if.** Conditions on the fields. All of them must be met.

Marks of the message: `{{text}}`, `{{author}}`, `{{author username}}`, `{{chat}}`, `{{time}}`, `{{message link}}`, `{{author link}}`, `{{has photo}}`, `{{marked examples}}`. Answers of the earlier blocks: `{{answer of block 1}}` or one field, `{{block 2: budget}}`. Marks work in any of the four languages.

Only what is put into the task goes to the AI. If there is no `{{author}}` mark, the author’s name is not sent anywhere.

The order of the blocks is changed with the arrows. Keep the cheap block first, then the expensive one looks only at what is left.

### Card

What the message from the bot looks like. There is an example on the right.

- **Photos, GIFs, files.** Up to five photos. Files of up to 20 MB. Videos are not downloaded, open them by the link.
- **The “Not a lead” and “Advert” buttons.** The program learns from them.
- **The text of the card.** You can move and delete the marks. Text between `**` becomes bold. A line for which nothing was found disappears by itself.

### Journal

All the messages of the flow: leads and dropped ones, with the reason.

- **Show in full** unfolds a message.
- **This was a lead** sends the card and remembers the example. Press it when the program was wrong.
- **Journal files** opens the folder with files that hold the same thing.

| Reason | What it means |
|---|---|
| Service message or a bot | A bot wrote it, it is your own message or a service notice |
| No text | Only a picture, a video or a voice message |
| Too short | Shorter than the limit in the filters |
| Seen before | A repeat within the last day |
| Author is on the blacklist | Somebody pressed “Advert” under their message before |
| Ignored because of a word | Your “Ignore” list worked |
| Looks like an advert | Phrases of a contractor, many links or phone numbers |
| No words about renovation or building | The “Look for” filter is on, and no word was found |
| Dropped by a block | The AI decided it does not suit you. You can see which condition was not met |
| Waiting to be checked | The AI is not available now, the program will try again by itself |
| Could not be checked in time | The AI was unavailable for too long, the lead is out of date |

### Settings

- **Where to send leads.** Connect another bot, choose another chat or take the bot of another flow.
- **Check missed messages.** When the computer is turned on, the program checks what arrived without it. By default the last 24 hours, up to 168.
- **Follow edits and deletions.** The author edited the lead, and the card was updated. They deleted it, and the card got a red mark.
- **Check changed messages again.** Off: every message is checked once, edits reach the card for free. On: the AI is asked again after each edit, and **it costs money every time**.
- **Treat follow-ups as part of the message for.** People often write one request in several messages. Everything the author sends within 5 minutes, but no more than 5 messages, goes into one card. If there was more, it ends with “…”. Both numbers can be changed.
- **Check messages again.** Runs past days, from 1 to 14, through this flow. First the program shows how many messages it found and what it will cost, and starts only after you press **Check**. What has already been sent is not repeated.
- **Delete flow.** The journal stays in the files, the bot itself is not deleted from Telegram.

## How to teach the program to choose better

### 1. Describe your work

Open **AI blocks → “Does the lead suit us”** and replace the text in brackets under the line about who you are and what you take. Write as if to a person:

```text
We are a crew of four, working in Warsaw and up to 50 km around it.
We take turnkey projects: renovation, restoration, building houses, finishing flats and offices.
We do not take: small one-hour repairs, cleaning, removals, appliance repair.
Requests only for materials or machine hire do not suit us.
```

The clearer you say what you **do not take**, the fewer useless cards you get.

### 2. Mark the mistakes

- **Not a lead** under a card: the example is remembered.
- **Advert**: the example is remembered, and the author goes on the blacklist for all flows.
- **This was a lead** in the journal: the program sends the card and remembers the example.

The last 20 marks of the flow are put into the task in place of `{{marked examples}}`. If you delete this mark, your corrections stop affecting the choice.

### 3. Adjust the threshold

The second block lets a lead through if the confidence is at least 0.5. Too much rubbish? Raise it to 0.6 or 0.7. Afraid to miss something? Lower it to 0.3.

### If you are not in construction

1. In the **“Does the lead suit us”** block describe your business. Adjust the fields too: “size”, for example, is made for building work.
2. The **“Looking for a contractor?”** block can usually be left alone, it asks about any job or service.
3. If you want to turn on the **Look for** filter, replace the list of words: it is about renovation.

You can ask an AI for a ready-made task: attach this file and tell it what you do.

## What it costs

The program is free. Only the companies whose models check the messages take money. It is taken from your account on that company’s site.

You choose the model. Here are the prices of some of them in December 2026, in dollars per million tokens:

| Model | Input | Output | Cache reads |
|---|---|---|---|
| Haiku 5.5 (Claude) | 0.10 | 0.50 | 0.01 |
| Sonnet 5.6 (Claude) | 2.00 | 10.00 | 0.10 |
| Opus 5.6 (Claude) | 4.00 | 20.00 | 0.20 |
| GPT-6 Luna (OpenAI) | 0.10 | 0.50 | 0.01 |
| GPT-6.1 Terra (OpenAI) | 1.00 | 5.00 | 0.05 |
| Gemini 3.5 Flash Lite | 0.30 | 2.50 | 0.03 |
| DeepSeek Flash | 0.15 | 0.60 | 0.003 |
| Grok 4.3 | 1.25 | 2.50 | 0.20 |

The list of models shows roughly what 1000 messages cost with your own task. When you open the list, the program gets fresh models and prices from the companies by itself, at most once a day. If a company has changed a price and the program does not know it yet, correct it in **General settings → AI prices**. These numbers do not affect what you are actually charged.

DeepSeek costs twice as much at peak hours on weekdays, and the program counts that. Gemini has a free plan, but on it Google may use the messages to improve its products, and people may read them.

**Where to see the spending.** The **Statistics** button: how much was spent, what one lead cost, a chart by the hour and spending by model. Click a day to see it by the hour, and an hour to see it by the minute. The exact sum is always on the company’s site.

**How to spend less:**

1. Do not turn off the free filters.
2. Keep the cheapest model in the first block, for example Haiku: it removes most of the messages for pennies.
3. For the second block compare the prices in the list and try the model with the example. The most expensive models are usually not needed here.
4. Do not turn on checking changed messages again.
5. Turn off the chats that bring no leads.
6. Look at **Statistics → Is a cache worth it?** The program works out from your calls what pays off.
7. Set a spending limit on the company’s site.

## General settings

They open with the cog wheel and apply to all flows.

| Section | What is inside |
|---|---|
| Telegram account | Which account reads the chats, the “Sign in again” button |
| AI keys | The companies’ keys: add, replace, remove |
| AI prices | Prices for counting the spending |
| Blacklist | People whose messages you do not need. You can bring them back from here |
| Computer | Starting with Windows (only in the installed program), not letting the computer sleep and animations |

## No leads arrive

Go from top to bottom:

1. **What does it say at the top right?** It should be “Connected”. If not, see the [table of states](#the-main-window).
2. **Is the flow on?** Its card should say “Working”. A yellow line says what is missing: “Bot not connected” or “No chats selected”.
3. **Do messages arrive at all?** Open the **Journal**.
   - Empty: check the **Chats** section and whether anybody is writing in those chats now.
   - Many dropped by a block: read the reasons and make the description of your work more precise.
   - Many “No words about renovation or building”: turn off the **Look for** filter.
   - Many “Waiting to be checked”: a problem with the key or the money on the company’s account.
   - There are leads, but nothing in Telegram: check that the bot is not blocked and has not been removed from the group.
4. **Test it live.** Ask a friend to write from another account in a connected chat: “Looking for a crew for a turnkey flat renovation, 85 sq m”. The program skips your own messages from the reading account.
5. **Restart the program** with the icon near the clock: **Quit**, then start it again.

## Error messages

| Text | What to do |
|---|---|
| Your … balance has run out | Add money at that company. Leads will wait, unless more time has passed than is set in “Check missed messages” |
| The … key does not work | Create a new key and replace it in the general settings |
| The model does not follow the answer form | The model cannot cope with the task. Choose another one in the block, the messages will wait |
| … does not work in your country | Choose another company’s model in the block |
| The computer did not accept the request to stay awake | Turn sleep off in the computer’s power settings |
| Checking messages is temporarily unavailable | Nothing, the program will try again by itself |
| Another running program is already using this bot | One token works in one place only. Close the second copy or create another bot |
| The bot could not send a lead | Put the bot back in the group or unblock it, then connect it again in the settings of the flow |
| The token does not work | Copy the whole token from @BotFather |
| Telegram did not accept api_id and api_hash | Check that the values are not mixed up and are copied in full |
| The chosen chats are no longer in the account | The account left the chats or was removed. Choose others |
| The program is already running in a terminal | Close the copy that runs in the terminal |
| No connection to Telegram | Check the internet. If Telegram is blocked in your network, you need a VPN for the whole computer |

**Errors during installation**

| Text | What to do |
|---|---|
| `python` is not recognized as an internal or external command | Reinstall Python with **Add python.exe to PATH** ticked and open a new black window |
| `No module named app` | You are in the wrong folder. You need the one with `requirements.txt` |
| `No module named PySide6` or another name | The `pip install` step was skipped, or the program was not started from `.venv` |

If nothing helped, there is a file called `app.log` with technical errors in the [data folder](#where-the-data-is-kept). Look through it before sending it to anybody: it may contain names of chats.

## Common questions

**Will people see that a program reads their messages?** No. It writes nothing and does not mark anything as read.

**Can I read a chat I am not a member of?** No, only the ones your account can see.

**Does it work when the computer is off?** No. But when it is turned on, the program goes through what it missed.

**Can I run it on two computers at once?** Only with a separate Telegram login and a separate bot on each. You cannot copy a finished login to a second computer: Telegram will reset it.

**Can leads be sent to several people?** Yes, add the bot to a shared group. Or make several flows with different recipients.

**Why does a card have no link to message the person?** The author has no username (@name). Open the message in the chat and write from there.

**Why is there no link to the message?** Ordinary small Telegram groups give no links to messages.

**The author edited a message, but it is still dropped. Why?** Checking again is off, so as not to spend money. You can turn it on in the settings of the flow.

**What languages can people write in?** The AI understands many languages. The built-in lists of words are made for Russian, Ukrainian and English.

**I switched the language, but the tasks of the blocks did not change. Why?** They are your texts, and the program does not touch them. A new flow gets its blocks in the language chosen at that moment.

**Can I do without Claude?** Yes. Add a key of OpenAI, Gemini, DeepSeek, Grok or OpenRouter and choose their models in the blocks. You can mix them too.

**A new model has come out. Do I have to update the program?** No. Press **Refresh the list** where you choose the model, and it will appear.

**Does it work on a Mac?** Not tested. The program is made for Windows and Linux.

**Is it legal?** The program reads what your account can see anyway. Following the rules of the chat, Telegram’s terms and the personal data laws of your country is up to you.

## Where the data is kept

| System | Folder |
|---|---|
| Windows | `%APPDATA%\TelegramParser` |
| Linux | `~/.local/share/TelegramParser` |

| File | What is in it |
|---|---|
| `config.json` | Settings and flows. **It holds `api_id` and `api_hash`, never send it to anybody** |
| `state.db` | The journal, your marks, the statistics, the blacklist |
| `journal/` | The journal as files: `orders.jsonl`, `dropped.jsonl`, `all.jsonl` |
| `app.log` | Technical errors |

The Telegram login, the AI keys and the bot tokens are kept separately, in the system’s password storage: Credential Manager on Windows, the keyring on Linux.

**What leaves the computer:** the texts of messages that passed the free filters go, together with your task, to the companies whose models are chosen in the blocks. Cards go to Telegram. Nothing goes anywhere else.

## Updating, moving and removing

**To update the old program that had one bot.** Make a copy of the data folder, close the old program and start the new one: it takes the same settings, journal and Telegram login, and the old bot becomes the first flow. Do not run the old and the new one at the same time.

**To update.** Quit the program. Download the new version into a new folder or run `git pull`, then run `pip install -r requirements.txt` again. The settings are safe, they are kept separately.

**To make a copy.** Quit the program and copy the data folder. It holds messages and your `api_hash`, so keep it somewhere safe.

**To move to another computer.** Copy the data folder there and start the program. The Telegram login and the AI keys are not moved, the wizard will ask for them again. Connect the bots again in the settings of each flow. Close the program on the old computer.

**To remove.** Delete the program’s folder and the data folder. In Telegram open **Settings → Devices** and end the program’s session. Delete the keys on the companies’ sites. The bot can be deleted at @BotFather with `/deletebot`.

## For developers

| Folder | What is in it |
|---|---|
| `parser_core/engine.py` | Everything the window needs: starting, flows, settings |
| `parser_core/live.py` | Reading chats, missed messages, edits and deletions |
| `parser_core/pipeline.py` | The path of a message: filters, then blocks |
| `parser_core/filters.py`, `lists.py` | Free filters and lists of words |
| `parser_core/blocks.py`, `ai.py` | Blocks, default tasks, requests to the AI and prices |
| `parser_core/providers.py`, `clients.py`, `catalog.py` | The companies, requests to them, fresh lists of models and prices |
| `parser_core/cards.py`, `delivery.py` | The card and sending it |
| `parser_core/state.py`, `stats.py` | The SQLite database and the statistics |
| `parser_core/i18n.py`, `locales/` | Languages. The texts in the code are Russian, the others are tables |
| `app/` | The window, on PySide6. The core runs in a separate thread |
| `app/motion.py` | Animations |
| `tests/` | Tests without the network or a real AI |

```bash
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/python -m pytest
```

**The Windows installer** is built by GitHub Actions: fork the project, open **Actions → Windows build → Run workflow** and download `TelegramParser-Setup` from the page of the finished run.
