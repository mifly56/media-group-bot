import asyncio
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core.store import MediaItem, SessionStore  # noqa: E402
from plugins import start as plugin  # noqa: E402


class FakeAPI:
    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []

    async def call(self, method: str, payload: dict[str, Any] | None = None, **_: Any) -> Any:
        self.calls.append((method, payload or {}))
        return {}


def build_store() -> SessionStore:
    return SessionStore()


async def case_single_photo_then_docs() -> None:
    api = FakeAPI()
    items = [
        MediaItem(1, "photo", "PHOTO_A"),
        MediaItem(2, "document", "DOC_A"),
        MediaItem(3, "audio", "AUDIO_A"),
    ]
    await plugin.merge(api, 100, items)  # type: ignore[arg-type]
    assert [m for m, _ in api.calls] == ["sendPhoto", "copyMessage", "copyMessage"], api.calls
    assert api.calls[1][1] == {"chat_id": 100, "from_chat_id": 100, "message_id": 2}


async def case_album_batches() -> None:
    api = FakeAPI()
    items = [MediaItem(i, "photo", f"P{i}") for i in range(1, 24)]
    await plugin.merge(api, 100, items)  # type: ignore[arg-type]
    assert [m for m, _ in api.calls] == ["sendMediaGroup"] * 3, api.calls
    assert [len(p["media"]) for _, p in api.calls] == [10, 10, 3]

    api = FakeAPI()
    items = [MediaItem(i, "photo", f"P{i}") for i in range(1, 22)]
    await plugin.merge(api, 100, items)  # type: ignore[arg-type]
    assert [m for m, _ in api.calls] == ["sendMediaGroup", "sendMediaGroup", "sendPhoto"], api.calls
    assert api.calls[2][1]["photo"] == "P21"


async def case_mixed_order_preserved() -> None:
    api = FakeAPI()
    items = [
        MediaItem(1, "video", "V1", 1920, 1080, 12, True),
        MediaItem(2, "photo", "P2"),
        MediaItem(3, "document", "D3"),
        MediaItem(4, "photo", "P4"),
        MediaItem(5, "photo", "P5"),
    ]
    await plugin.merge(api, 7, items)  # type: ignore[arg-type]
    assert [m for m, _ in api.calls] == ["sendMediaGroup", "copyMessage", "sendMediaGroup"], api.calls
    assert api.calls[0][1]["media"][0]["type"] == "video"
    assert api.calls[0][1]["media"][0]["supports_streaming"] is True


async def case_end_without_begin() -> None:
    api = FakeAPI()
    store = build_store()
    msg = {"chat": {"id": 5}, "message_id": 10, "text": "结束"}
    await plugin.on_end(api, store, msg)  # type: ignore[arg-type]
    assert api.calls[0][0] == "sendMessage"
    assert "请先发送" in api.calls[0][1]["text"]


async def case_begin_collect_end() -> None:
    api = FakeAPI()
    store = build_store()
    chat = {"id": 9}
    await plugin.on_begin(api, store, {"chat": chat, "message_id": 1, "text": "开始"})  # type: ignore[arg-type]
    session = store.get(9)
    assert session.armed

    photo = {
        "chat": chat,
        "message_id": 2,
        "photo": [
            {"file_id": "S", "width": 90, "height": 90},
            {"file_id": "L", "width": 1280, "height": 720},
        ],
    }
    video = {
        "chat": chat,
        "message_id": 3,
        "video": {"file_id": "VID", "width": 640, "height": 360, "duration": 5},
    }
    await plugin.collect(store, session, photo)
    await plugin.collect(store, session, video)
    assert [i.file_id for i in session.items] == ["L", "VID"]

    await plugin.on_end(api, store, {"chat": chat, "message_id": 4, "text": "结束"})  # type: ignore[arg-type]
    assert [(m) for m, _ in api.calls] == ["sendMessage", "sendMediaGroup"], api.calls
    assert store.get(9).armed is False and store.get(9).items == []


async def case_extract_media_none() -> None:
    from core.store import extract_media

    assert extract_media({"chat": {"id": 1}, "message_id": 1, "text": "hi"}) is None


async def case_clear_deletes_trace() -> None:
    api = FakeAPI()
    store = build_store()
    chat = {"id": 100}
    session = store.get(100)
    for mid in (11, 12, 13):
        session.note(mid)

    await plugin.on_clear(api, store, {"chat": chat, "message_id": 14, "text": "清理"})  # type: ignore[arg-type]
    assert api.calls[0][0] == "deleteMessages", api.calls
    assert api.calls[0][1]["message_ids"] == [11, 12, 13]
    assert api.calls[1][0] == "sendMessage"
    assert "已清理 3 条" in api.calls[1][1]["text"]
    assert store.get(100).trace == []


async def case_clear_without_trace() -> None:
    api = FakeAPI()
    store = build_store()
    await plugin.on_clear(api, store, {"chat": {"id": 1}, "message_id": 1, "text": "清理"})  # type: ignore[arg-type]
    assert [m for m, _ in api.calls] == ["sendMessage"], api.calls
    assert "没有可清理的消息" in api.calls[0][1]["text"]


async def case_purge_direct() -> None:
    api = FakeAPI()
    store = build_store()
    session = store.get(7)
    for mid in (11, 12):
        session.note(mid)

    await plugin.on_purge(api, store, {"chat": {"id": 7}, "message_id": 13, "text": "/clear all"})  # type: ignore[arg-type]
    assert [m for m, _ in api.calls] == ["deleteMessages", "sendMessage"], api.calls
    assert api.calls[0][1]["message_ids"] == list(range(1, 14))
    text = api.calls[1][1]["text"]
    assert text == "已清理 2 条", text
    assert store.get(7).trace == []


async def main() -> None:
    for fn in (
        case_single_photo_then_docs,
        case_album_batches,
        case_mixed_order_preserved,
        case_end_without_begin,
        case_begin_collect_end,
        case_extract_media_none,
        case_clear_deletes_trace,
        case_clear_without_trace,
        case_purge_direct,
    ):
        await fn()
        print(f"ok  {fn.__name__}")
    print("all passed")


if __name__ == "__main__":
    asyncio.run(main())
