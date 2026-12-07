import asyncio
import json
from typing import Any

import httpx

from log import logger

# 部分反代网关按 UA 拦非浏览器请求(403 error code: 1010), 统一带浏览器 UA
DEFAULT_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)

BASE_HEADERS = {
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "zh-CN,zh;q=0.9",
    "Cache-Control": "no-cache",
    "Pragma": "no-cache",
}


class TelegramAPIError(Exception):
    """Bot API 返回 ok=false 或 HTTP 层错误"""

    def __init__(
        self,
        method: str,
        description: str,
        code: int | None = None,
        retry_after: int | None = None,
    ) -> None:
        super().__init__(f"{method}: [{code}] {description}")
        self.method = method
        self.code = code
        self.description = description
        self.retry_after = retry_after


class TelegramBotAPI:
    """极简 Bot API 客户端"""

    def __init__(
        self,
        token: str,
        base: str = "https://api.telegram.org",
        ua: str = DEFAULT_UA,
        proxy: str | None = None,
        retries: int = 3,
    ) -> None:
        self.token = token
        self.base = base.rstrip("/")
        self.ua = ua
        self.proxy = proxy
        self.retries = retries
        self._client: httpx.AsyncClient | None = None

    @property
    def api_root(self) -> str:
        return f"{self.base}/bot{self.token}"

    @property
    def file_root(self) -> str:
        return f"{self.base}/file/bot{self.token}"

    async def __aenter__(self) -> "TelegramBotAPI":
        self._client = httpx.AsyncClient(
            headers={"User-Agent": self.ua, **BASE_HEADERS},
            proxy=self.proxy,
            follow_redirects=True,
            timeout=httpx.Timeout(30.0, connect=15.0),
        )
        return self

    async def __aexit__(self, *_: Any) -> None:
        if self._client is not None:
            await self._client.aclose()
            self._client = None

    async def call(
        self,
        method: str,
        payload: dict[str, Any] | None = None,
        *,
        timeout: float | None = None,
    ) -> Any:
        if self._client is None:
            raise RuntimeError("client 未初始化, 请使用 async with TelegramBotAPI(...)")

        url = f"{self.api_root}/{method}"
        last_error: Exception | None = None

        for attempt in range(1, self.retries + 1):
            try:
                resp = await self._client.post(
                    url,
                    json=payload or {},
                    timeout=timeout if timeout is not None else httpx.USE_CLIENT_DEFAULT,
                )
            except httpx.HTTPError as e:
                last_error = TelegramAPIError(method, f"网络错误: {e!r}")
                logger.warning(f"{method} 网络异常({attempt}/{self.retries}): {e!r}")
                await asyncio.sleep(min(2**attempt, 10))
                continue

            if resp.status_code == 403 and "1010" in resp.text:
                raise TelegramAPIError(
                    method,
                    "请求被网关拦截(1010): UA 不是浏览器指纹, 检查 TG_API_UA / TG_API_BASE",
                    403,
                )

            if resp.status_code == 429:
                data = _safe_json(resp)
                retry_after = int((data.get("parameters") or {}).get("retry_after", 3))
                logger.warning(f"{method} 触发限流, {retry_after}s 后重试")
                await asyncio.sleep(retry_after)
                last_error = TelegramAPIError(method, "Too Many Requests", 429, retry_after)
                continue

            data = _safe_json(resp)
            if resp.is_success and data.get("ok"):
                return data.get("result")

            description = str(data.get("description") or resp.text[:300])
            error = TelegramAPIError(method, description, resp.status_code)
            # 参数类错误重试无意义
            if resp.status_code in (400, 401, 404):
                raise error
            last_error = error
            logger.warning(f"{method} 失败({attempt}/{self.retries}): {error}")
            await asyncio.sleep(min(2**attempt, 10))

        raise last_error or TelegramAPIError(method, "未知错误")

    async def get_me(self) -> dict[str, Any]:
        return await self.call("getMe")

    async def get_updates(self, offset: int, timeout: int) -> list[dict[str, Any]]:
        return await self.call(
            "getUpdates",
            {
                "offset": offset,
                "timeout": timeout,
                "allowed_updates": ["message"],
                "limit": 100,
            },
            timeout=timeout + 20,
        )


def _safe_json(resp: httpx.Response) -> dict[str, Any]:
    try:
        data = resp.json()
    except (json.JSONDecodeError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}
