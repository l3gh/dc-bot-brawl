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
import schedules
from brawl_api import BrawlAPI, BSError, InvalidLookup
from logger import log_interaction
from player_store import db_init
from presentation import Card, _err
from scheduled_posts import Posts

log = logging.getLogger(__name__)

# Use the same activity type throughout so the normal status replaces the restart text.
NORMAL_ACTIVITY = discord.CustomActivity("BrawlBot")
RESTARTED_ACTIVITY = discord.CustomActivity("Restarted")
RESTARTING_SECONDS = 4
RESTARTED_SECONDS = 5


class BrawlBot(commands.Bot):
    def __init__(
        self, api_key: str, test_guild_id: int | None = None, *, text_commands: bool = False
    ) -> None:
        intents = discord.Intents.none()
        intents.guilds = True
        intents.guild_messages = intents.message_content = text_commands
        super().__init__(
            command_prefix=commands.when_mentioned,
            intents=intents,
            allowed_mentions=discord.AllowedMentions.none(),
            help_command=None,
            activity=RESTARTED_ACTIVITY,
        )
        self.api_key = api_key
        self.test_guild_id = test_guild_id
        self.session: aiohttp.ClientSession | None = None
        self.restart_interaction_id: int | None = None
        self.startup_presence_started = False
        for command in (
            *account.COMMANDS,
            *players.COMMANDS,
            *clubs.COMMANDS,
            *discovery.COMMANDS,
            ranked.rankedgraph_cmd,
            schedules.schedules_cmd,
            help_cmd,
            restart_cmd,
        ):
            self.tree.add_command(command)
        self.tree.on_error = self.command_error

    async def setup_hook(self) -> None:
        log.info("Discord authentication completed")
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
        self.posts = Posts(self)
        self.posts.tick.start()

    async def close(self) -> None:
        if hasattr(self, "posts"):
            self.posts.tick.cancel()
        try:
            await super().close()
        finally:
            if self.session:
                await self.session.close()

    async def on_ready(self) -> None:
        log.info("Connected to Discord as %s", self.user)
        if self.startup_presence_started or self.restart_interaction_id is not None:
            return
        self.startup_presence_started = True
        await self.change_presence(activity=RESTARTED_ACTIVITY)
        log.info("Published Discord activity: Restarted")
        await asyncio.sleep(RESTARTED_SECONDS)
        if self.restart_interaction_id is None:
            self.activity = NORMAL_ACTIVITY
            await self.change_presence(activity=NORMAL_ACTIVITY)
            log.info("Published Discord activity: %s", NORMAL_ACTIVITY.state)

    async def on_message(self, message: discord.Message) -> None:
        if not self.intents.message_content or message.author.bot or message.webhook_id:
            return
        if not message.guild or (self.test_guild_id and message.guild.id != self.test_guild_id):
            return
        if not message.content.startswith("."):
            return
        command, *args = message.content.split()
        if command.lower() not in (".rg", ".rankedgraph"):
            return
        try:
            await ranked.ranked_graph_text(message, self.session, args)
        except InvalidLookup as error:
            await message.channel.send(embed=_err(str(error)))

    async def on_app_command_completion(
        self, interaction: discord.Interaction, command: app_commands.Command
    ) -> None:
        await log_interaction(interaction, command.qualified_name)
        if command is restart_cmd and interaction.id == self.restart_interaction_id:
            await self.close()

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
    aliases = " You can also type `.rg` or `.rankedgraph`." if interaction.client.intents.message_content else ""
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
            "`/schedules` sets up automatic Ranked graphs for server managers.\n"
            "`/rankedgraph` charts saved Ranked Elo for a tracked player by season." + aliases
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
    if bot.restart_interaction_id is not None:
        await interaction.response.send_message(
            "The bot is already restarting.", ephemeral=True
        )
        return
    bot.restart_interaction_id = interaction.id
    try:
        await interaction.response.send_message("Restarting the bot.", ephemeral=True)
    except (discord.HTTPException, OSError):
        bot.restart_interaction_id = None
        raise
    try:
        await bot.change_presence(activity=discord.CustomActivity("Restarting…"))
    except (discord.DiscordException, OSError):
        log.warning("Could not publish the restarting activity", exc_info=True)
    else:
        log.info("Published Discord activity: Restarting…")
        await asyncio.sleep(RESTARTING_SECONDS)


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
    bot = BrawlBot(
        key,
        int(guild) if guild else None,
        text_commands=os.getenv("DISCORD_TEXT_COMMANDS", "").strip() == "1",
    )
    bot.run(token, root_logger=True)
    if bot.restart_interaction_id is not None:
        os.execv(sys.executable, sys.orig_argv)


if __name__ == "__main__":
    main()
