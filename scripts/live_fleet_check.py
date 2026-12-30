"""Read-only live diagnostic: 5,000-node /24 fleet scan + 12-region GameLift check."""
from __future__ import annotations

from pathlib import Path
import sys
import threading

_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(_ROOT / 'src' / 'core'))

import catalog
import controller
import probes
import scanner


def main() -> None:
    print('1. Fetching live NordVPN standard OpenVPN UDP catalog...')
    servers = catalog.fetch_servers()
    print(f'   Loaded {len(servers):,} online servers.')

    print('2. Running Win32 native full-fleet /24 scan (read-only, zero VPN changes)...')
    cancel = threading.Event()
    fleet = scanner.scan_full_fleet(servers, cancel)
    print(
        f'   Scanned {fleet.total_subnets} unique /24 subnets '
        f'({fleet.alive_subnets} alive) in {fleet.elapsed_sec}s.'
    )

    rtt_by_host = {r.server.host: r.entrance_ms for r in fleet.results}
    print('\n3. Top Instant / Verify champions per region:')
    for reg in controller.REGIONS:
        rid = reg['id']
        c_inst, _ = scanner.select_champions_from_fleet(fleet, servers, rid, limit=3, instant=True)
        c_ver, _ = scanner.select_champions_from_fleet(fleet, servers, rid, limit=3, instant=False)
        inst_s = ', '.join(f"{s.host.split('.')[0].upper()}({s.city} {rtt_by_host.get(s.host)}ms)" for s in c_inst)
        ver_s = ', '.join(f"{s.host.split('.')[0].upper()}({s.city} {rtt_by_host.get(s.host)}ms)" for s in c_ver)
        print(f"   [{reg['name_ko']:6s} / {rid:13s}]")
        print(f"      INSTANT: {inst_s}")
        print(f"      VERIFY : {ver_s}")

    print('\n4. Resolving and probing 12 AWS GameLift UDP 7770 beacons (Direct baseline)...')
    addrs = probes.resolve()
    for reg in controller.REGIONS:
        rid = reg['id']
        ip = addrs.get(rid)
        rtt = probes.probe_once(ip) if ip else None
        print(f"   {rid:14s} {str(ip):16s} -> {f'{rtt:.1f} ms' if rtt is not None else 'timeout'}")


if __name__ == '__main__':
    main()
