import json
import os
from pathlib import Path
from datetime import datetime, timedelta, time, date
from zoneinfo import ZoneInfo

import discord
from discord.ext import commands

TOKEN = os.getenv('DISCORD_TOKEN', '').strip()
TARGET_CHANNEL_IDS = {1397093836865671319, 1488315991178874880}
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
