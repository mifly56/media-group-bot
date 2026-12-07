"""内存态: 本轮待合并媒体 + 双方消息 id."""

import time
from dataclasses import dataclass, field
from typing import Any

ALBUM_KINDS = ("photo", "video")


@dataclass(slots=True)
class MediaItem:
    message_id: int
    kind: str
    file_id: str
    width: int | None = None
    height: int | None = None
    duration: int | None = None
    supports_streaming: bool | None = None

    def to_input_media(self) -> dict[str, Any]:
        if self.kind == "photo":
            return {"type": "photo", "media": self.file_id}
        media: dict[str, Any] = {"type": "video", "media": self.file_id}
        if self.duration is not None:
            media["duration"] = self.duration
        if self.width is not None:
            media["width"] = self.width
        if self.height is not None:
            media["height"] = self.height
        media["supports_streaming"] = bool(self.supports_streaming)
        return media


@dataclass
class ChatSession:
    armed: bool = False
    items: list[MediaItem] = field(default_factory=list)
    touched_at: float = field(default_factory=time.monotonic)
    trace: list[int] = field(default_factory=list)

    def touch(self) -> None:
        self.touched_at = time.monotonic()

    def reset(self, keep_trace: bool = True) -> None:
        """清空待合并项; keep_trace=False 时连消息 id 一起清"""
        self.armed = False
        self.items.clear()
        if not keep_trace:
            self.trace.clear()
        self.touch()

    def note(self, message_id: int) -> None:
        """记录出现过的消息 id, 供清理精确删除"""
        if message_id not in self.trace:
            self.trace.append(message_id)


class SessionStore:
    def __init__(self, ttl: int = 7200, max_items: int = 200) -> None:
        self.ttl = ttl
        self.max_items = max_items
        self._sessions: dict[int, ChatSession] = {}

    def get(self, chat_id: int) -> ChatSession:
        session = self._sessions.get(chat_id)
        if session is None:
            session = ChatSession()
            self._sessions[chat_id] = session
        session.touch()
        return session

    def drop(self, chat_id: int) -> None:
        self._sessions.pop(chat_id, None)

    def sweep(self) -> int:
        now = time.monotonic()
        dead = [cid for cid, s in self._sessions.items() if now - s.touched_at > self.ttl]
        for cid in dead:
            self._sessions.pop(cid, None)
        return len(dead)


def extract_media(msg: dict[str, Any]) -> MediaItem | None:
    """提取可复用的文件引用"""
    mid = int(msg["message_id"])

    photo = msg.get("photo")
    if photo:
        best = photo[-1]
        return MediaItem(mid, "photo", best["file_id"], best.get("width"), best.get("height"))

    video = msg.get("video")
    if video:
        return MediaItem(
            mid,
            "video",
            video["file_id"],
            video.get("width"),
            video.get("height"),
            video.get("duration"),
            video.get("supports_streaming"),
        )

    for kind in ("audio", "document", "voice", "animation", "video_note"):
        media = msg.get(kind)
        if media:
            return MediaItem(mid, kind, media["file_id"])

    return None
