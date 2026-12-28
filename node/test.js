const test=require('node:test');
const assert=require('node:assert/strict');
const http=require('node:http');
process.env.FEEDS='https://one.test/ https://two.test/';
process.env.TELEGRAM_BOT_TOKEN='fake';
process.env.TELEGRAM_CHAT_ID='test';
const app=require('./main');
test('RSS, Atom, filtering',()=>{
  const xml='<rss><channel><item><title><![CDATA[免费VPS]]></title><link>https://a.test/#x</link></item><item><title>free cake</title><link>/x</link></item></channel></rss>';
  assert.deepEqual(app.entries(xml,'https://one.test/'),[['https://a.test/','免费VPS']]);
  assert.equal(app.duration(90061),'1天 1时 1分 1秒');
});
test('deduplication, retry, dashboard, health',async t=>{
  const db=app.init(':memory:');
  t.after(()=>db.close());
  let calls=0;
  async function fake(url,data){
    if(data){if(++calls===1)throw Error();return '{"ok":true}';}
    if(url.includes('two.test'))throw Error('HTTP 403');
    return '<feed><entry><title>Free VPS &lt;script&gt;</title><link href="/x"/></entry></feed>';
  }
  for(let i=0;i<3;i++)await app.scan(db,fake);
  assert.equal(calls,2);
  assert.match(app.panel(10),/HTTP 403/);
  assert.match(app.panel(10),/Free VPS &lt;script&gt;/);
  const server=http.createServer(app.handle);
  await new Promise(r=>server.listen(0,'127.0.0.1',r));
  t.after(()=>server.close());
  const url='http://127.0.0.1:'+server.address().port;
  const health=await (await fetch(url+'/health')).json();
  assert.equal(health.ok,1);
  assert.equal(health.matches,1);
  assert.match(await (await fetch(url)).text(),/北京时间/);
});
