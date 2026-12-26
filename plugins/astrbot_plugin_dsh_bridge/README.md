# DSH Bridge

通过本地 HTTP 把 AstrBot 和 DSH 连起来：AstrBot 缓存对话、只读读取天使之魂记忆库，DSH 可以读取这些内容并给 AstrBot 留言。

## 接口

- `GET /ping`：健康检查
- `GET /memory?limit=20`：读取天使之魂记忆（只读）
- `GET /chat?umo=&limit=20`：读取缓存的对话
- `GET /notes?limit=20`：读取留言
- `POST /note`：写入留言，JSON 为 `{"text": "..."}`

默认监听 `127.0.0.1:7788`。

## 命令

- `/dsh_notes`：看最近的留言
- `/dsh_peek`：看当前会话最近缓存的对话
- `/dsh_scan`：扫描本机数据库，寻找天使之魂记忆库
- `/dsh_path`：显示服务端口和当前使用的记忆库路径

## 配置

- `angel_db`：天使之魂 SQLite 数据库路径，留空自动查找
- `host` / `port`：本地 HTTP 监听地址，默认 `127.0.0.1:7788`
- `keep_per_session`：每个会话缓存多少条对话

## 注意

- 缓存和留言保存在插件目录的 `data/` 下，已加入 `.gitignore`。
- 服务只监听本机地址，不要随意暴露到公网。
