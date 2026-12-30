"""Built-in game detection adapters."""
from .catalog_games import CatalogGameAdapter, GameSpec, ONLINE_GAME_CATALOG
from .generic import GenericOnlineGameAdapter
from .lol import LOL_PLATFORM_GEO, LeagueOfLegendsAdapter, parse_lol_cmdline
from .valorant import ValorantAdapter, parse_valorant_log

__all__ = [
    'CatalogGameAdapter',
    'GameSpec',
    'GenericOnlineGameAdapter',
    'LOL_PLATFORM_GEO',
    'LeagueOfLegendsAdapter',
    'ONLINE_GAME_CATALOG',
    'ValorantAdapter',
    'parse_lol_cmdline',
    'parse_valorant_log',
]
