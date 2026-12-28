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

def scan(db):
    ok = 0
    for feed in FEEDS:
        try:
            for url, title in entries(request(feed), feed):
                with db:
                    added = db.execute("INSERT OR IGNORE INTO posts VALUES(?,?,?)",
                                       (url, title, int(not (TOKEN and CHAT)))).rowcount
                if added:
                    logging.info("%s %s", title, url)
            ok += 1
        except Exception as exc:
            logging.warning("Feed %s: %s", urlsplit(feed).hostname, type(exc).__name__)
    status.update(ok=ok, matches=db.execute("SELECT count(*) FROM posts").fetchone()[0],
                  last_scan=time.strftime("%Y-%m-%d %H:%M:%S UTC", time.gmtime()))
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

class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        info = dict(status, uptime_seconds=int(time.monotonic()-START))
        if self.path == "/health":
            body = json.dumps(info).encode()
            mime = "application/json"
        elif self.path == "/":
            body = f"""<!doctype html><meta charset=utf-8><meta name=viewport content="width=device-width">
<title>CyberEgg</title><style>body{{background:#141820;color:#fafafa;font:18px/1.8 system-ui;
max-width:580px;margin:10vh auto;padding:24px}}h1{{color:#ff963e}}</style>
<h1>CyberEgg · 资源巡检</h1>运行 {info['uptime_seconds']} 秒 · 累计启动 {info['starts']} 次
<p>订阅源成功 {info['ok']} / {info['feeds']}　累计匹配 {info['matches']} 条</p>
最近巡检　{info['last_scan'] or '等待首次巡检'}""".encode()
            mime = "text/html"
        else:
            return self.send_error(404)
        self.send_response(200)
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
