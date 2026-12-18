# BrawlBot

BrawlBot brings Brawl Stars profiles, clubs, rankings and the map rotation into Discord. Save your player tag once with `/link` and use it in later lookups.

| Command | What you get |
| --- | --- |
| `/profile` | Trophies, wins and player tag. Buttons open a sortable brawler roster, recent battles, and a trophy chart estimated from those battles. Supply a tag or select a Discord user to look up someone else. |
| `/compare` | Compare two players' trophies and wins. |
| `/club` | A club card with a **Members** button. Use `C:#TAG` for a direct club lookup. |
| `/rankings` | Global player standings by default. Choose a club ranking, a country, or a specific brawler. |
| `/rankedgraph` | Recorded Ranked Elo for a tracked player. Uses your linked tag and the latest tracked season by default. |
| `/events` | Live and upcoming maps, with local start and end times. |
| `/link`, `/unlink` | Save or remove your default player tag. |
| `/help` | Command guide. |
| `/restart` | Restart the process. Restricted to the Discord application owner. |

The person who runs a command can use its controls for three minutes. The **Brawlers**, **Recent battles**, **Trophy chart**, and **Members** buttons open private replies so the original card stays visible in the channel.

`/rankedgraph` reads saved snapshots from the [l3gh.com Ranked tracker](https://l3gh.com/tools/ranked/). The chart starts at the first saved Elo, then spaces each recorded change evenly. Gains are mint and drops are coral. The background uses rank badge colors, and a dashed line marks the next Elo cutoff when there is one. One change can cover several matches.

When text commands are enabled, type `.rg` or `.rankedgraph` in a server channel for the same chart. Use `.rg 50` for your linked player in season 50, `.rg #PPQ9` for another player, or `.rankedgraph @user 50` with a Discord mention. Prefix numeric tags with `#` so they aren't read as seasons. Replies and errors are visible in the channel.

## Setup

Use Python 3.10 or later. The bot is tested on 3.10 and 3.13.

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
cp .env.example .env
```

1. In the [Discord Developer Portal](https://discord.com/developers/applications), set the bot username to **BrawlBot** and copy its bot token into `DISCORD_TOKEN`.
2. Create a key in the [Brawl Stars Developer Portal](https://developer.brawlstars.com/) and set `BS_API_KEY`. Allow the public outbound IP of the host that runs BrawlBot.
3. Add the Discord app to your server with the `bot` and `applications.commands` scopes. Give it View Channel, Send Messages, Embed Links and Attach Files. Add Send Messages in Threads if needed. Slash commands alone need no privileged intents.
4. Run `.venv/bin/python bot.py`. The bot syncs its slash commands once per process startup. To register only in a test server, set `DISCORD_TEST_GUILD_ID` before starting the test instance.

To enable the text aliases, open **Bot → Privileged Gateway Intents** in the Discord Developer Portal and turn on **Message Content Intent**. Verified apps need [Discord approval](https://docs.discord.com/developers/events/gateway#privileged-intents). Then set `DISCORD_TEXT_COMMANDS=1` in `.env` and restart. Discord can reject the connection if the setting is enabled before access is granted. If `DISCORD_TEST_GUILD_ID` is set, the aliases only work in that server.

Run the bot under a process supervisor if you want automatic restarts after failures. Set `LOG_WEBHOOK_URL` to send optional command audit messages to Discord.

Existing links carry over through the same SQLite database. By default it is `linked_tags.db` next to `bot.py`. To reuse it from a new checkout or location, set `DATABASE_PATH` to the original file or copy it beside the new entry point. Keep the database and `.env` private.

## Tests

```sh
.venv/bin/python -m unittest discover -s tests -v
```

Tests use synthetic API responses and a temporary database. For a live check in a test server, try `/help`, `/events`, `/link` and `/profile`. Then open a ranking and turn a page.

## Fan content

BrawlBot is unofficial and is not endorsed by Supercell. See the [Supercell Fan Content Policy](https://supercell.com/en/fan-content-policy/) and [Supercell Fan Kit](https://fankit.supercell.com/).
