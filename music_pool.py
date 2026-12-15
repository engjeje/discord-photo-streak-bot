"""Independent voice clients for Bemos. Only the primary bot handles streaks."""
import asyncio
from functools import partial
import logging
import os
import time

import aiohttp
import discord
import wavelink

log = logging.getLogger(__name__)
HOME_CHANNEL = 1485764684735844402


class MusicPool:
    def __init__(self, primary):
        self.primary = primary
        self.clients = [primary]
        self.tokens = []
        self.nodes = {}
        self.tasks = []
        self.lock = asyncio.Lock()
        self.empty_since = {}
        self.home_guild_id = None
        self.started = False
        for key in ('DISCORD_TOKEN_2', 'DISCORD_TOKEN_3'):
            token = os.getenv(key, '').strip()
            if not token:
                log.warning('Music worker is not configured: %s', key)
                continue
            intents = discord.Intents.none()
            intents.guilds = True
            intents.voice_states = True
            client = discord.Client(intents=intents,
                                    allowed_mentions=discord.AllowedMentions.none())
            self.clients.append(client)
            self.tokens.append((client, token))

    def start(self):
        if self.started:
            return
        self.started = True
        for client, token in self.tokens:
            self.tasks.append(asyncio.create_task(self._run_worker(client, token)))
        for index, client in enumerate(self.clients, 1):
            self.tasks.append(asyncio.create_task(self._maintain_node(client, index)))
        self.tasks.append(asyncio.create_task(self._maintain_rooms()))

    async def _run_worker(self, client, token):
        try:
            await client.start(token, reconnect=True)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            log.error('Music worker login stopped: %s', type(exc).__name__)

    def _node_ready(self, client):
        node = self.nodes.get(client)
        return node if node and node.status == wavelink.NodeStatus.CONNECTED else None

    def search_node(self):
        for client in self.clients:
            node = self._node_ready(client)
            if node:
                return node
        return None

    async def _maintain_node(self, client, index):
        # Each Discord identity needs its own Lavalink session.
        await client.wait_until_ready()
        host = os.getenv('LAVALINK_HOST', '').strip()
        password = os.getenv('LAVALINK_PASSWORD', '')
        port = os.getenv('LAVALINK_PORT', '443').strip()
        ssl = os.getenv('LAVALINK_SSL', 'true').lower() == 'true'
        if not host or not password or not ssl:
            log.warning('Music engine missing settings or TLS; streak bot remains active')
            return
        uri = f'https://{host}:{port}'
        delay = 60
        # Stagger workers to avoid a burst of requests to a shared node.
        await asyncio.sleep((index - 1) * 5)
        while not client.is_closed():
            node = None
            try:
                async with aiohttp.ClientSession(
                    timeout=aiohttp.ClientTimeout(total=15, connect=10)
                ) as session:
                    try:
                        # Read-only REST check before opening the WebSocket.
                        async with session.get(f'{uri}/v4/info',
                                               headers={'Authorization': password},
                                               allow_redirects=False) as response:
                            if response.status != 200:
                                raise RuntimeError(f'Lavalink REST HTTP {response.status}')
                            info = await response.json()
                            version = info.get('version', {}).get('semver', 'unknown')
                            log.info('Music node %s REST OK: Lavalink %s', index, version)
                        node = wavelink.Node(identifier=f'bemos-{index}', uri=uri,
                                             password=password, client=client,
                                             session=session, retries=2,
                                             inactive_player_timeout=None,
                                             inactive_channel_tokens=None)
                        self.nodes[client] = node
                        await asyncio.wait_for(wavelink.Pool.connect(nodes=[node], client=client), 45)
                        # Ready is asynchronous; give the WebSocket handshake time to finish.
                        for _ in range(15):
                            if node.status == wavelink.NodeStatus.CONNECTED:
                                break
                            await asyncio.sleep(1)
                        if node.status != wavelink.NodeStatus.CONNECTED:
                            raise RuntimeError(f'WebSocket {node.status.name}')
                        log.info('Music node %s: CONNECTED', index)
                        delay = 60
                        while not client.is_closed():
                            await asyncio.sleep(20)
                            if node.status != wavelink.NodeStatus.CONNECTED:
                                # Let Wavelink attempt recovery before replacing the session.
                                await asyncio.sleep(45)
                                if node.status != wavelink.NodeStatus.CONNECTED:
                                    raise RuntimeError(f'WebSocket {node.status.name}')
                    finally:
                        self.nodes.pop(client, None)
                        if node is not None:
                            try:
                                await node.close(eject=True)
                            except Exception as exc:
                                log.warning('Music node %s cleanup: %s', index, type(exc).__name__)
                        # The async context closes the HTTP session even on timeout.
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                log.warning('Music node %s failed: %s (%s); retry in %ss',
                            index, type(exc).__name__, exc, delay)
            if not client.is_closed():
                await asyncio.sleep(delay)
                delay = min(delay * 2, 300)

    def in_channel(self, channel_id):
        for client in self.clients:
            for player in client.voice_clients:
                if (isinstance(player, wavelink.Player) and player.connected
                        and player.channel and player.channel.id == channel_id
                        and self._node_ready(client)):
                    return player
        return None

    async def _join(self, client, channel):
        # Resolve the channel from this worker's cache, not the primary's cache.
        own = client.get_channel(channel.id)
        node = self._node_ready(client)
        if not isinstance(own, discord.VoiceChannel) or not node:
            raise RuntimeError('♡ This Bemos is not available yet.')
        existing = own.guild.voice_client
        if existing:
            if (isinstance(existing, wavelink.Player) and existing.connected
                    and existing.channel.id == own.id):
                return existing
            if existing.is_connected() if hasattr(existing, 'is_connected') else getattr(existing, 'connected', False):
                raise RuntimeError('♡ This Bemos is busy in another room.')
            await existing.disconnect(force=True)
        try:
            player = await own.connect(cls=partial(wavelink.Player, nodes=[node]),
                                       timeout=15, reconnect=True, self_deaf=True)
            player.autoplay = wavelink.AutoPlayMode.partial
            await player.set_volume(80)
            return player
        except Exception as exc:
            log.warning('Voice connection failed: %s', type(exc).__name__)
            stale = own.guild.voice_client
            if stale:
                try:
                    await stale.disconnect(force=True)
                except Exception:
                    pass
            raise RuntimeError('♡ Could not connect to the voice room. Check permissions and music engine.') from exc

    async def acquire(self, channel):
        async with self.lock:
            if self.home_guild_id is None:
                home = self.primary.get_channel(HOME_CHANNEL)
                if isinstance(home, discord.VoiceChannel):
                    self.home_guild_id = home.guild.id
            if channel.guild.id != self.home_guild_id:
                raise RuntimeError('♡ Music is only enabled in our server.')
            current = self.in_channel(channel.id)
            if current:
                return current
            if channel.id == HOME_CHANNEL:
                return await self._join(self.primary, channel)
            # Never allocate the primary to an extra room.
            available = False
            for worker in self.clients[1:]:
                if not worker.is_ready() or not self._node_ready(worker):
                    continue
                own = worker.get_channel(channel.id)
                if not isinstance(own, discord.VoiceChannel):
                    continue
                if own.guild.voice_client is not None:
                    continue
                available = True
                try:
                    return await self._join(worker, channel)
                except RuntimeError:
                    continue
            if available:
                raise RuntimeError('♡ An extra Bemos could not join. Check its voice permissions.')
            raise RuntimeError('♡ Both extra Bemos are busy or offline. The main Bemos stays in the music room.')

    async def _maintain_rooms(self):
        await self.primary.wait_until_ready()
        while not self.primary.is_closed():
            try:
                async with self.lock:
                    home = self.primary.get_channel(HOME_CHANNEL)
                    if isinstance(home, discord.VoiceChannel):
                        self.home_guild_id = home.guild.id
                        if self._node_ready(self.primary) and not self.in_channel(HOME_CHANNEL):
                            existing = home.guild.voice_client
                            if existing:
                                # Return primary after a manual move or stale connection.
                                await existing.disconnect(force=True)
                            try:
                                await self._join(self.primary, home)
                                log.info('Primary Bemos joined the main music room')
                            except RuntimeError:
                                pass
                    for worker in self.clients[1:]:
                        if not worker.is_ready():
                            continue
                        for player in list(worker.voice_clients):
                            if not isinstance(player, wavelink.Player) or not player.channel:
                                continue
                            channel = player.channel
                            key = (worker, channel.id)
                            if any(not member.bot for member in channel.members):
                                self.empty_since.pop(key, None)
                            elif time.monotonic() - self.empty_since.setdefault(key, time.monotonic()) >= 60:
                                await player.disconnect()
                                self.empty_since.pop(key, None)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                log.warning('Music room maintenance: %s', type(exc).__name__)
            await asyncio.sleep(15)

    async def close(self):
        for task in self.tasks:
            task.cancel()
        await asyncio.gather(*self.tasks, return_exceptions=True)
        try:
            await wavelink.Pool.close()
        finally:
            for worker in self.clients[1:]:
                await worker.close()
