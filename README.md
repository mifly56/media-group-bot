# media-group-bot

Telegram 媒体合并助手：只需要填入从 [BotFather](https://t.me/BotFather) 获取的 `BOT_TOKEN` 即可运行。

## 快速开始

```shell
uv sync
cp .env.example .env     # 填入 BOT_TOKEN
uv run bot.py
```

- `uv run bot.py --check`：打印 `getMe` / `getWebhookInfo`，确认 token 与网关可用
- `uv run bot.py --reload`：开发模式，改 `*.py` 自动重启
- `uv run python tests/test_merge.py`：离线测试

## 配置

| 变量             | 说明                      | 默认                         |
|----------------|-------------------------|----------------------------|
| `BOT_TOKEN`    | 格式 `<bot_id>:<secret>`  |                            |
| `TG_API_BASE`  | Bot API 网关域名根           | `https://api.telegram.org` |
| `BOT_PROXY`    | `http://` 或 `socks5://` |                            |
| `POLL_TIMEOUT` | getUpdates 长轮询秒数（0-50）  | `50`                       |
| `SESSION_TTL`  | 单轮收集闲置多久失效（秒）           | `7200`                     |
| `MAX_ITEMS`    | 单轮最多缓存文件（个）             | `200`                      |
| `DEBUG`        | 调试日志                    | `false`                    |

`TG_API_BASE` 指向自建反代时，可直接用 [kushagra-goyal-14/telegram-bot-cloudflare-proxy](https://github.com/kushagra-goyal-14/telegram-bot-cloudflare-proxy) 部署到 Cloudflare Workers。

## 使用

1. 私聊 Bot 发 `/start`，出现「开始 / 结束 / 清理」键盘
2. `开始` 后发送媒体，`结束` 时按顺序输出：连续图片 / 视频每 10 个合成一条相册，音频 / 文档等逐个转存
3. 少于 2 个文件会提示并丢弃

清理聊天记录（双方）：

| 操作              | 行为                    |
|-----------------|-----------------------|
| `/clear` / `清理` | 删除本轮 bot 见过的消息（接收&回复） |
| `/clear all`    | 立即按消息 id 全量清空本私聊      |

受 Telegram 限制：只能删 **48 小时内** 的消息；群组里需管理员权限。

## 部署

```shell
sudo sh start.sh          # 构建 + 后台启动，结束时会打印容器状态和最近 20 行日志
sudo sh start.sh run      # 前台运行，直接在终端看输出，Ctrl+C 停止
sudo sh start.sh status   # 看 STATUS（Up 3 minutes 即在运行）
sudo sh start.sh logs     # 实时跟踪日志，Ctrl+C 只退出跟踪、不影响容器
sudo sh start.sh restart  # 重启
```

容器跑在后台，没有窗口；判断是否在运行看 `status` 的 `Up ...` 或 `logs` 里有没有 `开始轮询 getUpdates`。
代码是 COPY 进镜像的，改完要 `restart`（会重新 build）。

## 目录结构

```
.
├── bot.py              # 入口：长轮询 + update 分发 + --check / --reload
├── log.py              # loguru 配置
├── core/
│   ├── api.py          # Bot API 客户端（UA、代理、重试、429）
│   ├── config.py       # pydantic-settings 配置
│   ├── store.py        # 媒体缓存 + 消息 id 追踪
│   └── reload.py       # 开发用热重载 supervisor
├── plugins/start.py    # 业务逻辑：合并 / 清理
├── tests/test_merge.py # 离线测试
└── Dockerfile、start.bat、start.sh、.env.example
```

## 工作方式

`开始` 之后收到的媒体先按消息 id 缓存在内存里，`结束` 时按发送顺序重新组织：
连续图片 / 视频每 10 个合成一条相册，其余逐个转存，随后清空该轮缓存。
