# BrawlBot

BrawlBot brings Brawl Stars profiles, clubs, rankings and the map rotation into Discord. Save your player tag once with `/link` and use it in later lookups.

| Command | What you get |
| --- | --- |
| `/profile`, `/compare` | A player card with trophies and wins, or a head-to-head comparison. Open **Brawlers** or **Recent battles** from the player card. |
| `/battlelog`, `/trophygraph` | Recent matches and an estimated trophy chart based on changes reported in the battle log. |
| `/brawlers` | A player's roster, with sorting by current or peak trophies, power, tier, or name. |
| `/brawlerlist`, `/brawlerinfo` | The full brawler catalog and individual gadget and star power lists. |
| `/club` | A club card with a **Members** button. Use `C:#TAG` for a direct club lookup. |
| `/rankings_players`, `/rankings_clubs`, `/rankings_brawler` | Browse up to 100 entries for a country or the global ranking. |
| `/events` | Live and upcoming maps, with local start and end times. |
| `/link`, `/unlink`, `/whoami`, `/tagof` | Save, remove or look up a linked player tag. |
| `/help` | Command guide. |
| `/restart` | Restart the process. Restricted to the Discord application owner. |

The person who runs a command can use its controls for three minutes. The **Brawlers**, **Recent battles**, and **Members** buttons open private views, so browsing leaves the original card visible in the channel.

## Setup

Use Python 3.10 or later. The bot is tested on 3.10 and 3.13.

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
cp .env.example .env
```

1. In the [Discord Developer Portal](https://discord.com/developers/applications), set the bot username to **BrawlBot** and copy its bot token into `DISCORD_TOKEN`.
2. Create a key in the [Brawl Stars Developer Portal](https://developer.brawlstars.com/) and set `BS_API_KEY`. Allow the public outbound IP of the host that runs BrawlBot.
3. Add the Discord app to your server with the `bot` and `applications.commands` scopes. Give it View Channel, Send Messages, Embed Links and Attach Files. Add Send Messages in Threads if needed. Leave privileged gateway intents disabled.
4. Run `.venv/bin/python bot.py`. The bot syncs its slash commands once per process startup. To register only in a test server, set `DISCORD_TEST_GUILD_ID` before starting the test instance.

Run the bot under a process supervisor if you want automatic restarts after failures. Set `LOG_WEBHOOK_URL` to send optional command audit messages to Discord.

Existing links carry over through the same SQLite database. By default it is `linked_tags.db` next to `bot.py`. To reuse it from a new checkout or location, set `DATABASE_PATH` to the original file or copy it beside the new entry point. Keep the database and `.env` private.

## Tests

```sh
.venv/bin/python -m unittest discover -s tests -v
```

Tests use synthetic API responses and a temporary database. For a live check in a test server, try `/help`, `/events`, `/link` and `/profile`. Then open a ranking and turn a page.

## Fan content

BrawlBot is unofficial and is not endorsed by Supercell. See the [Supercell Fan Content Policy](https://supercell.com/en/fan-content-policy/) and [Supercell Fan Kit](https://fankit.supercell.com/).
