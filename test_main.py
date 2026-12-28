import sqlite3, unittest, threading, json
from unittest.mock import patch
from urllib.request import urlopen
import main as m

class Test(unittest.TestCase):
    def test_feed(self):
        data = b'<rss><channel><item><title>Free VPS</title><link>https://a/1#x</link></item><item><title>Free book</title><link>https://a/b</link></item></channel></rss>'
        self.assertEqual(list(m.entries(data,'https://a')), [('https://a/1','Free VPS')])

    @patch.multiple(m, FEEDS=['https://a'], TOKEN='fake', CHAT='1')
    def test_retry(self):
        db = sqlite3.connect(':memory:')
        m.init(db)
        data = '<feed xmlns="urn:atom"><entry><title>免费域名</title><link href="/item"/></entry></feed>'.encode()
        with patch.object(m,'request',side_effect=[data,TimeoutError(),data,b'{"ok":true}',data]) as req:
            for _ in range(3):
                m.scan(db)
            self.assertEqual(req.call_count,5)
            self.assertEqual(db.execute('SELECT sent FROM posts').fetchall(),[(1,)])
        db.close()

    def test_http(self):
        with m.ThreadingHTTPServer(('127.0.0.1',0),m.Handler) as s:
            threading.Thread(target=s.serve_forever,daemon=True).start()
            base='http://127.0.0.1:'+str(s.server_port)
            with urlopen(base+'/health') as r:
                self.assertIn('uptime_seconds',json.load(r))
            with urlopen(base) as r:
                self.assertIn(b'CyberEgg',r.read())
            s.shutdown()
