import asyncio
import signal
import sys
from pathlib import Path
from typing import Any

from core.api import TelegramAPIError, TelegramBotAPI
from core.config import bs
from core.lock import take_over
from core.store import SessionStore
from log import logger, setup_logging
from plugins import start as plugin

COMMANDS = {
    "start": "开始",
    "help": "帮助",
    "clear": "清理消息",
}

MENU_KEYBOARD = plugin.MENU_KEYBOARD

TEXT_ACTIONS = {
    "开始": plugin.on_begin,
    "结束": plugin.on_end,
    "清理": plugin.on_clear,
    "清理全部": plugin.on_purge,
}


class Bot:
    """长轮询入口"""

    def __init__(self) -> None:
        self.api = TelegramBotAPI(
            token=bs.bot_token,
            base=bs.tg_api_base,
            ua=bs.tg_api_ua,
            proxy=bs.bot_proxy,
        )
        self.store = SessionStore(ttl=bs.session_ttl, max_items=bs.max_items)
        self.offset = 0
        self._stop = asyncio.Event()

    async def run(self) -> None:
        async with self.api:
            me = await self.api.get_me()
            logger.info(
                f"已连接 @{me.get('username')} (id={me.get('id')}) via {bs.tg_api_base}"
            )
            await self.set_menu()
            await self.delete_webhook()
            logger.info("开始轮询 getUpdates")
            await self.poll()

    async def delete_webhook(self) -> None:
        try:
            await self.api.call("deleteWebhook", {"drop_pending_updates": False})
        except TelegramAPIError as e:
            logger.warning(f"deleteWebhook 失败(可忽略): {e}")

    async def set_menu(self) -> None:
        try:
            commands = await self.api.call("getMyCommands") or []
            if len(commands) == len(COMMANDS) and all(
                c.get("description") in set(COMMANDS.values()) for c in commands
            ):
                logger.debug("菜单无变化, 跳过设置")
                return
            await self.api.call(
                "setMyCommands",
                {"commands": [{"command": k, "description": v} for k, v in COMMANDS.items()]},
            )
            logger.debug(f"菜单已设置: {COMMANDS}")
        except TelegramAPIError as e:
            logger.warning(f"设置菜单失败(可忽略): {e}")

    async def poll(self) -> None:
        backoff = 1
        while not self._stop.is_set():
            try:
                updates = await self.api.get_updates(self.offset, bs.poll_timeout)
                backoff = 1
            except TelegramAPIError as e:
                if e.code == 409:
                    logger.error("getUpdates 冲突(409): 同一 token 还有 webhook 或另一个实例在跑")
                    await asyncio.sleep(10)
                    continue
                logger.warning(f"getUpdates 失败, {backoff}s 后重试: {e}")
                await asyncio.sleep(backoff)
                backoff = min(backoff * 2, 60)
                continue

            for update in updates:
                self.offset = int(update["update_id"]) + 1
                try:
                    await self.dispatch(update)
                except TelegramAPIError as e:
                    logger.error(f"处理 update {update['update_id']} 失败: {e}")
                except Exception as e:  # noqa: BLE001 - 单个 update 不应中断轮询
                    logger.exception(f"处理 update {update['update_id']} 异常: {e!r}")

            if not updates:
                dropped = self.store.sweep()
                if dropped:
                    logger.debug(f"清理过期会话 {dropped} 个")

    async def dispatch(self, update: dict[str, Any]) -> None:
        msg = update.get("message")
        if not msg:
            return
        chat_id = msg["chat"]["id"]
        text = (msg.get("text") or "").strip()
        preview = plugin.extract_media(msg)
        logger.debug(
            f"update {update['update_id']} chat={chat_id} mid={msg.get('message_id')} "
            f"text={text[:30]!r} media={preview.kind if preview else None}"
        )
        self.store.get(chat_id).note(int(msg["message_id"]))

        if text.startswith(("/start", "/help")):
            await plugin.on_start(self.api, self.store, msg)
            return
        if text.startswith("/clear"):
            action = plugin.on_purge if "all" in text.split()[1:] else plugin.on_clear
            await action(self.api, self.store, msg)
            return

        action = TEXT_ACTIONS.get(text)
        if action is not None:
            await action(self.api, self.store, msg)
            return

        session = self.store.get(chat_id)
        if not session.armed:
            await plugin.say(self.api, self.store, chat_id, "请先发送 `开始`", MENU_KEYBOARD)
            return
        await plugin.collect(self.store, session, msg)

    def stop(self) -> None:
        self._stop.set()


async def amain() -> None:
    setup_logging(debug=bs.debug)

    if "--reload" in sys.argv:
        from core.reload import supervise

        supervise(Path(__file__).resolve())
        return

    bot = Bot()

    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, bot.stop)
        except NotImplementedError:  # Windows
            signal.signal(sig, lambda *_: bot.stop())

    if "--check" in sys.argv:
        async with bot.api:
            me = await bot.api.get_me()
            wh = await bot.api.call("getWebhookInfo")
            print(f"getMe  -> {me}")
            print(f"hook   -> {wh}")
            print(f"base   -> {bs.tg_api_base}")
        return

    killed = take_over()
    if killed:
        logger.info(f"结束旧实例 pid={killed}")

    try:
        await bot.run()
    except TelegramAPIError as e:
        logger.error(f"启动失败: {e}")
        raise SystemExit(1) from e


if __name__ == "__main__":
    asyncio.run(amain())
