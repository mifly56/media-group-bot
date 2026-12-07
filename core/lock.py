"""单实例: 启动时读 logs/bot.pid, 有存活实例就先结束它."""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path

PID_FILE = Path("logs/bot.pid")


def _alive(pid: int) -> bool:
    if pid <= 0:
        return False
    if sys.platform == "win32":
        import ctypes

        kernel32 = ctypes.windll.kernel32
        handle = kernel32.OpenProcess(0x1000, False, pid)
        if not handle:
            return False
        code = ctypes.c_ulong()
        kernel32.GetExitCodeProcess(handle, ctypes.byref(code))
        kernel32.CloseHandle(handle)
        return code.value == 259
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


def _kill(pid: int) -> None:
    if sys.platform == "win32":
        import ctypes

        kernel32 = ctypes.windll.kernel32
        handle = kernel32.OpenProcess(0x0001, False, pid)
        if handle:
            kernel32.TerminateProcess(handle, 1)
            kernel32.CloseHandle(handle)
            return
        os.popen(f"taskkill /F /PID {pid} >nul 2>&1").read()
        return
    try:
        os.kill(pid, 9)
    except OSError:
        pass


def take_over(path: Path = PID_FILE) -> int | None:
    """结束占用同一 chat 的旧实例, 返回被结束的 pid"""
    try:
        old = int(path.read_text(encoding="utf-8").strip() or 0)
    except (OSError, ValueError):
        old = 0

    killed = None
    if old and old != os.getpid() and _alive(old):
        _kill(old)
        killed = old
        for _ in range(20):
            if not _alive(old):
                break
            time.sleep(0.2)

    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(str(os.getpid()), encoding="utf-8")
    return killed
