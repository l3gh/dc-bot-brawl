import asyncio
import logging
import re
from datetime import datetime, timezone

import discord

from brawl_api import BSError, InvalidLookup, _norm, validate_tag
from player_store import db_get

BS_BLUE = 0x6475F5
BS_GOLD = 0xFFC64B
BS_MINT = 0x5AD8A6
BS_RED = 0xE34B55


async def resolve_tag(
    interaction: discord.Interaction,
    user: discord.User | None,
    tag: str | None,
) -> str:
    return await resolve_player_tag(interaction.user, user, tag)


async def resolve_player_tag(
    author: discord.User | discord.Member,
    user: discord.User | discord.Member | None,
    tag: str | None,
) -> str:
    if tag is not None:
        return validate_tag(tag)
    target = user or author
    linked = await asyncio.to_thread(db_get, target.id)
    if linked:
        return _norm(linked)
    if target.id == author.id:
        raise InvalidLookup(
            "Use `/link` to save your player tag, or supply the tag for this lookup."
        )
    raise InvalidLookup(f"{target.mention} hasn't linked a Brawl Stars tag.")


def _err(message: str) -> discord.Embed:
    return discord.Embed(description=message, color=BS_RED)


def _items(data: dict | list) -> list:
    items = data.get("items") if isinstance(data, dict) else data
    return items if isinstance(items, list) else []


def display_name(value: str) -> str:
    return discord.utils.escape_markdown(discord.utils.escape_mentions(value))


def mode_name(mode: str) -> str:
    return re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", mode).title()


def parse_time(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.strptime(value, "%Y%m%dT%H%M%S.%fZ").replace(
            tzinfo=timezone.utc
        )
    except (ValueError, TypeError):
        return None


class Card(discord.ui.LayoutView):
    """A Discord message with a colored border and optional owner-only controls."""

    def __init__(
        self, title: str, *, color: int = BS_BLUE, owner_id: int | None = None
    ):
        super().__init__(timeout=180)
        self.title = title
        self.color = color
        self.owner_id = owner_id
        self.message: discord.WebhookMessage | None = None
        self.lock = asyncio.Lock()

    def layout(self, *items: discord.ui.Item, subtitle: str = "") -> None:
        title = f"## {display_name(self.title[:160])}"
        if subtitle:
            title += f"\n-# {subtitle}"
        self.clear_items()
        self.add_item(
            discord.ui.Container(
                discord.ui.TextDisplay(title), *items, accent_color=self.color
            )
        )

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if self.owner_id is None or interaction.user.id == self.owner_id:
            return True
        await interaction.response.send_message(
            "Run the command yourself to use its controls.", ephemeral=True
        )
        return False

    async def on_error(
        self, interaction: discord.Interaction, error: Exception, item: discord.ui.Item
    ) -> None:
        if isinstance(error, BSError):
            message = str(error)
        else:
            logging.getLogger(__name__).error("Card interaction failed", exc_info=error)
            message = "Couldn't open that view. Try again."
        if interaction.response.is_done():
            await interaction.followup.send(message, ephemeral=True)
        else:
            await interaction.response.send_message(message, ephemeral=True)

    async def on_timeout(self) -> None:
        async with self.lock:
            controls = [
                item
                for item in self.walk_children()
                if isinstance(item, (discord.ui.Button, discord.ui.Select))
                and item.is_dispatchable()
            ]
            if self.message is not None and controls:
                for item in controls:
                    item.disabled = True
                try:
                    await self.message.edit(view=self)
                except discord.HTTPException:
                    pass

    async def send(self, interaction: discord.Interaction, **kwargs) -> None:
        self.message = await interaction.followup.send(view=self, wait=True, **kwargs)


class PagedCard(Card):
    def __init__(
        self,
        owner_id: int,
        title: str,
        groups: dict[str, list[str]],
        *,
        subtitle: str = "",
        color: int = BS_BLUE,
        empty: str = "No results found.",
        select_label: str = "Choose a view",
        page_size: int = 6,
    ) -> None:
        super().__init__(title, color=color, owner_id=owner_id)
        self.groups = groups
        self.group = next(iter(groups))
        self.index = 0
        self.subtitle = subtitle
        self.empty = empty
        self.select_label = select_label
        self.page_size = page_size
        self.render()

    @property
    def page_count(self) -> int:
        return max(
            1, (len(self.groups[self.group]) + self.page_size - 1) // self.page_size
        )

    def render(self) -> None:
        lines = self.groups[self.group]
        start = self.index * self.page_size
        stop = min(start + self.page_size, len(lines))
        items = [discord.ui.Separator()]
        items.append(
            discord.ui.TextDisplay("\n\n".join(lines[start:stop]) or self.empty)
        )
        if lines:
            items.append(
                discord.ui.TextDisplay(f"-# {start + 1}–{stop} of {len(lines):,}")
            )
        if len(self.groups) > 1:
            select = discord.ui.Select(
                custom_id="brawlbot:filter",
                placeholder=self.select_label,
                options=[
                    discord.SelectOption(label=label, default=label == self.group)
                    for label in self.groups
                ],
            )

            async def select_group(interaction: discord.Interaction) -> None:
                await interaction.response.defer()
                async with self.lock:
                    if self.is_finished():
                        return
                    self.group = select.values[0]
                    self.index = 0
                    await self.update(interaction)

            select.callback = select_group
            items.append(discord.ui.ActionRow(select))
        if any(len(rows) > self.page_size for rows in self.groups.values()):
            items.append(
                discord.ui.ActionRow(
                    self.page_button("Previous", -1, self.index == 0),
                    self.page_button("Next", 1, self.index == self.page_count - 1),
                )
            )
        self.layout(*items, subtitle=self.subtitle)

    def page_button(self, label: str, step: int, disabled: bool) -> discord.ui.Button:
        button = discord.ui.Button(
            label=label,
            style=discord.ButtonStyle.primary
            if step > 0
            else discord.ButtonStyle.secondary,
            custom_id=f"brawlbot:page:{step}",
            disabled=disabled,
        )

        async def move(interaction: discord.Interaction) -> None:
            await interaction.response.defer()
            async with self.lock:
                if self.is_finished():
                    return
                self.index = max(0, min(self.page_count - 1, self.index + step))
                await self.update(interaction)

        button.callback = move
        return button

    async def update(self, interaction: discord.Interaction) -> None:
        self.render()
        await interaction.edit_original_response(view=self)


async def send_pages(
    interaction: discord.Interaction,
    title: str,
    lines: list[str],
    *,
    subtitle: str = "",
    color: int = BS_BLUE,
    empty: str = "No results found.",
    page_size: int = 6,
) -> None:
    card = PagedCard(
        interaction.user.id,
        title,
        {"All": lines},
        color=color,
        subtitle=subtitle,
        empty=empty,
        page_size=page_size,
    )
    await card.send(interaction)
