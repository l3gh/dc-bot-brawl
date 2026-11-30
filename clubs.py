import discord
from discord import app_commands

from brawl_api import BrawlAPI, InvalidLookup, _enc, _norm, validate_tag
from presentation import (
    BS_MINT,
    Card,
    PagedCard,
    display_name,
    mode_name,
    resolve_tag,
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

    await ClubCard(interaction.user.id, club, club_tag).send(interaction)


class ClubCard(Card):
    def __init__(self, owner_id: int, club: dict, tag: str) -> None:
        super().__init__(club.get("name") or tag, color=BS_MINT, owner_id=owner_id)
        self.tag = tag
        self.members = club.get("members") or []
        members_button = discord.ui.Button(
            label="Members", style=discord.ButtonStyle.primary
        )
        members_button.callback = self.open_members
        content = [discord.ui.Separator()]
        if club.get("description"):
            content.append(
                discord.ui.TextDisplay(display_name(club["description"])[:1500])
            )
        content.extend(
            (
                discord.ui.TextDisplay(f"### {club.get('trophies', 0):,} trophies"),
                discord.ui.TextDisplay(
                    f"**{len(self.members)} members** · {mode_name(club.get('type') or 'Unknown')}\n"
                    f"-# Requires {club.get('requiredTrophies', 0):,} trophies"
                ),
                discord.ui.ActionRow(members_button),
            )
        )
        self.layout(*content, subtitle=f"Club · `#{tag}`")

    async def open_members(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer(ephemeral=True, thinking=True)
        groups = {}
        for label, key in (
            ("Trophies", lambda member: -member.get("trophies", 0)),
            ("Role", lambda member: ROLE_ORDER.get(member.get("role", "member"), 9)),
            ("Name", lambda member: member.get("name", "").casefold()),
        ):
            groups[label] = [
                f"**{display_name(member.get('name') or 'Unknown')}** · {member.get('trophies', 0):,} trophies\n"
                f"-# {mode_name(member.get('role') or 'Member')} · `{member.get('tag', '?')}`"
                for member in sorted(self.members, key=key)
            ]
        card = PagedCard(
            interaction.user.id,
            self.title,
            groups,
            subtitle=f"Members · `#{self.tag}`",
            color=BS_MINT,
            empty="No members found.",
            select_label="Sort members",
        )
        await card.send(interaction, ephemeral=True)


COMMANDS = (club_cmd,)
