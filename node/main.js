// CyberEgg | Node.js 24+ | node main.js | WEB_ENABLED=false for workers
'use strict';
const http = require('node:http');
const { DatabaseSync } = require('node:sqlite');
const fs = require('node:fs');
const path = require('node:path');
const { setTimeout: delay } = require('node:timers/promises');
const env = process.env;
const feeds = (env.FEEDS || 'https://rss.nodeseek.com/ https://linux.do/latest.rss https://www.v2ex.com/index.xml').trim().split(/\s+/);
const token = env.TELEGRAM_BOT_TOKEN, chat = env.TELEGRAM_CHAT_ID;
const interval = Math.min(86400, Math.max(60, Number(env.INTERVAL_SECONDS) || 1200));
const deals = /免费|白嫖|补货|重开|恢复注册|开放注册|取消绑卡|免绑卡|不绑卡|限免|赠送|free|restock|reopen|no credit card|back in stock/i;
const tech = /vps|服务器|主机|云电脑|容器|云桌面|域名|docker|token|api|数据库|对象存储|hosting|domain|cloud|server|container|gpu|算力|小鸡/i;
const state = { starts: 0, feeds: feeds.length, ok: 0, matches: 0, last_scan: null };
let sources = [], recent = [], beijing = '等待首次巡检';

function escapeHTML(s) {
  return s.replace(/[&<>"]/g, c => ({'&':'&amp;', '<':'&lt;', '>':'&gt;', '"':'&quot;'}[c]));
}
function decode(s) {
  return s.replace(/&(amp|apos|lt|gt|quot|#\d+|#x[\da-f]+);/gi, (m,k) => {
    if (k[0] !== '#') return {amp:'&',apos:"'",lt:'<',gt:'>',quot:'"'}[k] || m;
    const n = Number(k.slice(1).replace(/^x/i,'0x'));
    return n <= 0x10ffff ? String.fromCodePoint(n) : m;
  });
}
// Extract common RSS 2.0 and Atom fields without resolving XML entities.
function entries(xml, base) {
  xml = xml.replace(/<!--[\s\S]*?-->/g,'');
  if (!/<(?:[\w.-]+:)?(?:rss|feed|RDF)\b/i.test(xml)) throw Error('InvalidFeed');
  const hits = [];
  for (const block of xml.split(/<(?:[\w.-]+:)?(?:item|entry)\b[^>]*>/i).slice(1)) {
    const part = block.split(/<\/(?:[\w.-]+:)?(?:item|entry)>/i,1)[0];
    const raw = part.match(/<(?:\w+:)?title\b[^>]*>([\s\S]*?)<\/(?:\w+:)?title>/i)?.[1] || '';
    const title = decode(raw.replace(/<!\[CDATA\[([\s\S]*?)\]\]>/g,'$1').replace(/<[^>]+>/g,'')).replace(/\s+/g,' ').trim().slice(0,300);
    if (!deals.test(title) || !tech.test(title)) continue;
    for (const m of part.matchAll(/<(?:\w+:)?link\b([^>]*)>([^<]*)/gi)) {
      const rel = m[1].match(/\brel\s*=\s*["']([^"']+)/i)?.[1];
      if (rel && rel !== 'alternate') continue;
      const link = m[1].match(/\bhref\s*=\s*["']([^"']+)/i)?.[1] || m[2].trim();
      if (!link) continue;
      try {
        const u = new URL(decode(link),base);
        u.hash = '';
        if (!/^https?:$/.test(u.protocol) || u.username || u.password || u.href.length > 1800) continue;
        hits.push([u.href,title]);
        break;
      } catch { continue; }
    }
  }
  return hits;
}
async function get(url, payload) {
  if (new URL(url).protocol !== 'https:') throw Error('HTTPS only');
  const opts = {signal: AbortSignal.timeout(15000), headers:{'User-Agent':'CyberEgg/1.0'}};
  if (payload) Object.assign(opts,{method:'POST',redirect:'error',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)});
  const res = await fetch(url,opts);
  if (!res.ok) { await res.body?.cancel(); throw Error('HTTP '+res.status); }
  let size=0; const parts=[];
  for await (const b of res.body) {
    if ((size+=b.length)>4000000) throw Error('TooLarge');
    parts.push(b);
  }
  return Buffer.concat(parts).toString();
}
function refresh(db) {
  state.matches=db.prepare('SELECT count(*) AS n FROM posts').get().n;
  recent=db.prepare('SELECT title,url FROM posts ORDER BY rowid DESC LIMIT 30').all();
}
function init(file) {
  const db=new DatabaseSync(file);
  db.exec('CREATE TABLE IF NOT EXISTS posts(url TEXT PRIMARY KEY,title TEXT,sent INTEGER); CREATE TABLE IF NOT EXISTS counter(n INTEGER); INSERT INTO counter SELECT 0 WHERE NOT EXISTS(SELECT 1 FROM counter); UPDATE counter SET n=n+1;');
  state.starts=db.prepare('SELECT n FROM counter').get().n;
  refresh(db);
  return db;
}
async function scan(db, request=get) {
  const results=[];
  const add=db.prepare('INSERT OR IGNORE INTO posts VALUES(?,?,?)');
  for(const feed of feeds) {
    let name='RSS';
    try {
      name=new URL(feed).hostname;
      const hits=entries(await request(feed),feed);
      for(const [url,title] of hits) {
        if (add.run(url,title,token && chat ? 0 : 1).changes) console.log(title,url);
      }
      results.push([name,true,'成功 · 匹配 '+hits.length+' 条']);
    } catch(e) {
      const reason=/^(HTTP \d+|TooLarge|InvalidFeed)$/.test(e.message)?e.message:e.name;
      console.warn(name,reason);
      results.push([name,false,'失败 · '+reason]);
    }
  }
  sources=results;
  state.ok=results.filter(r=>r[1]).length;
  const now=Date.now();
  const fmt=t=>new Date(t).toISOString().slice(0,19).replace('T',' ');
  state.last_scan=fmt(now)+' UTC';
  beijing=fmt(now+28800000);
  refresh(db);
  console.log(beijing,'北京时间',state.ok+'/'+state.feeds,'累计匹配',state.matches);
  if (!token || !chat) return;
  for(const {url,title} of db.prepare('SELECT url,title FROM posts WHERE sent=0 ORDER BY rowid LIMIT 10').all()) {
    try {
      const response=await request('https://api.telegram.org/bot'+token+'/sendMessage',{chat_id:chat,text:title+'\n'+url,disable_web_page_preview:true});
      if (!JSON.parse(response).ok) break;
      db.prepare('UPDATE posts SET sent=1 WHERE url=?').run(url);
      await delay(1000);
    } catch { console.warn('Telegram 发送失败，下轮重试'); break; }
  }
}
function duration(t) {
  const days=Math.floor(t/86400);
  return (days?days+'天 ':'')+Math.floor(t/3600)%24+'时 '+Math.floor(t/60)%60+'分 '+t%60+'秒';
}
function panel(t) {
  const rows=sources.map(([name,ok,msg])=>'<li>'+escapeHTML(name)+'<span class="'+(ok?'green':'red')+'">'+escapeHTML(msg)+'</span></li>').join('');
  const links=recent.filter(r=>/^https?:\/\//i.test(r.url)).map(r=>'<li><a target="_blank" rel="noopener noreferrer" href="'+escapeHTML(r.url)+'">'+escapeHTML(r.title)+' ↗</a></li>').join('');
  return `<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="referrer" content="no-referrer"><title>CyberEgg · 资源巡检</title>
<style>
*{box-sizing:border-box}body{background:#10131a;color:#f5f6fa;font:16px/1.6 system-ui;margin:0}
main{margin:auto;max-width:820px;padding:28px 18px}h1{color:#ffa554;font-size:28px;margin:0}
p,small{color:#bbc4d3}p{font-size:14px;margin:6px 0 22px}h2{font-size:18px;margin:26px 0 10px}
section{display:grid;grid-template-columns:repeat(3,1fr);gap:10px}
article,ul,header{background:#1c222e;border:1px solid #303847;border-radius:14px}
article,header{padding:14px}header{margin-bottom:10px}strong{font-size:22px;display:block}
ul{list-style:none;margin:0;padding:0 15px}li{padding:13px 0;overflow-wrap:anywhere;display:flex;justify-content:space-between;gap:10px}
li+li{border-top:1px solid #323a49}span{text-align:right}.green{color:#75dfb6}.red{color:#ff9990}
a{color:#f3f5fc;text-decoration:none;display:block;width:100%}a:hover,a:focus{color:#ffae62;text-decoration:underline}
@media(max-width:420px){article{padding:10px}small{font-size:12px}}
</style><main><h1>CyberEgg · 资源巡检</h1>
<p>最近巡检 · 北京时间 ${beijing}</p>
<header><small>本次运行时长</small><strong>${duration(t)}</strong></header>
<section><article><small>累计启动</small><strong>${state.starts}</strong></article>
<article><small>成功源数</small><strong>${state.ok}/${state.feeds}</strong></article>
<article><small>累计匹配</small><strong>${state.matches}</strong></article></section>
<h2>订阅源状态</h2><ul>${rows || '<li>正在巡检…</li>'}</ul>
<h2>最近收录 · ${recent.length} 条</h2><ul>${links || '<li>暂无匹配资源</li>'}</ul>
<p>最多显示 30 条 · 刷新查看最新状态</p></main></html>`;
}
function handle(req,res) {
  const t=Math.floor(process.uptime());
  const route=req.url.split('?')[0];
  res.setHeader('Cache-Control','no-store');
  res.setHeader('Content-Type',route==='/health'?'application/json':'text/html; charset=utf-8');
  if (route==='/health') res.end(JSON.stringify({...state,uptime_seconds:t}));
  else if (route==='/') res.end(panel(t));
  else {res.statusCode=404;res.end('Not found');}
}
async function main() {
  if (!!token!==!!chat) throw Error('Set both Telegram variables or neither');
  const dir=env.DATA_DIR||'data';
  fs.mkdirSync(dir,{recursive:true});
  const db=init(path.join(dir,'watch.db'));
  if (env.RUN_ONCE!=='1' && !/^(false|0|off|no)$/i.test(env.WEB_ENABLED||'')) {
    http.createServer(handle).listen(Number(env.PORT||8080),'0.0.0.0');
  }
  do {
    await scan(db);
    if (env.RUN_ONCE==='1') break;
    await delay(interval*1000);
  } while(true);
  db.close();
}
if (require.main===module) main().catch(e=>{console.error(e.message);process.exit(1);});
module.exports={entries,init,scan,handle,duration,panel};
