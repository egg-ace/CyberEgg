"""CyberEgg — RSS/Atom watcher. Python 3.11+, no dependencies."""
import os, re, time, json, sqlite3, html, threading, logging
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.request import Request, urlopen
from urllib.parse import urljoin, urlsplit
from xml.etree import ElementTree as ET

START = time.monotonic()
DATA = Path(os.getenv("DATA_DIR", "data"))
INTERVAL = max(60, int(os.getenv("INTERVAL_SECONDS", "1200")))
FEEDS = os.getenv("FEEDS", "https://rss.nodeseek.com/ https://linux.do/latest.rss https://www.v2ex.com/index.xml").split()
TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")
CHAT = os.getenv("TELEGRAM_CHAT_ID")
DEALS = re.compile(r"免费|白嫖|补货|重开|恢复注册|开放注册|取消绑卡|免绑卡|不绑卡|限免|赠送|free|restock|reopen|no credit card|back in stock", re.I)
TECH = re.compile(r"vps|服务器|主机|云电脑|容器|云桌面|域名|docker|token|api|数据库|对象存储|hosting|domain|cloud|server|container|gpu|算力|小鸡", re.I)
status = {"starts": 0, "feeds": len(FEEDS), "ok": 0, "matches": 0, "last_scan": None}
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")

def request(url, payload=None):
    if urlsplit(url).scheme != "https":
        raise ValueError("HTTPS only")
    data = json.dumps(payload).encode() if payload else None
    headers = {"User-Agent": "CyberEgg/1.0", "Accept-Encoding": "identity"}
    if data:
        headers["Content-Type"] = "application/json"
    with urlopen(Request(url, data, headers), timeout=15) as response:
        body = response.read(4000001)
        if len(body) > 4000000:
            raise ValueError("Feed too large")
        return body

def entries(body, base):
    if b"<!ENTITY" in body.upper():
        raise ValueError("Entities disabled")
    root = ET.fromstring(body)
    for node in root.iter():
        node.tag = node.tag.split("}")[-1]
    if root.tag not in ("rss", "feed", "RDF"):
        raise ValueError("Not a feed")
    for item in root.findall(".//item") + root.findall(".//entry"):
        title = " ".join(html.unescape(item.findtext("title", "")).split())[:300]
        link = next((n.get("href") or n.text for n in item.findall("link")
                     if n.get("rel", "alternate") == "alternate"), None)
        if not link or not (DEALS.search(title) and TECH.search(title)):
            continue
        url = urljoin(base, link.strip()).split("#")[0]
        if urlsplit(url).scheme in ("http", "https") and len(url) <= 1800:
            yield url, title

def init(db):
    with db:
        db.execute("CREATE TABLE IF NOT EXISTS posts(url TEXT PRIMARY KEY,title TEXT, sent INTEGER)")
        db.execute("CREATE TABLE IF NOT EXISTS counter(n INTEGER)")
        if not db.execute("UPDATE counter SET n=n+1").rowcount:
            db.execute("INSERT INTO counter VALUES(1)")
        status["starts"] = db.execute("SELECT n FROM counter").fetchone()[0]

        status.update(recent=latest(db), matches=db.execute("SELECT count(*) FROM posts").fetchone()[0])

def scan(db):
    ok = 0
    sources = []
    for feed in FEEDS:
        try:
            found = list(entries(request(feed), feed))
            for url, title in found:
                with db:
                    added = db.execute("INSERT OR IGNORE INTO posts VALUES(?,?,?)",
                                       (url, title, int(not (TOKEN and CHAT)))).rowcount
                if added:
                    logging.info("%s %s", title, url)
            ok += 1
            sources.append((urlsplit(feed).hostname or "RSS", True, f"成功 · 匹配 {len(found)} 条"))
        except Exception as exc:
            error = f"HTTP {exc.code}" if hasattr(exc, "code") else type(exc).__name__
            sources.append((urlsplit(feed).hostname or "RSS", False, "失败 · "+error))
            logging.warning("Feed %s: %s", urlsplit(feed).hostname, type(exc).__name__)
    now = time.time()
    status.update(sources=sources, recent=latest(db),
                  beijing=time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime(now+28800)),
                  ok=ok, matches=db.execute("SELECT count(*) FROM posts").fetchone()[0],
                  last_scan=time.strftime("%Y-%m-%d %H:%M:%S UTC", time.gmtime(now)))
    if TOKEN and CHAT:
        for url, title in db.execute("SELECT url,title FROM posts WHERE sent=0 ORDER BY rowid LIMIT 10").fetchall():
            try:
                result = request("https://api.telegram.org/bot"+TOKEN+"/sendMessage",
                                 {"chat_id": CHAT, "text": title+"\n"+url, "disable_web_page_preview": True})
                if not json.loads(result)["ok"]:
                    break
                with db:
                    db.execute("UPDATE posts SET sent=1 WHERE url=?", (url,))
                time.sleep(1)
            except Exception as exc:
                logging.warning("Telegram retry next scan: %s", type(exc).__name__)
                break

def worker():
    with sqlite3.connect(DATA/"watch.db") as db:
        init(db)
        while True:
            scan(db)
            time.sleep(INTERVAL)

def duration(seconds):
    days, rest = divmod(seconds, 86400)
    hours, rest = divmod(rest, 3600)
    minutes, seconds = divmod(rest, 60)
    return (f"{days}天 " if days else "") + f"{hours:02}时 {minutes:02}分 {seconds:02}秒"

def latest(db):
    rows = db.execute("SELECT url,title FROM posts ORDER BY rowid DESC LIMIT 30")
    return [(u,t) for u,t in rows if re.match(r"^https?://", u, re.I)]

def panel(info):
    esc = html.escape
    sources = ""
    for name, passed, result in info.get("sources", []):
        color = "green" if passed else "red"
        sources += f'<li><b>{esc(name)}</b><span class="{color}">{esc(result)}</span></li>'
    links = "".join(f'<li><a href="{esc(url)}" target="_blank" rel="noopener noreferrer">{esc(title)} ↗</a></li>'
                    for url,title in info.get("recent", []))
    return f"""<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="referrer" content="no-referrer"><title>CyberEgg · 资源巡检</title>
<style>
*{{box-sizing:border-box}}body{{background:#10131a;color:#f5f6fa;font:16px/1.6 system-ui;margin:0}}
main{{margin:auto;max-width:820px;padding:28px 18px}}h1{{color:#ffa554;font-size:28px;margin:0}}
p,small{{color:#bbc4d3}}p{{font-size:14px;margin:6px 0 22px}}h2{{font-size:18px;margin:26px 0 10px}}
section{{display:grid;grid-template-columns:repeat(3,1fr);gap:10px}}
article,ul,header{{background:#1c222e;border:1px solid #303847;border-radius:14px}}
article,header{{padding:14px}}header{{margin-bottom:10px}}strong{{font-size:22px;display:block}}
ul{{list-style:none;margin:0;padding:0 15px}}li{{padding:13px 0;overflow-wrap:anywhere;display:flex;justify-content:space-between;gap:10px}}
li+li{{border-top:1px solid #323a49}}span{{text-align:right}}.green{{color:#75dfb6}}.red{{color:#ff9990}}
a{{color:#f3f5fc;text-decoration:none;display:block;width:100%}}a:hover,a:focus{{color:#ffae62;text-decoration:underline}}
@media(max-width:420px){{article{{padding:10px}}small{{font-size:12px}}}}
</style><main><h1>CyberEgg · 资源巡检</h1>
<p>最近巡检 · 北京时间 {info.get('beijing','等待首次巡检')}</p>
<header><small>本次运行时长</small><strong>{duration(info['uptime_seconds'])}</strong></header>
<section><article><small>累计启动</small><strong>{info['starts']}</strong></article>
<article><small>成功源数</small><strong>{info['ok']}/{info['feeds']}</strong></article>
<article><small>累计匹配</small><strong>{info['matches']}</strong></article></section>
<h2>订阅源状态</h2><ul>{sources or '<li>正在巡检…</li>'}</ul>
<h2>最近收录 · {len(info.get('recent', []))} 条</h2><ul>{links or '<li>暂无匹配资源</li>'}</ul>
<p>最多显示 30 条 · 刷新查看最新状态</p></main></html>""".encode()

class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        info = dict(status, uptime_seconds=int(time.monotonic()-START))
        if self.path == "/health":
            body = json.dumps({k: info[k] for k in ("starts","feeds","ok","matches","last_scan","uptime_seconds")}).encode()
            mime = "application/json"
        elif self.path == "/":
            body = panel(info)
            mime = "text/html"
        else:
            return self.send_error(404)
        self.send_response(200)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Type", mime+"; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

if __name__ == "__main__":
    if not FEEDS or bool(TOKEN) != bool(CHAT):
        raise SystemExit("Set FEEDS and supply both Telegram settings or neither")
    DATA.mkdir(parents=True, exist_ok=True)
    server = ThreadingHTTPServer(("0.0.0.0", int(os.getenv("PORT", "8080"))), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    worker()
