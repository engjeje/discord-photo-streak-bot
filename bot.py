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
    e.add_field(name='♡ How it works', value='Share a photo or video in the diary every day. Your first upload counts as one streak day; extra uploads get reactions but do not add days. Days reset at midnight, Riyadh time (UTC+3).', inline=False)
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
    print(f'Data file: {DATA_FILE.resolve()}')
    await bot.change_presence(activity=discord.Activity(type=discord.ActivityType.watching, name='our little diary ♡'))


@bot.event
async def on_message(message):
    if message.author.bot or message.guild is None:
        return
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
    if ctx.channel.id not in TARGET_CHANNEL_IDS or 'pictures-diary' not in ctx.channel.name.lower():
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
