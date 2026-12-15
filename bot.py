import json
import os
from pathlib import Path
from datetime import datetime, timedelta, time, date
from zoneinfo import ZoneInfo

import discord
from discord.ext import commands

TOKEN = os.getenv('DISCORD_TOKEN', '').strip()
TARGET_CHANNEL_IDS = {1397093836865671319}
VIDEO_CHANNEL_ID = 1397093774915665990
VIDEO_EMOJIS = (
    '<a:1ggBun_j:1516904182937026661>',
    '<a:freakedcat_j:1526946817168642130>',
    '<:6yayJuni_jNF2U:1500662911394254910>',
)
TZ = ZoneInfo(os.getenv('TIMEZONE_NAME', 'Asia/Riyadh'))
PREFIX = os.getenv('PREFIX', '!')
DATA_FILE = Path(os.getenv('STREAK_DATA_FILE', 'streaks.json'))
EMOJIS = (
    '<a:x_HeartPinkAni:1500661771646795776>',
    '<a:pink_stars_popup:1516898752525373492>',
    '<:Sakura_Celebrate:1516898739535482950>',
)
HEART, STARS, CELEBRATE = EMOJIS
COLOR = 0xF4B8D0
intents = discord.Intents.default()
intents.message_content = True
bot = commands.Bot(command_prefix=PREFIX, intents=intents, allowed_mentions=discord.AllowedMentions.none())


def load_data():
    if not DATA_FILE.exists():
        return {}
    with DATA_FILE.open(encoding='utf-8') as f:
        return json.load(f)


def save_data(data):
    DATA_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = DATA_FILE.with_suffix(DATA_FILE.suffix + '.tmp')
    with tmp.open('w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
        f.flush()
        os.fsync(f.fileno())
    tmp.replace(DATA_FILE)


def get_record(data, uid):
    return data.setdefault(str(uid), {'streak': 0, 'longest': 0, 'last_date': None})


def days(n):
    return f"{n} {'day' if n == 1 else 'days'}"


def active(r, today):
    if r.get('last_date') in (today.isoformat(), (today-timedelta(days=1)).isoformat()) or r.get('bridge_date') == today.isoformat():
        return r.get('streak', 0)
    return 0


def candidate(r, now):
    # A break begins at midnight after the first entirely missed day.
    today = now.date()
    if r.get('bridge_date') == today.isoformat():
        return None
    c = r.get('restore_candidate')
    if c and now < datetime.fromisoformat(c['expires']):
        return c
    last = r.get('last_date')
    if not last or not r.get('streak') or active(r, today):
        return None
    expiry = datetime.combine(date.fromisoformat(last)+timedelta(days=4), time.min, TZ)
    if now >= expiry:
        return None
    return {'days': r['streak'], 'expires': expiry.isoformat(), 'last_date': last}


def remaining(r, now):
    return int(r.get('restore_month') != now.strftime('%Y-%m'))


def count_media(r, now):
    today = now.date()
    key = today.isoformat()
    if r.get('last_date') == key:
        return False
    if active(r, today):
        r['streak'] += 1
    else:
        c = candidate(r, now)
        if c:
            r['restore_candidate'] = c
        else:
            r.pop('restore_candidate', None)
        r['streak'] = 1
    r['last_date'] = key
    r.pop('bridge_date', None)
    r['longest'] = max(r.get('longest', 0), r['streak'])
    return True


def restore_record(r, now):
    if not remaining(r, now):
        return None, 'You have already used your restore this month. ♡'
    c = candidate(r, now)
    if not c:
        return None, 'There is no interrupted streak eligible for restore within 48 hours. ♡'
    # If a new streak already started, join the old and new counts.
    if active(r, now.date()):
        r['streak'] += c['days']
    else:
        r['streak'] = c['days']
        r['bridge_date'] = now.date().isoformat()
    r['longest'] = max(r.get('longest', 0), r['streak'])
    r['restore_month'] = now.strftime('%Y-%m')
    r.pop('restore_candidate', None)
    return r['streak'], None


def is_media(att):
    return (att.content_type or '').startswith(('image/', 'video/')) or att.filename.lower().endswith(('.png','.jpg','.jpeg','.gif','.webp','.bmp','.tiff','.heic','.avif','.mp4','.mov','.webm','.m4v','.avi','.mkv','.mpeg','.mpg','.3gp'))


def embed(title, description=None):
    e = discord.Embed(title=title, description=description, color=COLOR)
    e.set_footer(text='little bemo ♡')
    return e


async def send_streak_guide(member):
    e = embed(
        '୨୧ Welcome to our little diary ♡',
        'Your diary streak has officially started! Here is a little guide to help you keep it glowing.'
    )
    e.add_field(name='♡ How it works', value='Share a photo or video in #pictures-diary every day. Your first upload counts as one streak day; extra uploads get reactions but do not add days. Days reset at midnight, Riyadh time (UTC+3).', inline=False)
    e.add_field(name='♡ Missed a day?', value='If you miss a full day, your streak breaks. Use `!restore` in #pictures-diary within 48 hours of the break to recover your streak. You get one restore per calendar month, renewed on the first day of each month. Share a photo or video that day to keep going!', inline=False)
    e.add_field(name='♡ Your commands', value='`!streak` — View your current streak, personal best, last counted day and remaining restore.\n`!leaderboard` or `!lb` — See our top streak stars.\n`!restore` — Recover your own eligible streak in #pictures-diary.', inline=False)
    e.add_field(name='♡ A little promise', value='This guide is a one-time message. Bemo will not send you streak reminders or other automatic DMs.', inline=False)
    try:
        await member.send(embed=e)
    except discord.HTTPException as exc:
        print(f'Streak guide DM unavailable for {member.id}: {exc}')


@bot.event
async def on_ready():
    print(f'Logged in as {bot.user}; watching {sorted(TARGET_CHANNEL_IDS)}')
    print(f'Video reactions channel: {VIDEO_CHANNEL_ID}')
    print(f'Data file: {DATA_FILE.resolve()}')
    await bot.change_presence(activity=discord.Activity(type=discord.ActivityType.watching, name='our little diary ♡'))


@bot.event
async def on_message(message):
    if message.author.bot or message.guild is None:
        return
    if message.channel.id == VIDEO_CHANNEL_ID and any(is_media(a) for a in message.attachments):
        for emoji in VIDEO_EMOJIS:
            try:
                await message.add_reaction(discord.PartialEmoji.from_str(emoji))
            except discord.HTTPException as exc:
                print(f'Video reaction failed: {emoji}: {exc}')

    if message.channel.id in TARGET_CHANNEL_IDS and any(is_media(a) for a in message.attachments):
        data = load_data()
        r = get_record(data, message.author.id)
        counted = count_media(r, datetime.now(TZ))
        send_guide = counted and not r.get('guide_attempted', False)
        if send_guide:
            # Persist before sending to prevent duplicate DMs after restarts.
            r['guide_attempted'] = True
        if counted:
            save_data(data)
        for emoji in EMOJIS:
            try:
                await message.add_reaction(discord.PartialEmoji.from_str(emoji))
            except discord.HTTPException as exc:
                print(f'Reaction failed: {emoji}: {exc}')
        if counted:
            e = embed('୨୧ Diary Streak ♡', f'{HEART} **{message.author.display_name}**, your little streak is growing!\n\n{STARS} **{days(r["streak"])}**\n\nKeep our little diary glowing! ♡')
            e.set_thumbnail(url=message.author.display_avatar.url)
            try:
                await message.reply(embed=e, mention_author=False)
            except discord.HTTPException as exc:
                print(f'Streak reply failed: {exc}')
        if send_guide:
            await send_streak_guide(message.author)
    await bot.process_commands(message)


@bot.command(name='streak')
@commands.guild_only()
async def streak(ctx, member: discord.Member | None = None):
    member = member or ctx.author
    now = datetime.now(TZ)
    r = get_record(load_data(), member.id)
    e = embed(f"୨୧ {member.display_name}'s Streak ♡")
    e.set_thumbnail(url=member.display_avatar.url)
    e.add_field(name='Current streak', value=f'{HEART} **{days(active(r, now.date()))}**')
    e.add_field(name='Longest streak', value=f'{STARS} **{days(r["longest"])}**')
    e.add_field(name='Last counted day', value=r['last_date'] or 'Never', inline=False)
    e.add_field(name='Monthly restores remaining', value=f'**{remaining(r, now)}/1**', inline=False)
    await ctx.send(embed=e)


@bot.command(name='restore')
@commands.guild_only()
async def restore(ctx):
    if ctx.channel.id not in TARGET_CHANNEL_IDS:
        await ctx.send('♡ Please use !restore in pictures-diary.')
        return
    data = load_data()
    r = get_record(data, ctx.author.id)
    n, error = restore_record(r, datetime.now(TZ))
    if error:
        await ctx.send(error)
        return
    save_data(data)
    e = embed('୨୧ Streak Restored ♡', f'{CELEBRATE} Everyone deserves a little second chance!\n\n{STARS} **{days(n)} restored**\n\nMonthly restores remaining: **0/1**\nShare a little memory today to keep your streak going! ♡')
    e.set_thumbnail(url=ctx.author.display_avatar.url)
    await ctx.send(embed=e)


@bot.command(name='leaderboard', aliases=['lb'])
@commands.guild_only()
async def leaderboard(ctx):
    today = datetime.now(TZ).date()
    entries = sorted(load_data().items(), key=lambda item: (active(item[1], today), item[1].get('longest', 0)), reverse=True)
    lines = []
    for uid, r in entries:
        try:
            member = ctx.guild.get_member(int(uid)) or await ctx.guild.fetch_member(int(uid))
        except discord.HTTPException:
            continue
        rank = len(lines)+1
        medal = ('🥇','🥈','🥉')[rank-1] if rank <= 3 else f'**{rank}.**'
        lines.append(f'{medal} **{member.display_name}**\n{HEART} {days(active(r, today))} · Best: {days(r.get("longest", 0))}')
        if rank == 10:
            break
    await ctx.send(embed=embed('୨୧ Our Little Streak Stars ♡', '\n\n'.join(lines) or 'No little streaks recorded yet!'))


import asyncio
import logging


async def main():
    logging.basicConfig(level=logging.INFO)
    pool = None
    synced = False

    async with bot:
        try:
            from music import Music
            from music_pool import MusicPool, HOME_CHANNEL

            pool = MusicPool(bot)
            await bot.add_cog(Music(bot, pool))

            async def music_ready():
                nonlocal synced
                pool.start()

                if not synced:
                    home = bot.get_channel(HOME_CHANNEL)
                    if home is not None:
                        try:
                            bot.tree.copy_global_to(guild=home.guild)
                            await bot.tree.sync(guild=home.guild)
                            synced = True
                            print("Bemos music commands ready.")
                        except Exception:
                            logging.exception("Music command sync failed")

            bot.add_listener(music_ready, "on_ready")

        except Exception:
            logging.exception("Music setup failed; streak system remains active")

        try:
            await bot.start(TOKEN)
        finally:
            if pool is not None:
                await pool.close()


if __name__ == '__main__':
    if not TOKEN:
        raise RuntimeError('DISCORD_TOKEN is missing.')
    asyncio.run(main())
