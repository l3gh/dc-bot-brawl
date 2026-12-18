"""Private Discord schedule editor. Each edit creates a fresh draft view."""

import asyncio
import json
import os
import subprocess
import time

import discord
from discord import app_commands, ui

from brawl_api import InvalidLookup, validate_tag
from scheduled_posts import destination, load, next_run, render


def collector(action):
    if os.getenv("RANKED_TIMER_CONTROL") != "1":
        raise InvalidLookup(
            "Collector controls are not installed. See the setup guide."
        )
    try:
        return json.loads(
            subprocess.check_output(
                ["/usr/bin/sudo", "-n", "/usr/local/sbin/brawl-ranked-control", action],
                timeout=15,
                stderr=subprocess.DEVNULL,
            )
        )
    except (OSError, subprocess.SubprocessError, ValueError):
        raise InvalidLookup(
            "Cannot verify the collector. Check the timer and sudo setup."
        ) from None


async def allowed(i, user, guild, global_task=False):
    if (
        guild
        and i.guild_id == guild
        and i.user.id == user
        and i.client.test_guild_id in (None, guild)
    ) and (
        await i.client.is_owner(i.user)
        or (not global_task and i.permissions.manage_guild)
    ):
        return True
    await i.response.send_message(
        "You cannot manage this schedule here.", ephemeral=True
    )
    return False


def status(active, due):
    if not active:
        return "Paused · no next run"
    return f"Enabled · next <t:{due}:F>" if due else "Enabled · awaiting timer"


def players(post):
    values = os.getenv("RANKED_POST_TAGS", "").replace(",", " ").split()
    return list(dict.fromkeys(validate_tag(tag) for tag in values + post.tags.split()))


class Timing(ui.Modal, title="Timing"):
    def __init__(self, editor):
        super().__init__(timeout=180)
        self.editor = editor
        self.when = ui.TextInput(
            label="Minutes (5, 6, 10, 12, 15, 20 or 30)"
            if editor.global_task
            else "Daily HH:MM or every N minutes (5–10080)",
            default=str(editor.minutes) if editor.global_task else editor.post.timing,
            max_length=5,
        )
        self.add_item(self.when)
        if not editor.global_task:
            self.zone = ui.TextInput(
                label="IANA time zone for daily posts",
                default=editor.post.zone,
                max_length=64,
            )
            self.add_item(self.zone)

    async def on_submit(self, i):
        editor = self.editor
        if not await editor.interaction_check(i):
            return
        value = self.when.value.strip()
        try:
            if editor.global_task:
                if value not in ("5", "6", "10", "12", "15", "20", "30"):
                    raise InvalidLookup("Choose one of the listed intervals.")
                await editor.detail(i, minutes=int(value))
            else:
                zone = self.zone.value.strip() if ":" in value else "UTC"
                next_run(value, zone, int(time.time()))
                await editor.detail(
                    i, post=editor.post._replace(timing=value, zone=zone)
                )
        except InvalidLookup as error:
            send = i.followup.send if i.response.is_done() else i.response.send_message
            await send(str(error), ephemeral=True)


class Editor(ui.View):
    def __init__(self, i, post, global_task=False):
        super().__init__(timeout=180)
        self.user = i.user.id
        self.guild = i.guild_id
        self.post = post
        self.global_task = global_task

    async def interaction_check(self, i):
        return await allowed(i, self.user, self.guild, self.global_task)

    async def on_error(self, i, error, item):
        if not isinstance(error, InvalidLookup):
            await super().on_error(i, error, item)
        send = i.followup.send if i.response.is_done() else i.response.send_message
        await send(
            str(error)
            if isinstance(error, InvalidLookup)
            else "Schedule failed. Reopen /schedules.",
            ephemeral=True,
        )

    def button(self, label, callback, *, disabled=False):
        button = ui.Button(
            label=label,
            row=0,
            disabled=disabled,
            style=discord.ButtonStyle.primary
            if label == "Save"
            else discord.ButtonStyle.secondary,
        )
        button.callback = callback
        self.add_item(button)

    async def menu(self, i):
        if not i.response.is_done():
            await i.response.defer()
        post = await asyncio.to_thread(load, self.guild)
        view = Editor(i, post)
        view.button("Ranked graphs", view.detail)
        text = f"**Server · Ranked graphs**\n{status(bool(post.due), post.due)}"
        if await i.client.is_owner(i.user):
            try:
                state = await asyncio.to_thread(collector, "status")
                summary = status(state["active"], state["due"])
                view.button("Collect Elo", view.open_global)
            except InvalidLookup as error:
                summary = str(error)
            text += f"\n**Global · Collect Ranked Elo**\n{summary}"
        await i.edit_original_response(content=text, view=view)

    async def open_global(self, i):
        if await allowed(i, self.user, self.guild, True):
            await Editor(i, self.post, True).detail(i)

    async def timing(self, i):
        await i.response.send_modal(Timing(self))

    async def detail(self, i, *, post=None, minutes=None, previewed=False, notice=""):
        if not i.response.is_done():
            await i.response.defer()
        post = post or self.post
        view = Editor(i, post, self.global_task)
        view.button("Timing", view.timing)
        if self.global_task:
            state = await asyncio.to_thread(collector, "status")
            view.minutes = minutes or state["minutes"]
            active = state["active"]
            view.active = active
            text = f"**Global · Collect Ranked Elo**\n{status(active, state['due'])}\nInterval · {view.minutes} minutes"
            view.button("Run now", view.run)
            view.button("Save", view.save, disabled=view.minutes == state["minutes"])
        else:
            active = bool(post.due)
            timing = (
                f"Daily {post.timing} {post.zone}"
                if ":" in post.timing
                else f"Every {post.timing} minutes"
            )
            channel = f"<#{post.channel}>" if post.channel else "Choose a channel"
            text = f"**Server · Ranked graphs**\nSaved schedule · {status(active, post.due)}\n{timing} · {channel}\nGraphs · {post.tags or 'Choose players'}"
            tags = players(post)
            if 1 <= len(tags) <= 25:
                select = ui.Select(
                    placeholder="Attachments · player graphs",
                    row=1,
                    options=[
                        discord.SelectOption(
                            label="#" + tag, value=tag, default=tag in post.tags.split()
                        )
                        for tag in tags
                    ],
                    max_values=min(10, len(tags)),
                )

                async def attachments(i):
                    if not 1 <= len(select.values) <= 10 or not set(
                        select.values
                    ).issubset(tags):
                        raise InvalidLookup("Select 1–10 listed players.")
                    await view.detail(
                        i, post=post._replace(tags=" ".join(select.values))
                    )

                select.callback = attachments
                view.add_item(select)
            else:
                text += "\nConfigure 1–25 tracked tags in RANKED_POST_TAGS."
            picker = ui.ChannelSelect(
                placeholder="Channel", channel_types=[discord.ChannelType.text], row=2
            )

            async def choose(i):
                draft = post._replace(channel=picker.values[0].id)
                destination(i.client, draft)
                await view.detail(i, post=draft)

            picker.callback = choose
            view.add_item(picker)
            view.previewed = previewed
            view.button(
                "Preview", view.preview, disabled=not post.tags or not post.channel
            )
            view.button("Save", view.save, disabled=not previewed)
            if not post.revision:
                text += "\nPreview then Save to enable."
        if self.global_task or post.revision:
            view.button("Pause" if active else "Resume", view.toggle)
        view.button("Back", view.menu)
        await i.edit_original_response(content=text + "\n" + notice, view=view)

    async def preview(self, i):
        await i.response.defer()
        if not self.post.tags:
            raise InvalidLookup("Select player attachments first.")
        destination(i.client, self.post)
        message = await render(i.client.session, self.post)
        await i.followup.send(**message, ephemeral=True)
        await self.detail(i, previewed=True)

    async def save(self, i):
        await i.response.defer()
        if self.global_task:
            await asyncio.to_thread(collector, str(self.minutes))
            await self.detail(i, notice="Saved.")
        elif self.previewed:
            destination(i.client, self.post)
            post = await asyncio.to_thread(
                self.post.save, not self.post.revision or bool(self.post.due)
            )
            await self.detail(i, post=post, notice="Saved.")

    async def toggle(self, i):
        await i.response.defer()
        if self.global_task:
            await asyncio.to_thread(collector, "pause" if self.active else "resume")
            await self.detail(i)
        else:
            saved = await asyncio.to_thread(load, self.guild)
            if saved.revision != self.post.revision:
                raise InvalidLookup("Schedule changed. Reopen /schedules.")
            if not saved.due:
                destination(i.client, saved)
            post = await asyncio.to_thread(saved.save, not saved.due)
            await self.detail(
                i, post=post, notice="Updated saved schedule. Draft discarded."
            )

    async def run(self, i):
        await i.response.defer()
        await asyncio.to_thread(collector, "run")
        await self.detail(i, minutes=self.minutes, notice="Collection requested.")


@app_commands.command(name="schedules", description="Manage scheduled Ranked graphs")
@app_commands.guild_only()
async def schedules_cmd(interaction: discord.Interaction):
    if await allowed(interaction, interaction.user.id, interaction.guild_id):
        await interaction.response.defer(ephemeral=True)
        await Editor(interaction, None).menu(interaction)
