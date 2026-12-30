"""App-managed persistent credential storage (DPAPI-protected local file on Windows)."""
from __future__ import annotations

import base64
import ctypes
from ctypes import wintypes
from dataclasses import dataclass
import json
import os
from pathlib import Path
import sys

CREDENTIALS_PATH = (
    Path(os.environ.get('LOCALAPPDATA') or (Path.home() / '.config'))
    / 'RoutePilot'
    / 'credentials.dat'
)


@dataclass(frozen=True, repr=False)
class Login:
    username: str
    password: str

    def __post_init__(self):
        for value in (self.username, self.password):
            # Single-line service credentials are used inside an inline profile.
            if not (isinstance(value, str) and 1 <= len(value) <= 128 and value.isascii()
                    and value.isprintable() and not any(c in value for c in '<> \t')):
                raise ValueError('공백과 꺾쇠가 없는 NordVPN 서비스 사용자 이름과 비밀번호를 입력하세요.')


class _DATA_BLOB(ctypes.Structure):
    _fields_ = [
        ('cbData', wintypes.DWORD),
        ('pbData', ctypes.POINTER(ctypes.c_char)),
    ]


def _dpapi_protect(raw: bytes) -> bytes:
    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32
    in_buf = ctypes.create_string_buffer(raw, len(raw))
    blob_in = _DATA_BLOB(len(raw), in_buf)
    blob_out = _DATA_BLOB()
    if not crypt32.CryptProtectData(
        ctypes.byref(blob_in), 'RoutePilot', None, None, None, 0, ctypes.byref(blob_out)
    ):
        raise OSError('DPAPI encryption failed')
    try:
        return ctypes.string_at(blob_out.pbData, blob_out.cbData)
    finally:
        kernel32.LocalFree(blob_out.pbData)


def _dpapi_unprotect(enc: bytes) -> bytes:
    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32
    in_buf = ctypes.create_string_buffer(enc, len(enc))
    blob_in = _DATA_BLOB(len(enc), in_buf)
    blob_out = _DATA_BLOB()
    if not crypt32.CryptUnprotectData(
        ctypes.byref(blob_in), None, None, None, None, 0, ctypes.byref(blob_out)
    ):
        raise ValueError('저장된 계정 데이터를 복호화할 수 없습니다.')
    try:
        return ctypes.string_at(blob_out.pbData, blob_out.cbData)
    finally:
        kernel32.LocalFree(blob_out.pbData)


def _encode(login: Login) -> bytes:
    payload = json.dumps([login.username, login.password]).encode('utf-8')
    if sys.platform != 'win32':
        raise OSError('Saving credentials requires Windows DPAPI.')
    envelope = {'v': 2, 'scheme': 'dpapi', 'data': base64.b64encode(_dpapi_protect(payload)).decode('ascii')}
    return json.dumps(envelope).encode('utf-8')


def _decode(raw: bytes) -> Login:
    try:
        envelope = json.loads(raw.decode('utf-8'))
        if not isinstance(envelope, dict) or envelope.get('v') != 2:
            raise ValueError
        if sys.platform != 'win32' or envelope.get('scheme') != 'dpapi' or not isinstance(envelope.get('data'), str):
            raise ValueError
        blob = base64.b64decode(envelope['data'], validate=True)
        plain = _dpapi_unprotect(blob)
        pair = json.loads(plain.decode('utf-8'))
        if not isinstance(pair, list) or len(pair) != 2:
            raise ValueError
        return Login(*pair)
    except (ValueError, TypeError, KeyError, UnicodeError):
        raise ValueError('저장된 계정 파일이 손상되었습니다. 새로 입력하거나 삭제하세요.') from None


def read(path: Path | None = None) -> Login | None:
    target = path or CREDENTIALS_PATH
    if not target.exists():
        return None
    try:
        raw = target.read_bytes()
    except OSError as exc:
        raise OSError('저장된 계정 파일을 읽을 수 없습니다.') from exc
    return _decode(raw)


def save(login: Login, path: Path | None = None) -> None:
    target = path or CREDENTIALS_PATH
    target.parent.mkdir(parents=True, exist_ok=True)
    encoded = _encode(login)
    tmp = target.with_suffix('.new')
    tmp.write_bytes(encoded)
    tmp.replace(target)
    if read(target) != login:
        raise RuntimeError('저장한 서비스 계정을 확인할 수 없습니다.')


def delete(path: Path | None = None) -> None:
    target = path or CREDENTIALS_PATH
    try:
        target.unlink()
    except FileNotFoundError:
        pass
