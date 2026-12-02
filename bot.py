
import json
import os
from pathlib import Path
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import discord
from discord.ext import commands

TOKEN = os.getenv("DISCORD_TOKEN", "").strip()

TARGET_CHANNEL_IDS = {
    1397093836865671319,
    1488315991178874880,
}

REACTION_EMOJI = os.getenv("REACTION_EMOJI", "🔥")
TIMEZONE_NAME = os.getenv("TIMEZONE_NAME", "Asia/Riyadh")
PREFIX = os.getenv("PREFIX", "!")
DATA_FILE = Path(os.getenv("STREAK_DATA_FILE", "streaks.json"))

intents = discord.Intents.default()
intents.message_content = True

bot = commands.Bot(
    command_prefix=PREFIX,
    intents=intents,
    allowed_mentions=discord.AllowedMentions.none()
)


# ─────── Data storage ───────

def load_data():
    if not DATA_FILE.exists():
        return {}

    try:
        with DATA_FILE.open("r", encoding="utf-8") as f:
            return json.load(f)
    except (json.JSONDecodeError, OSError) as exc:
        raise RuntimeError(
            f"Unable to read streak data: {DATA_FILE}"
        ) from exc


def save_data(data):
    DATA_FILE.parent.mkdir(parents=True, exist_ok=True)

    temp_file = DATA_FILE.with_suffix(".json.tmp")

    with temp_file.open("w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
        f.flush()
        os.fsync(f.fileno())

    temp_file.replace(DATA_FILE)


def now_local():
    return datetime.now(ZoneInfo(TIMEZONE_NAME))


def get_record(data, user_id):
    key = str(user_id)

    if key not in data:
        data[key] = {
            "streak": 0,
            "longest": 0,
            "last_date": None,
        }

    return data[key]


def current_streak(record):
    today = now_local().date()
    yesterday = today - timedelta(days=1)

    if record.get("last_date") in (
        today.isoformat(),
        yesterday.isoformat(),
    ):
        return record.get("streak", 0)

    return 0


# ─────── Image detection ───────

def is_image_attachment(att):
    if att.content_type and att.content_type.startswith("image/"):
        return True

    return att.filename.lower().endswith((
        ".png",
        ".jpg",
        ".jpeg",
        ".gif",
        ".webp",
        ".bmp",
        ".tiff",
        ".heic",
    ))


def message_has_image(message):
    return any(
        is_image_attachment(att)
        for att in message.attachments
    )


# ─────── Bot status ───────

@bot.event
async def on_ready():
    print(f"Logged in as {bot.user}")
    print(f"Watching channels: {sorted(TARGET_CHANNEL_IDS)}")
    print(f"Data file: {DATA_FILE.resolve()}")

    await bot.change_presence(
        activity=discord.Activity(
            type=discord.ActivityType.watching,
            name="our little diary ♡"
        )
    )


# ─────── Automatic photo streak ───────

@bot.event
async def on_message(message):
    if message.author.bot:
        return

    if (
        message.channel.id in TARGET_CHANNEL_IDS
        and message_has_image(message)
    ):
        data = load_data()
        record = get_record(data, message.author.id)

        today = now_local().date()
        yesterday = today - timedelta(days=1)

        last_date = record["last_date"]

        if last_date != today.isoformat():

            if last_date == yesterday.isoformat():
                record["streak"] += 1
            else:
                record["streak"] = 1

            record["last_date"] = today.isoformat()

            record["longest"] = max(
                record["longest"],
                record["streak"]
            )

            save_data(data)

            streak_days = record["streak"]

            try:
                await message.add_reaction(REACTION_EMOJI)
            except discord.HTTPException as exc:
                print(f"Reaction failed: {exc}")

            embed = discord.Embed(
                title="୨୧ Photo Streak ♡",
                description=(
                    f"♡ **{message.author.display_name}**, "
                    "your little streak is growing!\n\n"
                    f"🔥 **{streak_days} "
                    f"{'day' if streak_days == 1 else 'days'}**\n\n"
                    "Keep our little diary glowing! ♡"
                ),
                color=0xF4B8D0
            )

            embed.set_thumbnail(
                url=message.author.display_avatar.url
            )

            embed.set_footer(
                text="little bemo ♡"
            )

            try:
                await message.reply(
                    embed=embed,
                    mention_author=False
                )
            except discord.HTTPException as exc:
                print(f"Streak reply failed: {exc}")

    await bot.process_commands(message)


# ─────── Personal streak ───────

@bot.command(name="streak")
async def streak(
    ctx: commands.Context,
    member: discord.Member | None = None
):
    member = member or ctx.author

    data = load_data()
    record = get_record(data, member.id)

    active_days = current_streak(record)

    embed = discord.Embed(
        title=f"୨୧ {member.display_name}'s Streak ♡",
        color=0xF4B8D0
    )

    embed.set_thumbnail(
        url=member.display_avatar.url
    )

    embed.add_field(
        name="🔥 Current streak",
        value=f"**{active_days} days**",
        inline=True
    )

    embed.add_field(
        name="🏆 Longest streak",
        value=f"**{record['longest']} days**",
        inline=True
    )

    embed.add_field(
        name="♡ Last counted day",
        value=record["last_date"] or "Never",
        inline=False
    )

    embed.set_footer(
        text="Every little memory counts ♡"
    )

    await ctx.send(embed=embed)


# ─────── Leaderboard ───────

@bot.command(name="leaderboard", aliases=["lb"])
async def leaderboard(ctx: commands.Context):

    if ctx.guild is None:
        await ctx.send("This command only works inside a server.")
        return

    data = load_data()

    if not data:
        await ctx.send("♡ No little streaks recorded yet!")
        return

    sorted_users = sorted(
        data.items(),
        key=lambda item: (
            current_streak(item[1]),
            item[1].get("longest", 0),
        ),
        reverse=True
    )

    lines = []
    medals = ["🥇", "🥈", "🥉"]

    for user_id, record in sorted_users:

        try:
            member = ctx.guild.get_member(int(user_id))

            if member is None:
                member = await ctx.guild.fetch_member(int(user_id))

        except discord.HTTPException:
            continue

        index = len(lines) + 1

        rank = (
            medals[index - 1]
            if index <= 3
            else f"**{index}.**"
        )

        lines.append(
            f"{rank} **{member.display_name}**\n"
            f"🔥 {current_streak(record)} days"
            f" · Best: {record.get('longest', 0)}\n"
        )

        if len(lines) == 10:
            break

    embed = discord.Embed(
        title="୨୧ Our Little Streak Stars ♡",
        description="\n".join(lines) or "No members recorded yet.",
        color=0xF4B8D0
    )

    embed.set_footer(
        text="Keep making beautiful memories ♡"
    )

    await ctx.send(embed=embed)


# ─────── Start bot ───────

if not TOKEN:
    raise RuntimeError("DISCORD_TOKEN is missing.")

if not TARGET_CHANNEL_IDS:
    raise RuntimeError("TARGET_CHANNEL_IDS is missing.")

bot.run(TOKEN)
