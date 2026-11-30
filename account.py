import asyncio

import discord
from discord import app_commands

from brawl_api import _enc, validate_tag
from player_store import db_delete, db_set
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


COMMANDS = (link_cmd, unlink_cmd)
