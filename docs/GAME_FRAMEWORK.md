# Exited game detection

`src/core/game_framework/` combines process, socket and game-specific signals. Auto Mode is experimental. Only League of Legends and VALORANT have been tested in games.

---

## Architecture

```text
src/core/game_framework/
├── models.py          # GameSession, MatchPhase, ServerLocation, GameAdapter ABC
├── signals.py         # Shared ProcessSnapshot, socket inspection, log tailer, heuristics
├── geo.py             # Haversine city resolver, Riot/game prefix DB, GeoIP fallback
├── registry.py        # GameDetectionFramework orchestrator (priority pipeline)
└── adapters/
    ├── valorant.py    # Priority 100: ShooterGame.log state machine + GamePod geolocation
    ├── lol.py         # Priority 100: LeagueClient lobby + cmdline IP & -PlatformID= map
    ├── catalog_games.py # Priority 50: Declarative 30+ online game catalog (1 line/game)
    └── generic.py     # Priority 10: Zero-config universal detector for ANY unlisted game
```

### Priority Pipeline (Single Shared Process Snapshot)

1. **Bespoke Game Adapters (`priority = 100`)**
   - Handles games with unconnected UDP sockets, anti-cheat protection, or persistent client processes:
     - **VALORANT (`ValorantAdapter`)**: Reads `ShooterGame.log` incrementally (no file lock) to distinguish `MainMenu` (`LOBBY`), `Pregame` (`PREGAME` / Agent Select), and `InGame` (`IN_MATCH`), extracts `LogTravelManager: Beginning travel to <ip>:<port>` and exact AWS GamePod (`aresriot.*gp-<city>`), and detects match end even though `VALORANT-Win64-Shipping.exe` stays open.
     - **League of Legends (`LeagueOfLegendsAdapter`)**: Distinguishes `LeagueClientUx.exe` (`LOBBY`) from `League of Legends.exe` (`IN_MATCH`), extracts match IP/port and `-PlatformID=NA1|KR|JP1|...` from process args so Riot AS6507 IPs never mis-geolocate to Riot HQ in Los Angeles.
2. **Declarative Game Catalog (`priority = 50`)**
   - 30+ popular online games (`ONLINE_GAME_CATALOG` in `adapters/catalog_games.py`).
   - Adding a standard online game is a **single line**:
     ```python
     GameSpec('my_game', 'My Game', 'Studio', ('mygame.exe',), prefer_udp=True)
     ```
3. **Universal Generic Detector (`priority = 10`)**
   - Tries to identify unlisted games running from Steam / Epic / Xbox / Battle.net / Nexon / Stove / GOG / Unreal `*-Win64-Shipping.exe` that opens a public non-web UDP or TCP game server socket, while filtering out browsers, chat apps, and system services.

---

## Adding a Custom Adapter for Any New Game

For games that use unconnected UDP sockets or write server details to a log/API:

```python
from game_framework.models import GameAdapter, GameSession, MatchPhase

class MyGameAdapter(GameAdapter):
    game_id = 'my_game'
    display_name = 'My Game'
    vendor = 'My Studio'
    priority = 100
    process_names = frozenset({'mygame-win64-shipping.exe'})

    def detect(self, snapshot):
        ...

    def is_session_active(self, session, snapshot):
        # Optional: detect return-to-lobby if the game process stays running
        ...

    def resolve_location(self, session):
        # Optional: map game-specific server pod/region IDs before generic GeoIP
        ...
```

Register it in `build_default_framework()` (or dynamically via `default_framework().register(MyGameAdapter())`).
