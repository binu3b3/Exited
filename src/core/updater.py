"""Lightweight GitHub Releases auto-update checker for Exited."""
from __future__ import annotations

import json
import re
from typing import Any
import urllib.error
import urllib.request

APP_VERSION = '0.3'
GITHUB_REPO = 'binu3b3/Exited'
LATEST_RELEASE_API = f'https://api.github.com/repos/{GITHUB_REPO}/releases/latest'
RELEASES_URL = f'https://github.com/{GITHUB_REPO}/releases'

_VER_RE = re.compile(r'^\s*v?(\d+(?:\.\d+)*)(?:-([0-9A-Za-z.-]+))?')


def _split_version(raw: str) -> tuple[tuple[int, ...], str] | None:
    if not isinstance(raw, str):
        return None
    m = _VER_RE.match(raw.strip())
    if not m:
        return None
    nums = tuple(int(part) for part in m.group(1).split('.'))
    pre = (m.group(2) or '').strip().lower()
    return nums, pre


def parse_version(raw: str) -> tuple[int, ...]:
    """Parse a release tag like 'v0.2.1-alpha' into its numeric tuple (0, 2, 1)."""
    parsed = _split_version(raw)
    return parsed[0] if parsed else ()


def is_newer(latest: str, current: str = APP_VERSION) -> bool:
    """Return True iff `latest` represents a strictly newer version than `current`."""
    p_new = _split_version(latest)
    p_cur = _split_version(current)
    if not p_new or not p_cur:
        return False
    n_nums, n_pre = p_new
    c_nums, c_pre = p_cur
    width = max(len(n_nums), len(c_nums))
    n_pad = n_nums + (0,) * (width - len(n_nums))
    c_pad = c_nums + (0,) * (width - len(c_nums))
    if n_pad != c_pad:
        return n_pad > c_pad
    # Same numeric version: final release > prerelease; distinct prereleases compared lexically
    if c_pre and not n_pre:
        return True
    if n_pre and not c_pre:
        return False
    return bool(n_pre and c_pre and n_pre > c_pre)


def is_safe_release_url(url: str | None) -> bool:
    if not isinstance(url, str):
        return False
    clean = url.strip()
    return clean.startswith(f'https://github.com/{GITHUB_REPO}/releases')


def check_latest_release(
    current_version: str = APP_VERSION,
    timeout: float = 5.0,
) -> dict[str, Any] | None:
    """Query GitHub Releases API for the latest published release.

    Returns a dict with {available, current, latest, url, name} or None on error.
    """
    req = urllib.request.Request(
        LATEST_RELEASE_API,
        headers={
            'Accept': 'application/vnd.github+json',
            'User-Agent': f'Exited/{current_version}',
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read(65_536)
        data = json.loads(raw.decode('utf-8', errors='replace'))
    except (urllib.error.URLError, OSError, ValueError, TimeoutError):
        return None

    if not isinstance(data, dict) or data.get('draft'):
        return None

    tag = str(data.get('tag_name') or '').strip()
    if not tag or not parse_version(tag):
        return None

    html_url = str(data.get('html_url') or '').strip()
    if not is_safe_release_url(html_url):
        html_url = f'{RELEASES_URL}/latest'

    name = str(data.get('name') or tag).strip()
    return {
        'available': is_newer(tag, current_version),
        'current': current_version,
        'latest': tag,
        'url': html_url,
        'name': name,
    }
