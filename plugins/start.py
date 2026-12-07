"""合并 + 清理."""

from typing import Any

from core.api import TelegramAPIError, TelegramBotAPI
from core.store import ALBUM_KINDS, ChatSession, MediaItem, SessionStore, extract_media
from log import logger

MENU_KEYBOARD = {
    "keyboard": [[{"text": "开始"}, {"text": "结束"}], [{"text": "清理"}]],
    "resize_keyboard": True,
    "is_persistent": True,
}

HELP_TEXT = (
    "发送 `开始` 后发送要合并的媒体文件, 完成后发送 `结束` 开始合并\n"
    "`清理` 删掉本轮消息(双方), `/clear all` 清理全部消息"
)

DELETE_BATCH = 100
ALBUM_LIMIT = 10


async def _call(
    api: TelegramBotAPI,
    method: str,
    payload: dict[str, Any],
    store: SessionStore | None,
    chat_id: int,
) -> Any:
    result = await api.call(method, payload)
    if store is not None and isinstance(result, dict) and result.get("message_id"):
        store.get(chat_id).note(int(result["message_id"]))
    return result


async def say(
    api: TelegramBotAPI,
    store: SessionStore,
    chat_id: int,
    text: str,
    reply_markup: dict[str, Any] | None = None,
    parse_mode: str | None = "Markdown",
) -> None:
    payload: dict[str, Any] = {"chat_id": chat_id, "text": text}
    if parse_mode:
        payload["parse_mode"] = parse_mode
    if reply_markup is not None:
        payload["reply_markup"] = reply_markup
    await _call(api, "sendMessage", payload, store, chat_id)


async def on_start(api: TelegramBotAPI, store: SessionStore, msg: dict[str, Any]) -> None:
    await say(api, store, msg["chat"]["id"], HELP_TEXT, MENU_KEYBOARD)


async def on_begin(api: TelegramBotAPI, store: SessionStore, msg: dict[str, Any]) -> None:
    chat_id = msg["chat"]["id"]
    session = store.get(chat_id)
    session.reset()
    session.armed = True
    await say(api, store, chat_id, "发送要合并的媒体文件, 完成后发送 `结束` 开始合并", MENU_KEYBOARD)
    logger.info(f"会话 {chat_id} 开始收集")


async def on_end(api: TelegramBotAPI, store: SessionStore, msg: dict[str, Any]) -> None:
    chat_id = msg["chat"]["id"]
    session = store.get(chat_id)

    if not session.armed:
        await say(api, store, chat_id, "请先发送 `开始`", MENU_KEYBOARD)
        return

    items = list(session.items)
    session.reset()

    if not items:
        await say(api, store, chat_id, "请先发送要合并的内容")
        return
    if len(items) < 2:
        await say(api, store, chat_id, "至少两个文件")
        return

    try:
        logger.info(f"会话 {chat_id} 开始合并 {len(items)} 项")
        await merge(api, chat_id, items, store)
        logger.info(f"会话 {chat_id} 合并完成")
    except TelegramAPIError as e:
        logger.error(f"会话 {chat_id} 合并失败: {e}")
        await say(api, store, chat_id, f"合并失败: {e.description}", parse_mode=None)


async def on_clear(api: TelegramBotAPI, store: SessionStore, msg: dict[str, Any]) -> None:
    chat_id = msg["chat"]["id"]
    session = store.get(chat_id)
    ids = list(session.trace)
    if not ids:
        await say(
            api,
            store,
            chat_id,
            "没有可清理的消息(48 小时内)。清理全部请发送 `/clear all`",
        )
        return

    await delete_many(api, chat_id, ids)
    session.reset(keep_trace=False)
    logger.info(f"会话 {chat_id} 清理 {len(ids)} 条 id={ids}")
    await say(api, store, chat_id, f"已清理本轮 {len(ids)} 条", MENU_KEYBOARD)


async def on_purge(api: TelegramBotAPI, store: SessionStore, msg: dict[str, Any]) -> None:
    chat_id = msg["chat"]["id"]
    session = store.get(chat_id)
    known = list(session.trace)
    max_id = max([*known, int(msg["message_id"])])
    await delete_many(api, chat_id, range(1, max_id + 1))
    session.reset(keep_trace=False)
    logger.info(f"会话 {chat_id} 全量清理, 请求 id 1..{max_id}, 已知 {len(known)} 条")
    await say(
        api,
        store,
        chat_id,
        f"已请求清空消息 id 1 到 {max_id}\n"
        "只有 48 小时内、双方可见的消息会被真正删掉, 其余由 Telegram 忽略",
        MENU_KEYBOARD,
    )


async def delete_many(
    api: TelegramBotAPI,
    chat_id: int,
    ids: list[int] | range,
) -> None:
    """deleteMessages 每批 100 条, 批量失败退回逐条; Telegram 不回报逐条结果"""
    seq = list(ids)
    for i in range(0, len(seq), DELETE_BATCH):
        chunk = seq[i : i + DELETE_BATCH]
        try:
            await api.call("deleteMessages", {"chat_id": chat_id, "message_ids": chunk})
            continue
        except TelegramAPIError as e:
            logger.debug(f"deleteMessages 批量失败({e.code}): {e.description}, 退回逐条")
        for mid in chunk:
            try:
                await api.call("deleteMessage", {"chat_id": chat_id, "message_id": mid})
            except TelegramAPIError:
                continue


async def merge(
    api: TelegramBotAPI,
    chat_id: int,
    items: list[MediaItem],
    store: SessionStore | None = None,
) -> None:
    """按发送顺序输出: 连续图片/视频 10 个一组合成相册, 其余逐个转存"""
    album: list[MediaItem] = []
    for item in sorted(items, key=lambda i: i.message_id):
        if item.kind in ALBUM_KINDS:
            album.append(item)
            if len(album) < ALBUM_LIMIT:
                continue
        elif not album:
            await _call(
                api,
                "copyMessage",
                {"chat_id": chat_id, "from_chat_id": chat_id, "message_id": item.message_id},
                store,
                chat_id,
            )
            continue

        await send_album(api, chat_id, album, store)
        album = []
        if item.kind not in ALBUM_KINDS:
            await _call(
                api,
                "copyMessage",
                {"chat_id": chat_id, "from_chat_id": chat_id, "message_id": item.message_id},
                store,
                chat_id,
            )
    if album:
        await send_album(api, chat_id, album, store)


async def send_album(
    api: TelegramBotAPI,
    chat_id: int,
    chunk: list[MediaItem],
    store: SessionStore | None = None,
) -> None:
    if len(chunk) == 1:
        only = chunk[0]
        if only.kind == "photo":
            await _call(api, "sendPhoto", {"chat_id": chat_id, "photo": only.file_id}, store, chat_id)
            return
        payload: dict[str, Any] = {"chat_id": chat_id, "video": only.file_id}
        for key in ("duration", "width", "height"):
            value = getattr(only, key)
            if value is not None:
                payload[key] = value
        await _call(api, "sendVideo", payload, store, chat_id)
        return

    result = await api.call(
        "sendMediaGroup",
        {"chat_id": chat_id, "media": [item.to_input_media() for item in chunk]},
    )
    ids = [m.get("message_id") for m in (result or []) if isinstance(m, dict)]
    logger.debug(f"sendMediaGroup {len(chunk)} 项 -> message_id={ids}")
    if store is not None:
        for mid in ids:
            if mid:
                store.get(chat_id).note(int(mid))


async def collect(store: SessionStore, session: ChatSession, msg: dict[str, Any]) -> bool:
    item = extract_media(msg)
    if item is None:
        return False
    if len(session.items) >= store.max_items:
        logger.warning(f"会话 {msg['chat']['id']} 缓冲已满({store.max_items}), 丢弃 message_id={item.message_id}")
        return False
    session.items.append(item)
    logger.debug(f"缓存 media message_id={item.message_id} kind={item.kind}")
    return True
