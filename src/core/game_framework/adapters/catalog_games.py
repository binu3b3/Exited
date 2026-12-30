"""Declarative catalog of 25+ popular online PC games (1 line per game to extend!)."""
from __future__ import annotations

from dataclasses import dataclass

from ..models import GameAdapter, GameSession, MatchPhase
from ..signals import ProcessSnapshot, pick_best_game_socket


@dataclass(frozen=True, slots=True)
class GameSpec:
    """Declarative specification for any standard online PC game."""

    game_id: str
    display_name: str
    vendor: str
    executables: tuple[str, ...]
    prefer_udp: bool = True


# Add new online games here in a single line!
ONLINE_GAME_CATALOG: tuple[GameSpec, ...] = (
    GameSpec('overwatch2', 'Overwatch 2', 'Blizzard', ('overwatch.exe',), True),
    GameSpec('apex', 'Apex Legends', 'EA / Respawn', ('r5apex.exe', 'r5apex_dx12.exe'), True),
    GameSpec('pubg', 'PUBG: Battlegrounds', 'Krafton', ('tslgame.exe',), True),
    GameSpec('cs2', 'Counter-Strike 2', 'Valve', ('cs2.exe',), True),
    GameSpec('dota2', 'Dota 2', 'Valve', ('dota2.exe',), True),
    GameSpec('deadlock', 'Deadlock', 'Valve', ('deadlock.exe', 'project8.exe'), True),
    GameSpec('fortnite', 'Fortnite', 'Epic Games', ('fortniteclient-win64-shipping.exe',), True),
    GameSpec('tarkov', 'Escape from Tarkov', 'Battlestate', ('escapefromtarkov.exe',), True),
    GameSpec('lostark', 'Lost Ark', 'Smilegate', ('lostark.exe',), False),
    GameSpec('genshin', 'Genshin Impact', 'HoYoverse', ('genshinimpact.exe',), True),
    GameSpec('marvel_rivals', 'Marvel Rivals', 'NetEase', ('marvel-win64-shipping.exe',), True),
    GameSpec('ffxiv', 'Final Fantasy XIV', 'Square Enix', ('ffxiv_dx11.exe',), False),
    GameSpec('r6', 'Rainbow Six Siege', 'Ubisoft', ('rainbowsix.exe', 'rainbowsix_vulkan.exe'), True),
    GameSpec('cod', 'Call of Duty', 'Activision', ('cod.exe',), True),
    GameSpec('bf2042', 'Battlefield 2042', 'EA', ('bf2042.exe',), True),
    GameSpec('poe', 'Path of Exile', 'GGG', ('pathofexile.exe', 'pathofexilesteam.exe', 'pathofexile_x64.exe'), False),
    GameSpec('poe2', 'Path of Exile 2', 'GGG', ('pathofexile2.exe', 'pathofexile2steam.exe'), False),
    GameSpec('helldivers2', 'Helldivers 2', 'Arrowhead', ('helldivers2.exe',), True),
    GameSpec('rust', 'Rust', 'Facepunch', ('rustclient.exe',), True),
    GameSpec('maplestory', 'MapleStory', 'Nexon', ('maplestory.exe',), False),
    GameSpec('fconline', 'FC Online', 'Nexon', ('fconline.exe',), False),
    GameSpec('suddenattack', 'Sudden Attack', 'Nexon', ('suddenattack.exe',), True),
    GameSpec('wow', 'World of Warcraft', 'Blizzard', ('wow.exe', 'wowclassic.exe'), False),
    GameSpec('rocket_league', 'Rocket League', 'Psyonix', ('rocketleague.exe',), True),
    GameSpec('destiny2', 'Destiny 2', 'Bungie', ('destiny2.exe',), True),
    GameSpec('bdo', 'Black Desert Online', 'Pearl Abyss', ('blackdesert64.exe',), False),
    GameSpec('throne_liberty', 'Throne and Liberty', 'NCSoft', ('tl.exe',), False),
    GameSpec('sf6', 'Street Fighter 6', 'Capcom', ('streetfighter6.exe',), True),
    GameSpec('tekken8', 'Tekken 8', 'Bandai Namco', ('polaris-win64-shipping.exe',), True),
    GameSpec('palworld', 'Palworld', 'Pocketpair', ('palworld-win64-shipping.exe',), True),
)


class CatalogGameAdapter(GameAdapter):
    """Socket-driven adapter instantiated automatically from a declarative GameSpec."""

    priority = 50

    def __init__(self, spec: GameSpec):
        self.spec = spec
        self.game_id = spec.game_id
        self.display_name = spec.display_name
        self.vendor = spec.vendor
        self.process_names = frozenset(e.lower() for e in spec.executables)

    def detect(self, snapshot: ProcessSnapshot) -> GameSession | None:
        procs = snapshot.find_by_names(self.process_names)
        if not procs:
            return None
        proc = procs[0]
        ep = pick_best_game_socket(snapshot.sockets(proc.pid), prefer_udp=self.spec.prefer_udp)
        if ep is not None:
            return GameSession(
                game_id=self.game_id,
                game_name=self.display_name,
                vendor=self.vendor,
                process=proc.name,
                pid=proc.pid,
                phase=MatchPhase.IN_MATCH,
                server_ip=ep.remote_ip,
                server_port=ep.remote_port,
                proto=ep.proto,
                source='catalog_socket',
                confidence=0.92,
            )
        return GameSession(
            game_id=self.game_id,
            game_name=self.display_name,
            vendor=self.vendor,
            process=proc.name,
            pid=proc.pid,
            phase=MatchPhase.LOBBY,
            source='catalog_process',
            confidence=0.8,
        )
