"""监视 *.py 的 mtime, 有变化就重启子进程.

用法: python bot.py --reload
"""

from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path

from log import logger

SKIP_DIRS = {".venv", ".uv-cache", "__pycache__", "logs", ".git"}
POLL_INTERVAL = 1.0


def snapshot(root: Path) -> dict[str, float]:
    files: dict[str, float] = {}
    for path in root.rglob("*.py"):
        if any(part in SKIP_DIRS for part in path.parts):
            continue
        try:
            files[str(path)] = path.stat().st_mtime
        except OSError:
            continue
    return files


def changed(old: dict[str, float], new: dict[str, float]) -> list[str]:
    diff = [p for p, t in new.items() if old.get(p) != t]
    diff += [p for p in old if p not in new]
    return diff


def supervise(script: Path) -> None:
    root = script.parent
    state = snapshot(root)
    cmd = [sys.executable, str(script)]
    env = {**os.environ, "BOT_RELOAD_CHILD": "1"}
    logger.info(f"热重载已启用, 监视 {root} 下的 *.py")
    child = subprocess.Popen(cmd, cwd=str(root), env=env)
    try:
        while True:
            time.sleep(POLL_INTERVAL)
            current = snapshot(root)
            diff = changed(state, current)
            if child.poll() is not None:
                logger.warning(f"子进程退出(code={child.returncode}), 3 秒后重启")
                time.sleep(3)
                state = current
                child = subprocess.Popen(cmd, cwd=str(root), env=env)
                continue
            if not diff:
                continue
            for path in diff[:5]:
                logger.info(f"检测到改动: {Path(path).name}")
            child.terminate()
            try:
                child.wait(timeout=8)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait(timeout=8)
            state = snapshot(root)
            child = subprocess.Popen(cmd, cwd=str(root), env=env)
    except KeyboardInterrupt:
        logger.info("收到中断, 停止子进程")
        child.terminate()
        try:
            child.wait(timeout=8)
        except subprocess.TimeoutExpired:
            child.kill()
