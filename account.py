import asyncio

import discord
from discord import app_commands

from brawl_api import _enc, validate_tag
from player_store import db_delete, db_get, db_set
from presentation import BS_MINT, Card, _err, display_name


@app_commands.command(
    name="link", description="Link your Brawl Stars tag to your Discord account."
)
@app_commands.describe(tag="Your Brawl Stars player tag  (e.g. #8VR800VJL)")
async def link_cmd(interaction: discord.Interaction, tag: str) -> None:
    await interaction.response.defer(ephemeral=True)
    api = interaction.client.brawl
    clean = validate_tag(tag)
    p = await api.get(f"/players/{_enc(clean)}")
    await asyncio.to_thread(db_set, interaction.user.id, clean)
    card = Card("Player linked", color=BS_MINT)
    name = display_name(p.get("name") or clean)
    card.layout(
        discord.ui.TextDisplay(
            f"**{name}** · `#{clean}`\n-# {p.get('trophies', 0):,} trophies"
        )
    )
    await card.send(interaction, ephemeral=True)


@app_commands.command(name="unlink", description="Remove your linked Brawl Stars tag.")
async def unlink_cmd(interaction: discord.Interaction) -> None:
    await interaction.response.defer(ephemeral=True)
    if not await asyncio.to_thread(db_delete, interaction.user.id):
        await interaction.followup.send(
            embed=_err("You don't have a linked tag."), ephemeral=True
        )
        return
    card = Card("Player unlinked", color=BS_MINT)
    card.layout()
    await card.send(interaction, ephemeral=True)


@app_commands.command(
    name="whoami", description="Show your currently linked Brawl Stars tag."
)
async def whoami_cmd(interaction: discord.Interaction) -> None:
    await interaction.response.defer(ephemeral=True)
    tag = await asyncio.to_thread(db_get, interaction.user.id)
    if not tag:
        await interaction.followup.send(
            embed=_err("No tag linked. Use `/link <tag>`."), ephemeral=True
        )
        return
    card = Card("Your linked player")
    card.layout(discord.ui.TextDisplay(f"`#{tag}`"))
    await card.send(interaction, ephemeral=True)


@app_commands.command(
    name="tagof",
    description="See which Brawl Stars tag another Discord user has linked.",
)
@app_commands.describe(user="The Discord user to look up")
async def tagof_cmd(interaction: discord.Interaction, user: discord.User) -> None:
    await interaction.response.defer()
    tag = await asyncio.to_thread(db_get, user.id)
    if not tag:
        await interaction.followup.send(
            embed=_err(f"{user.mention} hasn't linked a tag."), ephemeral=True
        )
        return
    card = Card(user.display_name)
    card.layout(discord.ui.TextDisplay(f"Linked player · `#{tag}`"))
    await card.send(interaction)


COMMANDS = (
    link_cmd,
    unlink_cmd,
    whoami_cmd,
    tagof_cmd,
)
