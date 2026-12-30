"""Resolve privileged Windows utilities without consulting PATH or the current directory."""
import ctypes
from pathlib import Path


def system_tool(filename: str) -> str:
    directory = ctypes.create_unicode_buffer(32768)
    length = ctypes.windll.kernel32.GetSystemDirectoryW(directory, len(directory))
    if not 0 < length < len(directory):
        raise ctypes.WinError()
    return str(Path(directory.value) / filename)
