# CyberEgg · Node.js 单机探针

使用 Node.js 24+，执行 `node main.js`。CommonJS 环境，无需 npm install。测试命令为 `npm test`。

仅用标准库，无需数据库或主控。建议 Linux。单文件上传时保留入口文件名并重启，Docker 构建上下文选当前目录。旧版订阅及通知配置不再使用，旧数据库不会被删除。

- 访问 http://localhost:8080/ 或平台分配的地址。端口按 PORT、SERVER_PORT、8080 顺序选择。监听所有网卡，启动前设置 UUID 环境变量为随机生成的标准 UUID。网页输入同一值，/health 需 Authorization: Bearer <UUID>。公网请通过 HTTPS 访问，详见[部署指南](https://github.com/egg-ace/CyberEgg/blob/main/README.md)。
- PLATFORM 可指定显示名。自动识别依赖环境变量，通用面板无法可靠判断服务商。没有入站端口时设 WEB_ENABLED=false，指标输出到日志。
- DATA_DIR 默认 data，镜像内 /data。可写时记录启动次数，需持久卷才能跨重建保留。趋势只保留浏览器本次打开的最近 60 个样本。
- 配置项都在 main.js 开头的 CONFIG，同名环境变量优先。设置 ALERT_URL 后超过阈值会 GET 访问该地址发送告警，详见[告警](https://github.com/egg-ace/CyberEgg/blob/main/README.md#告警)。
- 每 5 秒采样，CPU、内存或磁盘达到 THRESHOLD（默认 90%）会提示。首次采样暂无速率。页面离线只表示浏览器无法访问探针。进程停止或平台休眠时不会采集。
- 优先读取常见 Linux cgroup 路径中的 CPU 限额、用量与内存上限。没有可用限额时可能展示系统信息。磁盘为工作目录文件系统，网速按非回环网卡合计，累计值来自系统计数器。不能据此推断套餐剩余流量或磁盘配额。
