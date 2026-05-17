import discord
import os
from dotenv import load_dotenv
from discord.ext import commands

load_dotenv()

intents = discord.Intents.default()
intents.members = True

bot = commands.Bot(command_prefix="!", intents=intents)

WELCOMER_TOKEN:     str = os.getenv("WELCOMER_TOKEN", "")
WELCOME_CHANNEL_ID: int = int(os.getenv("WELCOME_CHANNEL_ID", 0))

async def update_status(count: int):
    await bot.change_presence(
        activity=discord.Activity(
            type=discord.ActivityType.custom,
            name=f"L-Suite | {count} members greeted here already"
        )
    )

@bot.event
async def on_ready():
    print(f"Logged in as {bot.user} ({bot.user.id})")
    guild = discord.utils.get(bot.guilds)
    await update_status(guild.member_count)

@bot.event
async def on_member_join(member: discord.Member):
    channel = member.guild.get_channel(WELCOME_CHANNEL_ID)
    if channel is None:
        print("you forgot the wlc channel id in .env")
        return

    embed = discord.Embed(
        title="Welcome!",
        description=f"Hey {member.mention}, welcome to **{member.guild.name}**!",
        color=2067276,
    )
    embed.set_thumbnail(url=member.display_avatar.url)
    embed.set_footer(text=f"Member #{member.guild.member_count}")
    await channel.send(embed=embed)
    print("welcomed someone!")
    await update_status(member.guild.member_count)

bot.run(WELCOMER_TOKEN)