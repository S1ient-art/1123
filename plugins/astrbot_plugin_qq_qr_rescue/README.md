# QQ 登录二维码救援

QQ 掉线时，从 noVNC 里的 QQ 登录窗口抓取二维码，裁剪、放大后直接发出来；也可以后台监测 OneBot，检测到掉线后自动抓码。

## 功能

- 手动发 `/qr` 抓取当前二维码
- 发 `/qr_here` 把当前会话设为恢复后的通知目标
- 发 `/qr_auto on` / `/qr_auto off` 开关自动监测
- 自动监测连续失败达到阈值后抓码，并把二维码保存到本地
- 通过 OneBot HTTP 接口检测账号是否在线

## 安装

1. 把整个 `astrbot_plugin_qq_qr_rescue` 目录放进 AstrBot 的 `data/plugins/`
2. 安装依赖：

   ```bash
   pip install -r astrbot_plugin_qq_qr_rescue/requirements.txt
   ```

3. 在 AstrBot WebUI 里填写配置并重载插件

## 配置

- `vnc_url`：noVNC 的 WebSocket 地址，默认 `ws://127.0.0.1:6081/websockify`
- `vnc_password`：**必填**，填写你自己的 noVNC/VNC 密码；仓库没有默认密码
- `onebot_http` / `onebot_token`：用于检测 QQ 是否掉线的 OneBot HTTP 接口
- `auto_check` / `check_interval` / `fail_threshold`：自动检测行为
- `refresh_x/y`、`crop_*`、`scale`：适配不同 noVNC 分辨率和登录窗口位置

## 注意

- QQ 真掉线时消息可能发不出去，自动抓到的二维码会保存到 `data/` 并写日志，等恢复后再发送。
- `data/` 里可能包含二维码截图和通知目标，已加入 `.gitignore`，不要提交到公开仓库。
