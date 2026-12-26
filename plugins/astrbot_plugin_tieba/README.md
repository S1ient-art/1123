# astrbot_plugin_tieba

网页版百度贴吧插件：**每日自动签到** + **吧内新帖关键词监控推送**。

> ⚠️ 自动化访问贴吧违反百度用户协议，可能导致账号被限权/封禁。
> **请务必使用小号**，并把 BDUSS 当成密码对待。

## 安装

1. 把整个 `astrbot_plugin_tieba` 目录放到 AstrBot 的 `data/plugins/` 下
   （或 WebUI 插件管理里用本地目录安装）。
2. 在插件目录执行依赖安装（或用 AstrBot 的自动安装）：
   ```bash
   pip install -r requirements.txt
   ```
3. 重启 AstrBot / 重载插件，在 WebUI 的插件配置里填写 `bduss`。

## 获取 BDUSS

1. 浏览器登录 <https://tieba.baidu.com>
2. F12 → **Application / 存储** → Cookies → `https://tieba.baidu.com`
3. 复制 **BDUSS** 的值（很长一串，形如 `xxxxxxx...`），可选再复制 **STOKEN**

BDUSS 会过期（几周到几个月不等）。`/tb_status` 显示失效时重新复制一次即可。

## 配置项（`_conf_schema.json`）

| 键 | 说明 |
|---|---|
| `bduss` / `stoken` | 登录凭证 |
| `sign_enabled` | 是否每日自动签到 |
| `sign_forums` | 要签到的吧；留空 = 自动读关注列表 |
| `sign_window_start/end` | 签到时间窗口，窗口内随机时刻执行 |
| `monitor_forums` | 要监控新帖的吧 |
| `monitor_keywords` | 命中关键词才推送；留空则只记录不推送 |
| `monitor_interval_minutes` | 监控间隔，最小 10 分钟 |
| `request_delay_ms` | 请求随机间隔上限，防风控 |

## 指令

- `/tb_help` 帮助
- `/tb_status` 登录态 + 配置概览
- `/tb_sign` 立即签到
- `/tb_posts 原神` 看某吧最新 10 帖
- `/tb_monitor on|off` 开关监控（本次运行内有效）
- `/tb_push` 把当前会话设为推送目标（定时结果会发到这里）

## 防风控设计

- 单线程串行请求，请求间随机间隔（默认 1.2–2.5 秒）
- 签到时间在窗口内随机，每天只签一次
- 遇到验证码立即中止并通知，不接打码平台
- 只做「签到 + 读」，不包含发帖/回帖/多号

## 已知限制

- 贴吧页面结构可能变化，`get_liked_forums` / `get_threads` 用的是正则解析，失效时改这两处。
- 关注列表读不到时，直接在 `sign_forums` 里手填吧名。
- 触发风控后建议停 24 小时并更换 IP。
