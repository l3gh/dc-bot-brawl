"""Discord entry point for the unofficial Brawl Stars fan bot."""

import asyncio
import logging
import os
import sys

import aiohttp
import discord
from discord import app_commands
from discord.ext import commands
from dotenv import load_dotenv

import account
import clubs
import discovery
import players
import ranked
from brawl_api import BrawlAPI, BSError, InvalidLookup
from logger import log_interaction
from player_store import db_init
from presentation import Card, _err

log = logging.getLogger(__name__)

NORMAL_ACTIVITY = discord.Game("BrawlBot")
RESTARTING_SECONDS = 4
RESTARTED_SECONDS = 5


class BrawlBot(commands.Bot):
    def __init__(self, api_key: str, test_guild_id: int | None = None) -> None:
        super().__init__(
            command_prefix=commands.when_mentioned,
            intents=discord.Intents.none(),
            allowed_mentions=discord.AllowedMentions.none(),
            help_command=None,
            activity=discord.CustomActivity("Restarted"),
        )
        self.api_key = api_key
        self.test_guild_id = test_guild_id
        self.session: aiohttp.ClientSession | None = None
        self.restart_requested = False
        self.startup_presence_started = False
        for command in (
            *account.COMMANDS,
            *players.COMMANDS,
            *clubs.COMMANDS,
            *discovery.COMMANDS,
            ranked.rankedgraph_cmd,
            help_cmd,
            restart_cmd,
        ):
            self.tree.add_command(command)
        self.tree.on_error = self.command_error

    async def setup_hook(self) -> None:
        await asyncio.to_thread(db_init)
        self.session = aiohttp.ClientSession(
            timeout=aiohttp.ClientTimeout(total=8),
            connector=aiohttp.TCPConnector(limit=20),
        )
        self.brawl = BrawlAPI(self.session, self.api_key)
        guild = discord.Object(id=self.test_guild_id) if self.test_guild_id else None
        if guild:
            self.tree.copy_global_to(guild=guild)
        synced = await self.tree.sync(guild=guild)
        log.info("Synced %d slash commands", len(synced))

    async def close(self) -> None:
        try:
            await super().close()
        finally:
            if self.session:
                await self.session.close()

    async def on_ready(self) -> None:
        log.info("Connected to Discord as %s", self.user)
        if self.startup_presence_started:
            return
        self.startup_presence_started = True
        await asyncio.sleep(RESTARTED_SECONDS)
        if not self.restart_requested:
            self.activity = NORMAL_ACTIVITY
            await self.change_presence(activity=NORMAL_ACTIVITY)

    async def on_app_command_completion(
        self, interaction: discord.Interaction, command: app_commands.Command
    ) -> None:
        await log_interaction(interaction, command.qualified_name)

    async def command_error(
        self, interaction: discord.Interaction, error: app_commands.AppCommandError
    ) -> None:
        cause = getattr(error, "original", error)
        if isinstance(cause, BSError):
            log.warning("Brawl Stars request failed with status %d", cause.status)
            message = str(cause)
        elif isinstance(cause, InvalidLookup):
            message = str(cause)
        else:
            log.error(
                "Slash command failed",
                exc_info=(type(cause), cause, cause.__traceback__),
            )
            message = "Something went wrong while handling that command. Try again."
        embed = _err(message)
        try:
            if interaction.response.is_done():
                await interaction.edit_original_response(embed=embed, view=None)
            else:
                await interaction.response.send_message(embed=embed, ephemeral=True)
        except discord.HTTPException:
            log.warning("Could not send slash-command error response")


@app_commands.command(
    name="help", description="See what the bot can look up and how to link a tag."
)
async def help_cmd(interaction: discord.Interaction) -> None:
    card = Card("BrawlBot")
    card.layout(
        discord.ui.TextDisplay(
            "Save your player tag with `/link` so `/profile` opens your card. Use `/unlink` to remove it."
        ),
        discord.ui.Separator(),
        discord.ui.TextDisplay(
            "**Players**\n`/profile` opens stats, brawlers, recent battles and a trophy chart. "
            "Look up another player by tag or Discord user, or use `/compare` for a head-to-head."
        ),
        discord.ui.TextDisplay(
            "`/rankedgraph` charts saved Ranked Elo for a tracked player by season."
        ),
        discord.ui.TextDisplay(
            "**Clubs and maps**\n`/club` includes the member roster. "
            "`/events` switches between live and upcoming maps."
        ),
        discord.ui.TextDisplay(
            "**Rankings**\n`/rankings` starts with global player standings. Choose Clubs, "
            "enter a country, or pick a brawler to narrow the results."
        ),
        discord.ui.TextDisplay(
            "-# Unofficial fan bot. BrawlBot is not endorsed by Supercell."
        ),
        discord.ui.ActionRow(
            discord.ui.Button(
                label="Supercell Fan Kit", url="https://fankit.supercell.com/"
            ),
            discord.ui.Button(
                label="Fan Content Policy",
                url="https://supercell.com/en/fan-content-policy/",
            ),
        ),
    )
    await interaction.response.send_message(view=card, ephemeral=True)


@app_commands.command(
    name="restart", description="Restart the bot (application owner only)."
)
async def restart_cmd(interaction: discord.Interaction) -> None:
    bot = interaction.client
    if not await bot.is_owner(interaction.user):
        await interaction.response.send_message(
            "Only the bot owner can restart it.", ephemeral=True
        )
        return
    if bot.restart_requested:
        await interaction.response.send_message(
            "The bot is already restarting.", ephemeral=True
        )
        return
    bot.restart_requested = True
    try:
        await interaction.response.send_message("Restarting the bot.", ephemeral=True)
    except (discord.HTTPException, OSError):
        bot.restart_requested = False
        raise
    try:
        await bot.change_presence(activity=discord.CustomActivity("Restarting…"))
    except (discord.DiscordException, OSError):
        log.warning("Could not publish the restarting activity", exc_info=True)
    else:
        await asyncio.sleep(RESTARTING_SECONDS)
    await bot.close()


def main() -> None:
    load_dotenv()
    token = os.getenv("DISCORD_TOKEN", "").strip()
    key = os.getenv("BS_API_KEY", "").strip()
    missing = [
        name
        for name, value in (("DISCORD_TOKEN", token), ("BS_API_KEY", key))
        if not value
    ]
    if missing:
        raise SystemExit(f"Missing environment variables: {', '.join(missing)}")
    guild = os.getenv("DISCORD_TEST_GUILD_ID", "").strip()
    if guild and (not guild.isdecimal() or int(guild) <= 0):
        raise SystemExit("DISCORD_TEST_GUILD_ID must be a Discord server ID.")
    bot = BrawlBot(key, int(guild) if guild else None)
    bot.run(token)
    if bot.restart_requested:
        os.execv(sys.executable, [sys.executable, *sys.argv])


if __name__ == "__main__":
    main()
