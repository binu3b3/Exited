"""RoutePilot Universal Online Game Detection Framework."""
from .geo import (
    BEACON_COORDS,
    CITY_COORDS,
    KNOWN_PREFIX_GEO,
    geolocate_ip,
    haversine_km,
    location_from_coords,
    nearest_cities_for_coords,
)
from .models import (
    GameAdapter,
    GameSession,
    MatchPhase,
    ProcessInfo,
    ServerLocation,
    SocketEndpoint,
)
from .registry import GameDetectionFramework, build_default_framework, default_framework
from .signals import ProcessSnapshot, is_public_ipv4

__all__ = [
    'BEACON_COORDS',
    'CITY_COORDS',
    'GameAdapter',
    'GameDetectionFramework',
    'GameSession',
    'KNOWN_PREFIX_GEO',
    'MatchPhase',
    'ProcessInfo',
    'ProcessSnapshot',
    'ServerLocation',
    'SocketEndpoint',
    'build_default_framework',
    'default_framework',
    'geolocate_ip',
    'haversine_km',
    'is_public_ipv4',
    'location_from_coords',
    'nearest_cities_for_coords',
]
