import unittest
from unittest.mock import patch
import main


class ProbeTest(unittest.TestCase):
    def test_config(self):
        self.assertEqual(main.port({}), 8080)
        self.assertEqual(main.port(dict(SERVER_PORT='20004')), 20004)
        self.assertEqual(main.port(dict(PORT='3000', SERVER_PORT='20004')), 3000)
        self.assertEqual(main.detect(dict(PLATFORM='KataBump')), 'KataBump')
        self.assertEqual(main.detect(dict(RAILWAY_PROJECT_ID='x')), 'Railway')
        self.assertEqual(main.detect({}), '未知平台')

    def test_limits(self):
        values = {'cpu.max':'25000 100000', 'cpu.stat':'usage_usec 3000000',
                  'memory.max':'322961408', 'memory.current':'123456'}
        with patch.object(main, 'cg', lambda k: values.get(k, '')):
            self.assertEqual(main.cpu()[2], .25)
            self.assertEqual(main.memory()[:2], (123456, 322961408))

    def test_sample(self):
        with patch.object(main, 'previous', None):
            self.assertIsNone(main.sample()['metrics'][0][0])
            self.assertEqual(len(main.sample()['network']), 4)

    def test_auth(self):
        import uuid
        key = str(uuid.uuid4())
        self.assertEqual(main.authorize(None, None), 503)
        self.assertEqual(main.authorize('bad', 'Bearer bad'), 503)
        self.assertEqual(main.authorize(key, None), 401)
        self.assertEqual(main.authorize(key, 'Bearer '+str(uuid.uuid4())), 401)
        self.assertEqual(main.authorize(key, 'Bearer '+key), 200)
