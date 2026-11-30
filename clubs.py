import discord
from discord import app_commands

from brawl_api import BrawlAPI, InvalidLookup, _enc, _norm, validate_tag
from presentation import (
    BS_GOLD,
    _embed,
    display_name,
    mode_name,
    resolve_tag,
    send_pages,
)

ROLE_ORDER: dict[str, int] = {
    "president": 0,
    "vicePresident": 1,
    "senior": 2,
    "member": 3,
}


async def _resolve_club_tag(
    interaction: discord.Interaction,
    api: BrawlAPI,
    user: discord.User | None,
    tag: str | None,
) -> str:
    if tag and tag.upper().startswith("C:"):
        return validate_tag(tag[2:])
    bs_tag = await resolve_tag(interaction, user, tag)
    p = await api.get(f"/players/{_enc(bs_tag)}")
    club = p.get("club", {})
    if not club or not club.get("tag"):
        raise InvalidLookup("This player is not in a club.")
    return _norm(club["tag"])


@app_commands.command(
    name="club",
    description="Show a player's club info. Prefix tag with 'C:' to look up a club directly.",
)
@app_commands.describe(
    user="Discord user (uses their linked tag)",
    tag="Player tag, or club tag prefixed with C: (e.g. C:#8VR800VJL)",
)
async def club_cmd(
    interaction: discord.Interaction,
    user: discord.User | None = None,
    tag: str | None = None,
) -> None:
    await interaction.response.defer()
    api = interaction.client.brawl
    club_tag = await _resolve_club_tag(interaction, api, user, tag)
    club = await api.get(f"/clubs/{_enc(club_tag)}")

    em = _embed(
        f"🛡️ {club.get('name', '?')}", desc=club.get("description", ""), color=BS_GOLD
    )
    em.add_field(name="Tag", value=f"#{club_tag}", inline=True)
    em.add_field(name="🏆 Trophies", value=f"{club.get('trophies', 0):,}", inline=True)
    em.add_field(
        name="👥 Members", value=str(len(club.get("members", []))), inline=True
    )
    em.add_field(name="📋 Type", value=club.get("type", "?").capitalize(), inline=True)
    em.add_field(
        name="🔒 Min Trophies",
        value=f"{club.get('requiredTrophies', 0):,}",
        inline=True,
    )
    await interaction.followup.send(embed=em)


@app_commands.command(
    name="clubmembers",
    description="List members of a player's club. Prefix tag with 'C:' for a direct club lookup.",
)
@app_commands.describe(
    user="Discord user (uses their linked tag)",
    tag="Player tag, or C:<club_tag>",
    sort="Sort by",
)
@app_commands.choices(
    sort=[
        app_commands.Choice(name="Trophies (default)", value="trophies"),
        app_commands.Choice(name="Role", value="role"),
        app_commands.Choice(name="Name", value="name"),
    ]
)
async def clubmembers_cmd(
    interaction: discord.Interaction,
    user: discord.User | None = None,
    tag: str | None = None,
    sort: str = "trophies",
) -> None:
    await interaction.response.defer()
    api = interaction.client.brawl
    club_tag = await _resolve_club_tag(interaction, api, user, tag)
    club = await api.get(f"/clubs/{_enc(club_tag)}")
    members = list(club.get("members") or [])
    if sort == "role":
        members.sort(key=lambda m: ROLE_ORDER.get(m.get("role", "member"), 9))
    elif sort == "name":
        members.sort(key=lambda m: m.get("name", "").lower())
    else:
        members.sort(key=lambda m: m.get("trophies", 0), reverse=True)

    lines = []
    for member in members:
        role = member.get("role", "member")
        name = display_name(member.get("name", "?"))
        tag = member.get("tag", "?")
        lines.append(
            f"**{name}** · {member.get('trophies', 0):,} 🏆 · {mode_name(role)} · `{tag}`"
        )
    await send_pages(
        interaction, f"{club.get('name', '?')} · Members", lines, color=BS_GOLD
    )


COMMANDS = (
    club_cmd,
    clubmembers_cmd,
)
