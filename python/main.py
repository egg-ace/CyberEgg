# ==================== 配置区 ====================
# 同名环境变量优先；面板无法设置环境变量时，直接改这里的值。
CONFIG = dict(
    UUID='',            # 访问凭据，标准 UUID，网页登录和 /health 使用
    PORT=8080,          # 监听端口，PORT、SERVER_PORT 都未设置时使用
    PLATFORM='',        # 平台显示名，留空自动识别
    DATA_DIR='data',    # 启动计数存放目录
    WEB_ENABLED=True,   # False 关闭网页，只输出监控日志
    THRESHOLD=90,       # CPU、内存、磁盘告警阈值（%）
    ALERT_URL='',       # 告警时 GET 访问的地址（如 CF Worker），留空不告警
    ALERT_INTERVAL=30,  # 告警持续时的重复提醒间隔（分钟）
)
# ================================================
import hmac
import json
import os
import platform
import re
import shutil
import threading
import time
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

env = os.environ


def conf(key):
    return env.get(key) or CONFIG[key]
boot = time.monotonic()
starts = None
previous = None


def read(path):
    try:
        return Path(path).read_text(errors='replace').strip()
    except OSError:
        return ''


def authorize(key, header):
    if not re.fullmatch(r'[a-fA-F0-9]{8}-(?:[a-fA-F0-9]{4}-){3}[a-fA-F0-9]{12}', key or ''):
        return 503
    return 200 if hmac.compare_digest((header or '').encode(), ('Bearer '+key).encode()) else 401


def detect(e):
    if e.get('PLATFORM') or CONFIG['PLATFORM']:
        return e.get('PLATFORM') or CONFIG['PLATFORM']
    names = dict(KATABUMP='KataBump', DEPLOYVERA='DeployVera', RAILWAY='Railway',
                 RENDER='Render', FLY='Fly.io', K_SERVICE='Cloud Run', DYNO='Heroku')
    for key, name in names.items():
        if any(k == key or k.startswith(key + '_') for k in e):
            return name
    return 'Pterodactyl 容器' if e.get('P_SERVER_UUID') or e.get('P_SERVER_LOCATION') else '未知平台'


def port(e):
    return int(e.get('PORT') or e.get('SERVER_PORT') or CONFIG['PORT'])


def count():
    path = Path(conf('DATA_DIR')) / 'probe.starts'
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        n = int(read(path) or 0) + 1
        path.write_text(str(n))
        return n
    except (ValueError, OSError):
        return None


def cg(name):
    return read('/sys/fs/cgroup/' + name)


def cpu():
    cores = os.cpu_count() or 1
    try:
        cores = len(os.sched_getaffinity(0))
    except (AttributeError, OSError):
        pass
    limits = cg('cpu.max').split() or [cg('cpu/cpu.cfs_quota_us'), cg('cpu/cpu.cfs_period_us')]
    if len(limits) == 2 and all(x.isdigit() and int(x) for x in limits):
        cores = min(cores, int(limits[0]) / int(limits[1]))
    use = re.search(r'usage_usec (\d+)', cg('cpu.stat'))
    old = cg('cpuacct/cpuacct.usage')
    if use or old:
        return (int(use[1])/1e6 if use else int(old)/1e9), time.monotonic()*cores, cores, '容器'
    fields = read('/proc/stat').split('\n')[0].split()[1:9]
    if len(fields) < 4:
        return 0, 0, cores, '不可用'
    total = sum(map(int, fields))
    return total-sum(map(int, fields[3:5])), total, os.cpu_count() or 1, '系统'


def memory():
    limit = cg('memory.max') or cg('memory/memory.limit_in_bytes')
    used = cg('memory.current') or cg('memory/memory.usage_in_bytes')
    data = dict(re.findall(r'(\w+):\s+(\d+)', read('/proc/meminfo')))
    total = int(data.get('MemTotal', 0))*1024
    if limit.isdigit() and 0 < int(limit) <= (total or 2**60) and used.isdigit():
        return int(used), int(limit), '容器（含缓存）'
    if total and 'MemAvailable' in data:
        return total-int(data['MemAvailable'])*1024, total, '系统'
    return None, None, '不可用'


def network():
    rows = [line.split(':', 1) for line in read('/proc/net/dev').splitlines()[2:] if ':' in line]
    data = [v.split() for k, v in rows if k.strip() != 'lo' and len(v.split()) >= 9]
    return [sum(int(r[i]) for r in data) for i in (0, 8)] if data else [None, None]


def sample():
    global previous
    u, t, cores, scope = cpu()
    used, maximum, mem = memory()
    try:
        size, busy, _ = shutil.disk_usage('.')
    except OSError:
        size = busy = None
    net = network()
    now = time.monotonic()
    value = None
    rates = [None, None]
    if previous:
        a, b, old, last = previous
        if t > b and u >= a:
            value = min(100, (u-a)*100/(t-b))
        if now > last:
            rates = [round((x-y)/(now-last)) if None not in (x, y) and x >= y else None
                     for x, y in zip(net, old)]
    previous = u, t, net, now
    metrics = [[value, None], [used, maximum], [busy, size]]
    limit = float(conf('THRESHOLD'))/100
    warnings = [k+'偏高' for k, (v, m) in zip(['CPU ', '内存', '磁盘'], metrics)
                if v is not None and v >= (m or 100)*limit]
    model = re.search(r'model name\s*:\s*(.+)', read('/proc/cpuinfo'))
    return dict(platform=detect(env), starts=starts, alerts=warnings, metrics=metrics, network=net+rates,
                system=f'{platform.system()} {platform.release()} / {platform.machine()}',
                runtime='Python '+platform.python_version(), cores=round(cores, 3),
                model=model[1] if model else platform.machine(), cpuScope=scope,
                scope=f'CPU 按{scope}统计，内存按{mem}统计',
                status=' · '.join(warnings) or ('采样中' if value is None else '运行正常'))


alerted, alerted_at = '', 0.0


def send(url):
    try:
        with urllib.request.urlopen(url, timeout=10) as r:
            r.read(1024)
    except Exception as e:
        print('告警发送失败:', getattr(e, 'code', None) or type(e).__name__, flush=True)


def notify(s, now=None):
    """出现新告警时 GET 访问 ALERT_URL，附带 title 和 msg 参数；同一告警按 ALERT_INTERVAL 重复提醒。"""
    global alerted, alerted_at
    now = time.monotonic() if now is None else now
    text, url = ' · '.join(s['alerts']), conf('ALERT_URL')
    if not text:
        alerted = ''
        return False
    if not url or text == alerted and now-alerted_at < float(conf('ALERT_INTERVAL'))*60:
        return False
    alerted, alerted_at = text, now
    query = urllib.parse.urlencode(dict(title='CyberEgg 告警 · '+s['platform'], msg=text))
    target = url + ('&' if urllib.parse.urlsplit(url).query else '?') + query
    threading.Thread(target=send, args=(target,), daemon=True).start()
    return True


PAGE = """<!doctype html><html lang=zh-CN><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1"><title>CyberEgg · 单机探针</title>
<style>
[hidden]{display:none!important}#login{width:min(92%,410px);margin:15vh auto}input,button{border:1px solid #354352;background:#0b1016;border-radius:10px;padding:12px;color:inherit;font:inherit}input{width:100%;margin:14px 0}button{cursor:pointer}form button{background:#ff914d;color:#16110e;width:100%;font-weight:bold}#message{color:#ffae7b}
*{box-sizing:border-box}body{margin:0;background:#0b1016;color:#eef2f6;font:15px system-ui;font-variant-numeric:tabular-nums}main{max-width:1060px;margin:auto;padding:4vw 5%}header,section,footer{display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap}header{padding-bottom:24px;border-bottom:1px solid #27303b}strong{font-size:23px;letter-spacing:-1px}i{display:inline-block;background:#ff914d;width:19px;height:24px;border-radius:60% 60% 50% 50% / 70% 70% 40% 40%;vertical-align:-3px;margin-right:9px}small,footer,time,p{font-size:13px;color:#9caabd}h1{margin:6px 0;font-size:32px}section{margin:28px 0}article{border:1px solid #26323e;background:#131c26;padding:20px;border-radius:17px;min-width:0}#cards{display:grid;grid-template-columns:repeat(3,1fr);gap:14px}b{display:block;font-size:30px;margin:10px 0}svg{width:100%;height:64px;margin-top:16px;background:repeating-linear-gradient(#293441 0 1px,transparent 1px 21px)}#status{color:#58deb0}footer{margin:20px 0}p{line-height:1.8;margin:6px 0;overflow-wrap:anywhere}#upt{font-size:21px}#net{margin:14px 0}#net b{font-size:20px} @media(max-width:680px){#cards{grid-template-columns:1fr}article{padding:16px}#cards svg{float:right;width:34%;margin-top:8px}b{font-size:24px}h1{font-size:26px}}
</style><article id="login"><strong><i></i>CyberEgg</strong><p>单机探针 · 访问验证</p><form id="gate" method="post">
<label for="key">访问 UUID</label><input type="password" id="key" required autocomplete="off" placeholder="输入部署时设置的 UUID">
<button>查看监控</button><p role="alert" id="message"></p></form></article><main id="panel" hidden><header><strong><i></i>CyberEgg</strong><time id="clock"></time><button id="logout">退出</button></header>
<section><div><small id="status">正在连接</small><h1 id="platform">单机探针</h1><small id="sys"></small></div><div><small>探针运行时间</small><div id="upt">—</div></div></section>
<div id="cards"></div><article id="net"></article><article><small>系统信息</small><p id="info"></p><p id="scope"></p></article><footer><span id="last"></span>每 5 秒采样 · 最近 5 分钟</footer></main>
<script>
const $=id=>document.getElementById(id),hist={},fmt=n=>n==null?'—':n<1024?n+' B':n<1048576?(n/1024).toFixed(1)+' KiB':n<1073741824?(n/1048576).toFixed(1)+' MiB':(n/1073741824).toFixed(2)+' GiB'
function draw(id,title,value,detail,color,n,scale=100){
 const h=hist[id]??=[];h.push(n);if(h.length>60)h.shift()
 const top=scale||Math.max(1,...h),path=h.map((v,i)=>v==null?'':((i&&h[i-1]!=null)?'L':'M')+(60-h.length+i)*5+','+(62-60*Math.min(1,v/top))).join(' ')
 return '<svg viewBox="0 0 300 64" preserveAspectRatio="none"><path fill="none" stroke="'+color+'" stroke-width="2.5" vector-effect="non-scaling-stroke" d="'+path+'"/></svg><small>'+title+'</small><b>'+value+'</b><small>'+detail+'</small>'
}
let start,offset=0
function tick(){
 $('clock').textContent='北京时间 '+new Date(Date.now()+offset).toLocaleString('zh-CN',{timeZone:'Asia/Shanghai',hour12:false})
 if(start){let s=Math.floor((performance.now()-start)/1000);$('upt').textContent=Math.floor(s/86400)+' 天 '+[s/3600,s/60%60,s%60].map((x,i)=>String(Math.floor(i?x:x%24)).padStart(2,'0')).join(':')}
}
let token='',busy=false
$('logout').onclick=()=>location.reload()
$('gate').onsubmit=e=>{
 e.preventDefault()
 if(busy)return
 token=$('key').value.trim()
 $('key').value=''
 $('message').textContent='正在验证…'
 refresh()
}
async function refresh(){
 if(!token||busy)return
 busy=true
 try{
 const r=await fetch('/health',{cache:'no-store',redirect:'error',headers:{Authorization:'Bearer '+token},signal:AbortSignal.timeout(4500)})
 if(r.status===401||r.status===503){
   token=''
   $('panel').hidden=true
   $('login').hidden=false
   $('message').textContent=r.status===401?'UUID 不匹配，请重新输入':'请在部署环境中配置有效的 UUID 并重启'
   return
 }
 if(!r.ok)throw Error()
 $('panel').hidden=false
 $('login').hidden=true
 const d=await r.json();offset=d.now-Date.now();start=performance.now()-1000*d.uptime;tick()
 $('platform').textContent=d.platform;$('sys').textContent=d.system
 $('info').textContent=d.model+' · '+d.cores+' 核 · '+d.runtime+' · 启动 '+(d.starts||'—')+' 次'
 $('scope').textContent=d.scope+'。磁盘为工作目录所在文件系统，网络为当前网络命名空间（可能含宿主机数据）。'
 $('cards').innerHTML=['CPU','内存','磁盘'].map((k,i)=>{
 let [v,t]=d.metrics[i],n=i?(t?v/t*100:null):v
 return '<article>'+draw(k,k,n==null?'—':n.toFixed(1)+'%',i?fmt(v)+' / '+fmt(t):d.cores+' 核 · '+d.cpuScope,['#ff934d','#51d7b0','#8eabff'][i],n)+'</article>'
 }).join('')
 let [rx,tx,down,up]=d.network
 $('net').innerHTML=draw('net','网络 · 收发合计趋势','↓ '+fmt(down)+'/s　↑ '+fmt(up)+'/s','累计接收 '+fmt(rx)+'　累计发送 '+fmt(tx),'#55c5ee',down==null?null:down+up,0)
 $('status').textContent='● '+d.status;$('status').style.color=d.status==='运行正常'?'#58deb0':'#ffc16a'
 $('last').textContent='已更新 · '+$('clock').textContent.slice(-8)
 }catch{if($('panel').hidden){token='';$('message').textContent='连接失败，请重试'}
 start=null;$('status').textContent='● 连接中断 · 数据已暂停';$('status').style.color='#ff816d'}finally{busy=false}
}
tick();setInterval(tick,1000);refresh();setInterval(refresh,5000)
</script></html>
"""


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        path = self.path.split('?')[0]
        if path not in ('/', '/health'):
            return self.send_error(404)
        html = path == '/'
        if not html:
            code = authorize(conf('UUID'), self.headers.get('Authorization'))
            if code != 200:
                self.send_response(code)
                self.send_header('Cache-Control', 'no-store')
                self.end_headers()
                return
        body = (PAGE if html else json.dumps(dict(state, now=int(time.time()*1000),
                                                  uptime=time.monotonic()-boot))).encode()
        self.send_response(200)
        self.send_header('X-Frame-Options', 'DENY')
        self.send_header('Content-Type', ('text/html' if html else 'application/json')+'; charset=utf-8')
        self.send_header('Cache-Control', 'no-store')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


if __name__ == '__main__':
    starts = count()
    state = sample()
    web = str(conf('WEB_ENABLED')).lower() not in ('0', 'false')
    if web:
        server = ThreadingHTTPServer(('0.0.0.0', port(env)), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        print('CyberEgg listening on', port(env), flush=True)
    while True:
        time.sleep(5)
        state = sample()
        notify(state)
        if not web:
            print(json.dumps(state, ensure_ascii=False), flush=True)
