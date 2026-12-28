# CyberEgg · 赛博薅蛋

轻量级单机服务器探针。上传一个文件，在手机或电脑上查看 Linux 服务器和容器的资源占用。无需主控、数据库或第三方依赖。

| 版本 | 单文件入口 | 启动命令 | Docker 构建目录 |
| --- | --- | --- | --- |
| [Node.js 24+](node/README.md) | [main.js](node/main.js) | `node main.js` | `node` |
| [Python 3.12 推荐](python/README.md) | [main.py](python/main.py) | `python3 main.py` | `python` |

## 部署

1. 任选一个版本，上传入口文件或选择对应的构建目录。
2. 在本机生成随机 UUID，例如运行 `python3 -c "import uuid; print(uuid.uuid4())"` 或 PowerShell 的 `[guid]::NewGuid()`。每个实例单独生成，保存在密码管理器中。
3. 在平台的环境变量或密钥设置里添加 `UUID`，值为上一步生成的完整字符串。不要加引号、写进源码或提交到 Git。修改后重启。
4. 对齐平台分配的端口。程序依次读取 `PORT`、`SERVER_PORT`，默认 8080。若分配 20004 且未注入变量，手动设 `PORT=20004`。
5. 打开平台提供的 HTTPS 地址，输入同一个 UUID。登录凭据仅保留在当前页面内存，刷新或退出后需重新输入。

**旧版本升级** 请在更新前先配置 UUID。应用内置的是 HTTP 服务，公网请通过平台 HTTPS 入口或提供 TLS 的反向代理访问。只有 HTTP 的公网 IP 加端口不适合直接输入访问凭据。

## 本地 Docker 示例

在仓库根目录执行，Python 版将第一行末尾的 node 改为 python。

```sh
docker build -t cyberegg ./node
export UUID="$(python3 -c 'import uuid; print(uuid.uuid4())')"
printf '%s\n' "$UUID"
docker run --rm -e UUID -p 127.0.0.1:8080:8080 cyberegg
```

仅在自己的终端查看上方输出，打开 http://127.0.0.1:8080/ 进行验证。

## 监控与配置

- 北京时间和运行时长每秒更新。CPU、内存、磁盘、网络每 5 秒采样，图表显示最近 5 分钟的浏览器采样。使用率达到 90% 时提示。
- 优先读取 Linux cgroup 配额。系统统计可能包含宿主机资源，磁盘容量不一定等于套餐限额。无数据时显示横线。
- `PLATFORM` 可手动指定平台名称，如 KataBump。通用容器环境可能无法自动区分服务商。
- `DATA_DIR` 指定启动计数存放目录，默认 data，镜像内为 /data。跨部署保留计数需要持久卷。
- `WEB_ENABLED=false` 关闭网页，仅输出监控日志。此模式无需 UUID，请限制日志访问。
- 所有配置项集中在入口文件最开头的配置区。同名环境变量优先，面板无法设置环境变量时可直接修改配置区。如果把 UUID 写进文件，不要提交到 Git。
- `THRESHOLD` 设置告警阈值，默认 90（%）。

## 告警

设置 `ALERT_URL` 后，CPU、内存或磁盘超过阈值时，探针会 GET 访问这个地址，例如一个负责发邮件的 Cloudflare Worker。请求附带两个查询参数：`title` 为 `CyberEgg 告警 · 平台名`，`msg` 为告警内容，如 `CPU 偏高 · 内存偏高`。地址里原有的参数会保留，可以用来放 Worker 的校验密钥。

```
https://alert.example.workers.dev/?key=你的密钥&title=CyberEgg+告警+·+KataBump&msg=内存偏高
```

告警内容变化时立即发送。同一告警持续时，每隔 `ALERT_INTERVAL` 分钟（默认 30）重复一次。全部恢复后状态清零，下次超标会重新发送。发送失败只在日志里记录，不重试。

## 接口与故障排查

首页只提供登录界面。数据接口 `GET /health` 需要请求头 `Authorization: Bearer <UUID>`，不要把凭据拼在 URL 里。

| 状态码 | 说明 |
| --- | --- |
| 200 | 已通过验证，查看 JSON 的 status 判断负载 |
| 401 | 缺少凭据或 UUID 不匹配，检查大小写 |
| 503 | 服务端未配置 UUID 或格式无效，请设置标准带连字符的 UUID 并重启 |

托管平台的匿名 HTTP 存活检查可指向 `/`。平台休眠、停机或回收会中断采集。

## 许可证

[MIT](LICENSE) · egg-ace
