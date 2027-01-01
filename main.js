'use strict'
// ==================== 配置区 ====================
// 同名环境变量优先；面板无法设置环境变量时，直接改这里的值。
const CONFIG = {
  UUID: '',           // 访问凭据，标准 UUID，网页登录和 /health 使用
  PORT: 8080,         // 监听端口，PORT、SERVER_PORT 都未设置时使用
  PLATFORM: '',       // 平台显示名，留空自动识别
  DATA_DIR: 'data',   // 启动计数存放目录
  WEB_ENABLED: true,  // false 关闭网页，只输出监控日志
  THRESHOLD: 90,      // CPU、内存、磁盘告警阈值（%）
  ALERT_URL: '',      // 告警时 GET 访问的地址（如 CF Worker），留空不告警
  ALERT_INTERVAL: 30, // 告警持续时的重复提醒间隔（分钟）
}
// ================================================
const fs = require('node:fs'), os = require('node:os'), http = require('node:http')
const { timingSafeEqual } = require('node:crypto')
const env = process.env
const conf = k => env[k] || CONFIG[k]
function authorize(key, header) {
  if (!key || key.length !== 36 || !/^[a-f0-9]{8}-(?:[a-f0-9]{4}-){3}[a-f0-9]{12}$/i.test(key)) return 503
  const actual = Buffer.from(header || ''), expected = Buffer.from('Bearer ' + key)
  return actual.length === expected.length && timingSafeEqual(actual, expected) ? 200 : 401
}
function read(path) { try { return fs.readFileSync(path, 'utf8').trim() } catch { return '' } }
function platform(e) {
  if (e.PLATFORM || CONFIG.PLATFORM) return e.PLATFORM || CONFIG.PLATFORM
  for (const [key, name] of Object.entries({ KATABUMP: 'KataBump', DEPLOYVERA: 'DeployVera', RAILWAY: 'Railway', RENDER: 'Render', FLY: 'Fly.io', K_SERVICE: 'Cloud Run', DYNO: 'Heroku' })) {
    if (Object.keys(e).some(k => k === key || k.startsWith(key + '_'))) return name
  }
  return e.P_SERVER_UUID || e.P_SERVER_LOCATION ? 'Pterodactyl 容器' : '未知平台'
}
function port(e) { return Number(e.PORT || e.SERVER_PORT || CONFIG.PORT) }
function count() {
  const dir = conf('DATA_DIR'), file = dir + '/probe.starts'
  try { fs.mkdirSync(dir, { recursive: true }); const n = (Number(read(file)) || 0) + 1; fs.writeFileSync(file, String(n)); return n } catch { return null }
}
const cg = p => read('/sys/fs/cgroup/' + p)
const nums = s => s ? s.split(/\s+/).map(Number) : []
function cpu() {
  let [quota, period] = nums(cg('cpu.max'))
  if (!period) { quota = +cg('cpu/cpu.cfs_quota_us'); period = +cg('cpu/cpu.cfs_period_us') }
  let cores = os.availableParallelism()
  if (quota > 0 && period > 0) cores = Math.min(cores, quota / period)
  const use = cg('cpu.stat').match(/usage_usec (\d+)/)?.[1], old = cg('cpuacct/cpuacct.usage')
  if (use || old) return [use ? use / 1e6 : old / 1e9, performance.now() / 1000 * cores, cores, '容器']
  const data = nums(read('/proc/stat').split('\n')[0].replace(/^cpu\s+/, '')).slice(0, 8)
  const total = data.reduce((a, b) => a + b, 0)
  return [total - data[3] - (data[4] || 0), total, os.cpus().length, '系统']
}
function memory() {
  const limit = Number(cg('memory.max') || cg('memory/memory.limit_in_bytes'))
  const used = cg('memory.current') || cg('memory/memory.usage_in_bytes')
  if (limit > 0 && limit <= os.totalmem() && used) return [+used, limit, '容器（含缓存）']
  const free = Number(read('/proc/meminfo').match(/MemAvailable:\s+(\d+)/)?.[1]) * 1024 || os.freemem()
  return [os.totalmem() - free, os.totalmem(), '系统']
}
function disk() {
  try { const s = fs.statfsSync('.'); return [(s.blocks - s.bfree) * s.bsize, s.blocks * s.bsize] } catch { return [null, null] }
}
function network() {
  let rx = 0, tx = 0, ok = false
  for (const line of read('/proc/net/dev').split('\n').slice(2)) {
    const [name, data] = line.split(':')
    if (name.trim() === 'lo' || !data) continue
    const a = nums(data.trim()); rx += a[0]; tx += a[8]; ok = true
  }
  return ok ? [rx, tx] : [null, null]
}
let prev, starts
function sample() {
  const [u, t, c, scope] = cpu(), [used, max, mem] = memory(), [a, b] = disk(), [rx, tx] = network(), now = performance.now() / 1000
  const value = prev && t > prev.t && u >= prev.u ? Math.min(100, 100 * (u - prev.u) / (t - prev.t)) : null
  const rate = (x, y) => x != null && y != null && x >= y && now > prev.now ? Math.round((x - y) / (now - prev.now)) : null
  const speeds = [rx, tx, rate(rx, prev?.rx), rate(tx, prev?.tx)]
  prev = { u, t, rx, tx, now }
  const limit = Number(conf('THRESHOLD')) / 100
  const alerts = [value >= limit * 100 && 'CPU 偏高', max && used >= max * limit && '内存偏高', b && a >= b * limit && '磁盘偏高'].filter(Boolean)
  return {
    now: Date.now(), alerts, uptime: process.uptime(), starts, platform: platform(env), system: os.type() + ' ' + os.release() + ' / ' + os.arch(),
    model: os.cpus()[0]?.model || '未知 CPU', runtime: 'Node ' + process.version, cores: +c.toFixed(3), cpuScope: scope,
    scope: 'CPU 按' + scope + '统计，内存按' + mem + '统计', metrics: [[value, null], [used, max], [a, b]], network: speeds,
    status: alerts.join(' · ') || (value == null ? '采样中' : '运行正常')
  }
}
let alerted = '', alertedAt = 0
// 出现新告警时 GET 访问 ALERT_URL，附带 title 和 msg 参数；同一告警按 ALERT_INTERVAL 重复提醒
function notify(s, now = Date.now()) {
  const text = s.alerts.join(' · '), url = conf('ALERT_URL')
  if (!text) { alerted = ''; return false }
  if (!url || text === alerted && now - alertedAt < Number(conf('ALERT_INTERVAL')) * 60000) return false
  alerted = text; alertedAt = now
  const target = new URL(url)
  target.searchParams.set('title', 'CyberEgg 告警 · ' + s.platform)
  target.searchParams.set('msg', text)
  fetch(target, { signal: AbortSignal.timeout(10000) })
    .then(r => { if (!r.ok) console.error('告警发送失败: HTTP', r.status) }, e => console.error('告警发送失败:', e.message))
  return true
}
const page = `<!doctype html><html lang=zh-CN><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1"><title>CyberEgg · 单机探针</title>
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
`
if (require.main === module) {
  starts = count()
  let state = sample()
  const web = !['0', 'false'].includes(String(conf('WEB_ENABLED')))
  setInterval(() => { state = sample(); notify(state); if (!web) console.log(JSON.stringify(state)) }, 5000)
  if (web) http.createServer((req, res) => {
    const url = req.url.split('?')[0]
    if (!['/', '/health'].includes(url)) { res.writeHead(404); return res.end() }
    res.setHeader('Cache-Control', 'no-store')
    res.setHeader('X-Frame-Options', 'DENY')
    if (url === '/health') {
      const code = authorize(conf('UUID'), req.headers.authorization)
      if (code !== 200) { res.writeHead(code); return res.end() }
    }
    res.setHeader('Content-Type', (url === '/' ? 'text/html' : 'application/json') + '; charset=utf-8')
    res.end(url === '/' ? page : JSON.stringify({ ...state, now: Date.now(), uptime: process.uptime() }))
  }).listen(port(env), '0.0.0.0', () => console.log('CyberEgg listening on', port(env)))
}
module.exports = { authorize, platform, port, sample, notify, CONFIG }
