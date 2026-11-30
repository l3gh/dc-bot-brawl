import asyncio
import re

import discord

from brawl_api import InvalidLookup, _norm, validate_tag
from player_store import db_get

BS_BLUE = 0x2675E8
BS_GOLD = 0xF7C948
BS_RED = 0xE34B55


async def resolve_tag(
    interaction: discord.Interaction,
    user: discord.User | None,
    tag: str | None,
) -> str:
    if tag is not None:
        return validate_tag(tag)
    target = user or interaction.user
    linked = await asyncio.to_thread(db_get, target.id)
    if linked:
        return _norm(linked)
    if target.id == interaction.user.id:
        raise InvalidLookup(
            "Use `/link` to save your player tag, or supply the tag for this lookup."
        )
    raise InvalidLookup(f"{target.mention} hasn't linked a Brawl Stars tag.")


def _embed(title: str = "", desc: str = "", color: int = BS_BLUE) -> discord.Embed:
    embed = discord.Embed(
        title=title.strip()[:256], description=desc or None, color=color
    )
    embed.set_footer(text="BrawlBot · Unofficial fan bot")
    return embed


def _err(message: str) -> discord.Embed:
    return discord.Embed(description=message, color=BS_RED)


def _items(data: dict | list) -> list:
    items = data.get("items") if isinstance(data, dict) else data
    return items if isinstance(items, list) else []


def display_name(value: str) -> str:
    return discord.utils.escape_markdown(discord.utils.escape_mentions(value))


def mode_name(mode: str) -> str:
    return re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", mode).title()


class ResultPages(discord.ui.View):
    def __init__(self, owner_id: int, pages: list[discord.Embed]) -> None:
        super().__init__(timeout=180)
        self.owner_id = owner_id
        self.pages = pages
        self.index = 0
        self.message: discord.WebhookMessage | None = None
        self.lock = asyncio.Lock()
        self.update_buttons()

    def update_buttons(self) -> None:
        self.previous.disabled = self.index == 0
        self.next_page.disabled = self.index == len(self.pages) - 1

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id == self.owner_id:
            return True
        await interaction.response.send_message(
            "Only the person who ran the command can change pages.", ephemeral=True
        )
        return False

    async def move(self, interaction: discord.Interaction, step: int) -> None:
        await interaction.response.defer()
        async with self.lock:
            self.index = max(0, min(len(self.pages) - 1, self.index + step))
            self.update_buttons()
            await interaction.edit_original_response(
                embed=self.pages[self.index], view=self
            )

    @discord.ui.button(label="Previous", style=discord.ButtonStyle.secondary)
    async def previous(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ) -> None:
        await self.move(interaction, -1)

    @discord.ui.button(label="Next", style=discord.ButtonStyle.primary)
    async def next_page(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ) -> None:
        await self.move(interaction, 1)

    async def on_timeout(self) -> None:
        async with self.lock:
            if self.message is not None:
                try:
                    await self.message.edit(view=None)
                except discord.HTTPException:
                    pass


async def send_pages(
    interaction: discord.Interaction,
    title: str,
    lines: list[str],
    *,
    color: int = BS_BLUE,
    empty: str = "No results found.",
    details: str = "",
) -> None:
    if not lines:
        await interaction.followup.send(embed=_embed(title, empty, color))
        return
    pages = []
    page_count = (len(lines) + 9) // 10
    for start in range(0, len(lines), 10):
        page = _embed(
            title, "\n".join(line[:390] for line in lines[start : start + 10]), color
        )
        footer = f"Page {start // 10 + 1}/{page_count} · {len(lines):,} results"
        page.set_footer(text=f"{footer} · {details}" if details else footer)
        pages.append(page)
    if len(pages) == 1:
        await interaction.followup.send(embed=pages[0])
    else:
        view = ResultPages(interaction.user.id, pages)
        view.message = await interaction.followup.send(
            embed=pages[0], view=view, wait=True
        )
