# Brawl Stars Discord bot

A Discord slash-command bot for Brawl Stars profiles, clubs, rankings, events, and recent battles. Players can link their Discord account to a Brawl Stars tag in a local SQLite database.

## Setup

Python 3.10 or newer is required. Create a virtual environment and install dependencies:

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
cp .env.example .env
```

Set `DISCORD_TOKEN` to a bot token from the Discord Developer Portal and `BS_API_KEY` to a Brawl Stars developer API key. The Brawl Stars key must allow the public outbound IP of the machine running the bot. `LOG_WEBHOOK_URL` is optional; logging failures do not prevent commands from responding. Keep `.env` private.

Install the Discord application in your server with the `bot` scope and permissions to view channels, send messages, embed links and attach files. Add permission to send messages in threads if needed. No privileged gateway intents are required. Users need permission to use application commands.

```sh
python bot.py
```

The bot syncs its global slash commands at startup. Run it under a process manager for automatic restarts. The SQLite database defaults to `linked_tags.db` beside `bot.py`, independent of the working directory. Set `DATABASE_PATH` to an absolute path to move it; back up that file to preserve links. Its parent directory must already exist and be writable.

Power Play endpoints currently return errors from the upstream API; the two existing commands are retained for compatibility. Trophy history is an approximation reconstructed from reported trophy changes in the recent battle log, not a complete historical record.

## Tests

```sh
python -m unittest discover -s tests -v
```

Tests use mocks and a temporary database; they do not connect to Discord or Brawl Stars. To verify the real deployment, start the bot and try `/events`, `/link`, and `/trophygraph` in Discord. Check channel permissions and API IP allowlisting if a command fails.
