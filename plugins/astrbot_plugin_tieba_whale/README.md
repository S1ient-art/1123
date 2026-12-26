# 贴吧鲸鱼（astrbot_plugin_tieba_whale）

按**生物钟**自己逛贴吧：在作息窗口里随机醒来，捞帖子、读正文和楼中楼、让模型判断值不值得看，
写一份**日报**和**两本日记**，把值得的**推送**到你指定的会话。

**纯只读**：不签到、不发帖、不回帖、不关注。写操作相关内容一律没做。

> 灵感来自 [dsh-bili-whale](https://github.com/Alterssss/dsh-bili-whale) 与
> [astrbot_plugin_bili_whale](https://github.com/momo-OwO-qwq/astrbot_plugin_bili_whale)（MIT）。
> 贴吧没有字幕/推荐流/扫码登录，所以这里是按网页版接口重写的精简版。

## 它是怎么过一天的

```
生物钟醒来（窗口内随机，30% 概率今天不逛）
 → 读关注吧的新帖（排除看过/不想看的标题）
 → 模型挑 2-3 条
 → 逐条读主楼 + 楼中楼
 → 打分 0-20，给档位（值得看 / 可以看 / 不值）
 → 写日报 + 两本日记
 → 值得看的推到订阅会话
 → 收工
```

硬规则：**没正文最多给「可以看」**；一条都不值得就一条都不推。

## 安装

```bash
git clone https://github.com/S1ient-art/1123.git
cp -r 1123/plugins/astrbot_plugin_tieba_whale /你的/AstrBot/data/plugins/
pip install -r /你的/AstrBot/data/plugins/astrbot_plugin_tieba_whale/requirements.txt
```

在 WebUI 插件页点「重载插件」。

## 匿名只读（不登录）

`tieba_bduss` **留空即可**。贴吧的公开页面本来就不需要登录，插件会：

- 自动访问一次首页拿基础 cookie（BAIDUID），降低被当成爬虫的概率
- 跳过登录态检查，直接读吧帖
- 读不到「你关注的吧」，所以必须在配置 `forums` 里手填吧名

代价：匿名请求比登录更容易撞验证码，建议把 `request_interval_ms` 调大（2500+）、
`read_per_hour` 调小，并且别配太多吧。

## 第一次配置

1. **填 BDUSS**：浏览器登录 <https://tieba.baidu.com> → F12 → Application → Cookies
   → 复制 `BDUSS`（可选 `STOKEN`）→ 填进插件配置。
2. **填 `forums`**：想逛哪些吧；留空则自动读账号关注的吧。
3. **定作息**：`schedule_windows`（如 `20:00-24:00`）、`max_wakes`、`skip_chance`。
4. **订阅推送**：在目标会话发 `/tb 订阅`。
5. **自检**：`/tb 体检`、`/tb 状态`；想立刻看效果就 `/tb 现在逛`。

## 指令

| 指令 | 说明 |
|---|---|
| `/tb 帮助` | 指令列表 |
| `/tb 状态` | 账号、作息、今日计划、推送目标 |
| `/tb 现在逛` | 立刻跑一轮（不占自动额度） |
| `/tb 看 <帖子ID>` | 读一个帖子并给判断 |
| `/tb 日报 [日期]` | 看日报 |
| `/tb 日记 [日期]` | 两本日记（默认只私聊） |
| `/tb 订阅` / `/tb 退订` | 管理推送目标 |
| `/tb 体检` | 登录态 / 模型 / 配置自检 |
| `/tb 额度` | 读配额与熔断 |
| `/tb 重置计划` | 按新作息重排今天 |

群聊里「现在逛」「看」默认只允许管理员。

## 数据文件

`data/plugin_data/astrbot_plugin_tieba_whale/`（实际在插件目录 `data/` 下）：

```
state.json               计划、判重、配额、推送目标
reports/YYYY-MM-DD.md    日报（每条第一行 ### tid）
diary/owner/YYYY-MM-DD.md  给你的信
diary/self/YYYY-MM-DD.md   自己的日记
```

全是普通 JSON / Markdown，可以直接打开、拷走或删掉重来。

## 防风控

- 请求串行 + 随机间隔（默认 1.5s）
- 读配额 600/时、3000/天
- 撞验证码 / 412 / 频率限制 → 自动熔断 5/10/20/30 分钟
- 一轮超时默认 20 分钟

**建议用小号。** 只读也只是降低风险，不是没有风险。

## 开发

```bash
python3 -m unittest discover -s tests -t . -v
```

核心逻辑（`core/`）不依赖 astrbot，可离线测试；测试不联网、不读真实账号。
