# BrawlBot

BrawlBot brings Brawl Stars profiles, clubs, rankings and the map rotation into Discord. Save your player tag once with `/link` and use it in later lookups.

| Command | What you get |
| --- | --- |
| `/profile` | Trophies, wins and player tag. Buttons open a sortable brawler roster, recent battles, and a trophy chart estimated from those battles. Supply a tag or select a Discord user to look up someone else. |
| `/compare` | Compare two players' trophies and wins. |
| `/club` | A club card with a **Members** button. Use `C:#TAG` for a direct club lookup. |
| `/rankings` | Global player standings by default. Choose a club ranking, a country, or a specific brawler. |
| `/rankedgraph` | Recorded Ranked Elo for a tracked player. Uses your linked tag and the latest tracked season by default. |
| `/schedules` | Manage automatic Ranked graph posts in this server. |
| `/events` | Live and upcoming maps, with local start and end times. |
| `/link`, `/unlink` | Save or remove your default player tag. |
| `/help` | Command guide. |
| `/restart` | Restart the process. Restricted to the Discord application owner. |

The person who runs a command can use its controls for three minutes. The **Brawlers**, **Recent battles**, **Trophy chart**, and **Members** buttons open private replies so the original card stays visible in the channel.

`/rankedgraph` reads saved snapshots from the [BrawlHub Ranked tracker](https://brawl.l3gh.com/ranked/). The chart starts at the first saved Elo, then spaces each recorded change evenly. Gains are mint and drops are coral. The background uses rank badge colors, and a dashed line marks the next Elo cutoff when there is one. One change can cover several matches.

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

## Scheduled Ranked graphs

Set `RANKED_POST_TAGS` to a comma-separated list of 1–25 public player tags already tracked by the collector, without #. Install the system time zone database (or Python's `tzdata` package). Restart the bot to sync the command. No server starts posting automatically.

In a server, members with Manage Server and the bot owner can open **/schedules → Ranked graphs**. Choose up to ten player graph attachments, a text channel and a time. Give the bot View Channel, Send Messages and Attach Files there. **Preview** sends the actual message privately. **Save** enables the first schedule. Edits require a fresh preview and preserve a paused state. **Pause** and **Resume** immediately affect the saved schedule and discard drafts. **Back** discards edits.

Each server has one schedule in the same SQLite database as player links. Use a daily local time such as `18:30` in `Europe/Berlin`, or an interval of 5–10080 minutes from save or resume. A missing spring hour shifts forward by the gap. A repeated hour runs once at its first occurrence. Discord displays next runs and collection times in each viewer's zone.

The bot checks every 30 seconds and combines missed runs into one delivery. It claims the occurrence before sending to avoid duplicate attempts across restarts. A crash, inaccessible channel or missing snapshot can skip that delivery. Check the bot log for failures. Each graph uses the latest saved season and shows the last observation time, even while collection is paused. Previews and posts only read the public tracker. Use a separate database for test instances.

## Optional owner controls for collection

The existing persistent `brawl-ranked.timer` runs every five minutes with 10-second accuracy. It starts the oneshot `brawl-ranked.service`, whose `/opt/brawl-ranked/collect.py` reads its own tracked tags and systemd credential, records SQLite history and publishes JSON in `/srv/brawl-ranked`. Leave these in place. The bot needs no collector key or history access. This integration operates independently of L3Hub.

On the same Linux host, verify the existing units with `systemctl cat brawl-ranked.timer brawl-ranked.service`. The helper expects a single hourly calendar of the form `*-*-* *:00/5:00`. Use a dedicated bot account that can invoke sudo. Install the reviewed helper outside the bot checkout and keep it and its parent directories writable only by root.

```sh
sudo install -o root -g root -m 0755 ranked_timer.py /usr/local/sbin/brawl-ranked-control
sudo visudo -f /etc/sudoers.d/brawl-ranked-control
```

Add this rule with the actual bot account in place of `brawlbot`. The helper accepts only one allowlisted argument and uses fixed unit names.

```sudoers
brawlbot ALL=(root) NOPASSWD: /usr/local/sbin/brawl-ranked-control
```

As the bot account, verify `sudo -n /usr/local/sbin/brawl-ranked-control status`. Then set `RANKED_TIMER_CONTROL=1` and restart the bot. Only the bot owner sees the global task. Installation and status checks leave the timer unchanged.

* **Timing → Save** writes only `/etc/systemd/system/brawl-ranked.timer.d/90-discord.conf`, reloads systemd and restarts the timer if active. Choose 5, 6, 10, 12, 15, 20 or 30 minutes, aligned to the hour.
* **Pause** disables and stops the timer. **Resume** enables and starts it. Systemd persistence can trigger a catch-up run. **Run now** requests a single service start even when paused. Check `journalctl -u brawl-ranked.service` for the outcome.
* To uninstall, unset the flag, remove the sudo rule and helper, remove only the above drop-in if present, run `sudo systemctl daemon-reload` and restore the timer's previous enablement and running state.

## Tests

```sh
.venv/bin/python -m unittest discover -s tests -v
```

Tests use synthetic API responses and a temporary database. For a live check in a test server, try `/help`, `/events`, `/link` and `/profile`. Then open a ranking and turn a page.

## Fan content

BrawlBot is unofficial and is not endorsed by Supercell. See the [Supercell Fan Content Policy](https://supercell.com/en/fan-content-policy/) and [Supercell Fan Kit](https://fankit.supercell.com/).
