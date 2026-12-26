# AstrBot 插件合集

这里收录了我写给 AstrBot 的一组插件。每个子目录都是一个独立插件，源码在 [`plugins/`](plugins/) 下。

## 插件

| 插件 | 说明 |
| --- | --- |
| [astrbot_plugin_dsh_bridge](plugins/astrbot_plugin_dsh_bridge/) | 通过本地 HTTP 在 AstrBot 与 DSH 之间共享对话缓存、记忆和留言 |
| [astrbot_plugin_emotion](plugins/astrbot_plugin_emotion/) | 八维情感、人格演变、记忆锚点和主动消息 |
| [astrbot_plugin_journey](plugins/astrbot_plugin_journey/) | 旅行生活模拟：行程、预算、天气、宠物、车辆和日记 |
| [astrbot_plugin_journey_diary](plugins/astrbot_plugin_journey_diary/) | 浏览和搜索旅行日记，查看今日日程，可选 SSH 备份 |
| [astrbot_plugin_journey_reading](plugins/astrbot_plugin_journey_reading/) | 把 txt / md 收进书架，在旅途中按段阅读并记录摘录 |
| [astrbot_plugin_memory_hub](plugins/astrbot_plugin_memory_hub/) | 连接本地共享记忆中枢，按对话检索并回写事实 |
| [astrbot_plugin_qq_qr_rescue](plugins/astrbot_plugin_qq_qr_rescue/) | QQ 掉线时从 noVNC 抓取登录二维码，并可自动监测 |
| [astrbot_plugin_speech](plugins/astrbot_plugin_speech/) | 拟人化说话节奏、去 AI 腔，并从反馈中学习表达偏好 |
| [astrbot_plugin_tieba](plugins/astrbot_plugin_tieba/) | 百度贴吧每日签到和新帖关键词监控 |
| [astrbot_plugin_tieba_whale](plugins/astrbot_plugin_tieba_whale/) | 按生物钟逛贴吧，写日报和日记，把值得的帖子推送出来 |

## 安装

本仓库是**插件合集**，不是单个插件。不要把仓库根目录直接放进 AstrBot 的 `plugins/`。

```bash
git clone https://github.com/S1ient-art/1123.git
cp -r 1123/plugins/astrbot_plugin_journey /你的/AstrBot/data/plugins/
```

把需要的插件目录复制到 `AstrBot/data/plugins/`，目录名保持 `astrbot_plugin_*` 不变。然后根据插件目录里的 `requirements.txt` 安装依赖，在 AstrBot WebUI 里重载插件并填写配置。每个插件也可以单独打包成 zip 后通过 WebUI 上传安装。

部分插件有联动关系：`emotion`、`speech`、`journey`、`journey_diary`、`journey_reading` 和 `memory_hub` 会读取彼此的数据；`qq_qr_rescue` 需要 noVNC 与 OneBot；`tieba` / `tieba_whale` 需要百度贴吧登录态。详细说明见各插件目录中的 README。

## 数据与安全

- 运行期生成的 `data/`、缓存和 `__pycache__` 不会提交到仓库。
- BDUSS、SSH 密码、VNC 密码等敏感信息只应该填写在本机 AstrBot 配置中，不要提交到仓库。
- 仓库里没有附带任何个人账号凭据。

- GitHub: [@S1ient-art](https://github.com/S1ient-art)
