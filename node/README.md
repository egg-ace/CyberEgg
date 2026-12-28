# CyberEgg · Node.js
使用 Node.js 24+，无 npm 依赖。只复制 main.js 也能运行，使用默认 CommonJS 环境。平台若强制 ES 模块，请改名 main.cjs 并运行 node main.cjs。

- 在部署平台把工作目录和构建上下文设为 node，运行 node main.js 或 npm start。也可以在本目录执行 docker build -t cyberegg-node .
- 默认监听 0.0.0.0，读取 PORT，缺省 8080。首页显示北京时间、进程运行时长、启动数、各源结果和最近 30 条公开链接。/health 返回 UTC 时间与汇总数据。无认证，勿使用私有订阅。
- 没有入站端口的后台任务设置 WEB_ENABLED=false。定时任务可用 RUN_ONCE=1 执行一轮即退出。需要出站 HTTPS。
- 默认巡检 NodeSeek、Linux.do、V2EX。FEEDS 用空格分隔的公开 HTTPS 地址覆盖。支持常见 RSS 和 Atom 标题、链接。INTERVAL_SECONDS 默认 1200，每轮结束后等待 60 到 86400 秒。平台休眠时巡检会中断。
- DATA_DIR 默认 data，Docker 内 /data。持久卷需允许 node 用户写入。与 Python 版 watch.db 兼容，先备份并停止旧实例，勿共用同一数据库同时运行。
- 可选 TELEGRAM_BOT_TOKEN 和 TELEGRAM_CHAT_ID 需同时配置，先向机器人发送 /start。使用平台密钥设置，勿提交令牌。每轮最多推送 10 条，失败重试，不补发启用前的记录。
- 在本目录用 npm test 运行离线测试。
