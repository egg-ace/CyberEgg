# CyberEgg

用 Python 3.11+ 监控免费开发资源，无第三方依赖。默认每轮结束后等待 20 分钟，检查 NodeSeek、Linux.do、V2EX 的 RSS/Atom 标题。首次扫描也处理源内已有条目。命中关键词后按链接去重，输出到日志，可推送 Telegram。订阅源可能受限，状态页显示上一轮成功数。

## 启动

本机运行 `python3 main.py`。容器平台选择仓库 python 目录作为构建上下文，选用其中的 Dockerfile，端口 8080。也可以本地执行

    docker build -t cyberegg .
    docker run -d --name cyberegg --restart unless-stopped -p 127.0.0.1:8080:8080 -v cyberegg-data:/data cyberegg

打开 http://localhost:8080/ 查看运行时长、启动次数和巡检统计。/health 返回 JSON，HTTP 200 只表示 Web 服务可响应，检查 last_scan 和 ok 判断采集状态。页面无认证，只展示统计。日志用 docker logs cyberegg 查看。

## 环境变量

- PORT 默认 8080，INTERVAL_SECONDS 默认 1200，最低 60。
- FEEDS 用空格分隔的公开 HTTPS 订阅地址，设置后替换默认列表。修改 main.py 中 DEALS 和 TECH 调整筛选，两组都需匹配。
- DATA_DIR 默认 data，镜像内为 /data。挂载可写持久卷给 UID 10001 以保留去重和计数。同一数据库只运行一个副本。
- TELEGRAM_BOT_TOKEN 与 TELEGRAM_CHAT_ID 同时设置才推送。先给机器人发 /start，使用平台密钥设置，勿提交凭据。每轮最多 10 条，失败下轮重试。此前未配置时记录的条目不会补发。

单元测试用 python3 -m unittest。平台休眠或回收会中断巡检，本程序不模拟负载，也不保证避免回收。
