"""Built-in game detection adapters."""
from .catalog_games import CatalogGameAdapter, GameSpec, ONLINE_GAME_CATALOG
from .generic import GenericOnlineGameAdapter
from .lol import LOL_PLATFORM_GEO, LeagueOfLegendsAdapter, parse_lol_cmdline
from .valorant import ValorantAdapter, parse_valorant_log
from .valve_sdr import (
    CS2Adapter,
    DeadlockAdapter,
    Dota2Adapter,
    VALVE_POP_LOCATIONS,
    ValveSDRAdapter,
    get_valve_pop_relay_ips,
    parse_valve_console_log,
    resolve_valve_sdr_location,
)

__all__ = [
    'CS2Adapter',
    'CatalogGameAdapter',
    'DeadlockAdapter',
    'Dota2Adapter',
    'GameSpec',
    'GenericOnlineGameAdapter',
    'LOL_PLATFORM_GEO',
    'LeagueOfLegendsAdapter',
    'ONLINE_GAME_CATALOG',
    'VALVE_POP_LOCATIONS',
    'ValorantAdapter',
    'ValveSDRAdapter',
    'get_valve_pop_relay_ips',
    'parse_lol_cmdline',
    'parse_valorant_log',
    'parse_valve_console_log',
    'resolve_valve_sdr_location',
]
