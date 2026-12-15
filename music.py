"""Bemos music commands. Only the primary Discord bot loads this cog."""
import asyncio
import logging
import re
from urllib.parse import urlsplit

import discord
from discord import app_commands
from discord.ext import commands
import wavelink

log = logging.getLogger(__name__)
COMMAND_CHANNEL = 1325325734868291648
HOME_CHANNEL = 1485764684735844402
COLOR = 0xF4B8D0
SOURCES = ("ytmsearch", "ytsearch", "scsearch", "spsearch", "dzsearch", "amsearch")
LINK_DOMAINS = ("youtube.com", "youtu.be", "soundcloud.com", "spotify.com", "deezer.com", "deezer.page.link", "music.apple.com", "tidal.com", "bandcamp.com")


def card(title, text):
    e = discord.Embed(title=title, description=text, color=COLOR)
    e.set_footer(text="little bemo music ♡")
    return e


def label(track):
    return discord.utils.escape_markdown(f"{track.title} — {track.author}")[:240]


def allowed_link(query):
    try:
        u = urlsplit(query)
        host = (u.hostname or "").lower()
        return (u.scheme == "https" and not u.username and not u.password
                and u.port in (None, 443)
                and any(host == d or host.endswith("." + d) for d in LINK_DOMAINS))
    except ValueError:
        return False


async def search(node, query, *, suggestions=False):
    query = query.strip()[:500]
    if not query:
        return []
    if "://" in query:
        if not allowed_link(query):
            return []
        try:
            result = await asyncio.wait_for(wavelink.Pool.fetch_tracks(query, node=node), 7)
            return list(result.tracks if isinstance(result, wavelink.Playlist) else result)[:50]
        except Exception as exc:
            log.info("Music link lookup failed: %s", type(exc).__name__)
            return []

    async def one(source):
        try:
            results = await asyncio.wait_for(
                wavelink.Pool.fetch_tracks(f"{source}:{query}", node=node),
                1.9 if suggestions else 6,
            )
            return list(results.tracks if isinstance(results, wavelink.Playlist) else results)[:8]
        except Exception:
            return []

    groups = await asyncio.gather(*(one(s) for s in SOURCES))
    seen = set()
    merged = []
    for i in range(8):
        for group in groups:
            if len(group) <= i:
                continue
            track = group[i]
            key = (re.sub(r"\W", "", track.title.casefold()),
                   re.sub(r"\W", "", track.author.casefold()))
            if key not in seen:
                seen.add(key)
                merged.append(track)
    return merged


class Music(commands.Cog):
    def __init__(self, bot, pool):
        self.bot = bot
        self.pool = pool
        self.actions = asyncio.Lock()
        self.suggestion_slots = asyncio.Semaphore(3)

    async def interaction_check(self, interaction):
        if interaction.guild is None or interaction.channel_id != COMMAND_CHANNEL:
            await interaction.response.send_message(
                f"♡ Please use music commands in <#{COMMAND_CHANNEL}>.", ephemeral=True)
            return False
        return True

    async def cog_app_command_error(self, interaction, error):
        log.warning("Music command failed: %s", type(getattr(error, "original", error)).__name__)
        message = "♡ Music is temporarily unavailable. Please try again shortly."
        if interaction.response.is_done():
            await interaction.followup.send(message, ephemeral=True)
        else:
            await interaction.response.send_message(message, ephemeral=True)

    def voice(self, interaction):
        state = getattr(interaction.user, "voice", None)
        channel = state.channel if state else None
        return channel if isinstance(channel, discord.VoiceChannel) else None

    async def require_voice(self, interaction):
        channel = self.voice(interaction)
        if not channel:
            await interaction.followup.send("♡ Join a voice channel first.", ephemeral=True)
        return channel

    @app_commands.command(name="play", description="Play a song by name or supported link")
    @app_commands.describe(song="Song name, artist, or music link")
    async def play(self, interaction: discord.Interaction, song: str):
        await interaction.response.defer(thinking=True)
        channel = await self.require_voice(interaction)
        if not channel:
            return
        node = self.pool.search_node()
        if node is None:
            await interaction.followup.send("♡ Music engine is currently offline.")
            return
        tracks = await search(node, song)
        if not tracks:
            await interaction.followup.send("♡ No available tracks found. Try another name or supported link.")
            return
        if not allowed_link(song.strip()):
            tracks = tracks[:1]
        async with self.actions:
            if self.voice(interaction) != channel:
                await interaction.followup.send("♡ Your voice channel changed. Please try again.", ephemeral=True)
                return
            try:
                player = await self.pool.acquire(channel)
            except RuntimeError as exc:
                await interaction.followup.send(str(exc), ephemeral=True)
                return
            if len(player.queue) + len(tracks) > 100:
                await interaction.followup.send("♡ The queue is full (100 songs maximum).", ephemeral=True)
                return
            if not player.playing:
                first, *rest = tracks
                await player.play(first, paused=False, populate=player.autoplay == wavelink.AutoPlayMode.enabled)
                for track in rest:
                    await player.queue.put_wait(track)
                e = card("୨୧ Now playing ♡", label(first))
            else:
                for track in tracks:
                    await player.queue.put_wait(track)
                e = card("୨୧ Added to queue ♡", label(tracks[0]) if len(tracks) == 1 else f"{len(tracks)} songs added.")
        e.add_field(name="Voice channel", value=channel.mention)
        await interaction.followup.send(embed=e)

    @play.autocomplete("song")
    async def song_autocomplete(self, interaction: discord.Interaction, current: str):
        if interaction.channel_id != COMMAND_CHANNEL or len(current.strip()) < 2:
            return []
        node = self.pool.search_node()
        if node is None or self.suggestion_slots.locked():
            return []
        async with self.suggestion_slots:
            try:
                tracks = await asyncio.wait_for(search(node, current, suggestions=True), 2.3)
            except Exception:
                return []
        choices = []
        for t in tracks:
            uri = t.uri or ""
            value = uri if len(uri) <= 100 and allowed_link(uri) else f"{t.title} {t.author}"[:100]
            name = f"{t.title} — {t.author}"[:100]
            if value and not any(c.value == value for c in choices):
                choices.append(app_commands.Choice(name=name, value=value))
        return choices[:15]

    @app_commands.command(name="summon", description="Bring an available Bemos into your voice channel")
    async def summon(self, interaction: discord.Interaction):
        await interaction.response.defer(thinking=True)
        channel = await self.require_voice(interaction)
        if not channel:
            return
        try:
            async with self.actions:
                await self.pool.acquire(channel)
        except RuntimeError as exc:
            await interaction.followup.send(str(exc), ephemeral=True)
            return
        await interaction.followup.send(embed=card("୨୧ Bemos is here ♡", channel.mention))

    async def player_for(self, interaction):
        channel = await self.require_voice(interaction)
        if channel is None:
            return None
        player = self.pool.in_channel(channel.id)
        if player is None:
            await interaction.followup.send("♡ No Bemos is connected to your voice channel.", ephemeral=True)
        return player

    @app_commands.command(name="queue", description="Show the queue in your voice channel")
    async def queue(self, interaction: discord.Interaction):
        await interaction.response.defer(thinking=True)
        p = await self.player_for(interaction)
        if p is not None:
            rows = [f"**Now:** {label(p.current)}" if p.current else "Nothing playing."]
            rows += [f"{i}. {label(t)}" for i, t in enumerate(list(p.queue)[:10], 1)]
            await interaction.followup.send(embed=card("୨୧ Music queue ♡", "\n".join(rows)))

    @app_commands.command(name="nowplaying", description="Show the current song")
    async def nowplaying(self, interaction: discord.Interaction):
        await interaction.response.defer(thinking=True)
        p = await self.player_for(interaction)
        if p is not None:
            await interaction.followup.send(embed=card("୨୧ Now playing ♡", label(p.current) if p.current else "Nothing playing."))

    @app_commands.command(name="pause", description="Pause music in your voice channel")
    async def pause(self, interaction: discord.Interaction):
        await interaction.response.defer(thinking=True)
        p = await self.player_for(interaction)
        if p is not None:
            await p.pause(True)
            await interaction.followup.send("♡ Paused.")

    @app_commands.command(name="resume", description="Resume music in your voice channel")
    async def resume(self, interaction: discord.Interaction):
        await interaction.response.defer(thinking=True)
        p = await self.player_for(interaction)
        if p is not None:
            await p.pause(False)
            await interaction.followup.send("♡ Resumed.")

    @app_commands.command(name="skip", description="Skip the current song")
    async def skip(self, interaction: discord.Interaction):
        await interaction.response.defer(thinking=True)
        p = await self.player_for(interaction)
        if p is not None:
            await p.skip(force=True)
            await interaction.followup.send("♡ Skipped.")

    @app_commands.command(name="stop", description="Stop music and clear the queue")
    async def stop(self, interaction: discord.Interaction):
        await interaction.response.defer(thinking=True)
        p = await self.player_for(interaction)
        if p is not None:
            async with self.actions:
                p.autoplay = wavelink.AutoPlayMode.partial
                p.queue.reset()
                p.auto_queue.reset()
                await p.skip(force=True)
            await interaction.followup.send("♡ Stopped and cleared the queue.")

    @app_commands.command(name="volume", description="Set music volume between 0 and 100")
    async def volume(self, interaction: discord.Interaction, level: app_commands.Range[int, 0, 100]):
        await interaction.response.defer(thinking=True)
        p = await self.player_for(interaction)
        if p is not None:
            await p.set_volume(level)
            await interaction.followup.send(f"♡ Volume: {level}%")

    @app_commands.command(name="autoplay", description="Enable or disable automatic song recommendations")
    async def autoplay(self, interaction: discord.Interaction, enabled: bool):
        await interaction.response.defer(thinking=True)
        p = await self.player_for(interaction)
        if p is not None:
            p.autoplay = wavelink.AutoPlayMode.enabled if enabled else wavelink.AutoPlayMode.partial
            if enabled and p.current:
                await p.play(p.current, start=p.position, paused=p.paused, populate=True)
            if not enabled:
                p.auto_queue.clear()
            await interaction.followup.send(f"♡ Autoplay {'enabled' if enabled else 'disabled'}.")

    @app_commands.command(name="loop", description="Choose song, queue, or no repeat")
    @app_commands.choices(mode=[app_commands.Choice(name="Off", value="off"), app_commands.Choice(name="Song", value="song"), app_commands.Choice(name="Queue", value="queue")])
    async def loop(self, interaction: discord.Interaction, mode: app_commands.Choice[str]):
        await interaction.response.defer(thinking=True)
        p = await self.player_for(interaction)
        if p is not None:
            p.queue.mode = {"off": wavelink.QueueMode.normal, "song": wavelink.QueueMode.loop, "queue": wavelink.QueueMode.loop_all}[mode.value]
            await interaction.followup.send(f"♡ Repeat: {mode.name}.")

    @app_commands.command(name="shuffle", description="Shuffle the current queue")
    async def shuffle(self, interaction: discord.Interaction):
        await interaction.response.defer(thinking=True)
        p = await self.player_for(interaction)
        if p is not None:
            p.queue.shuffle()
            await interaction.followup.send("♡ Queue shuffled.")

    @app_commands.command(name="leave", description="Release an extra Bemos from your voice channel")
    async def leave(self, interaction: discord.Interaction):
        await interaction.response.defer(thinking=True)
        channel = await self.require_voice(interaction)
        if channel is None:
            return
        if channel.id == HOME_CHANNEL:
            await interaction.followup.send("♡ Bemos stays in the main music room. Use /stop instead.", ephemeral=True)
            return
        async with self.actions:
            p = self.pool.in_channel(channel.id)
            if p is not None:
                await p.disconnect()
        await interaction.followup.send("♡ The extra Bemos is available again." if p is not None else "♡ No Bemos is here.")
