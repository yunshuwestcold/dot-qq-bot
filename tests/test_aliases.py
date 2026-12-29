import json
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch
import test_live_admin as desk


class AliasTests(unittest.TestCase):
    call=desk.ControlTests.call
    init=desk.ControlTests.init

    def setUp(self):
        desk.ControlTests.setUp(self)
        self.settings.write_text(json.dumps(dict(allowed_groups=['demo','other'],
                                                group_admins={'demo':['admin']})),encoding='utf8')
        self.before=self.settings.read_bytes()
        self.path=self.root/'.dot-group-aliases.json'

    def data(self):
        status,body=self.call('/aliases')
        self.assertEqual(status,200)
        return json.loads(body)

    def payload(self,name='学习群 📚',group='demo'):
        return dict(group=group,name=name,version=self.data()['version'])

    def save(self,payload,status=200):
        self.assertEqual(self.call('/aliases',payload)[0],status)
        self.assertEqual(self.settings.read_bytes(),self.before)

    def test_duplicate_and_clear(self):
        self.save(self.payload())
        self.save(self.payload(group='other'))
        d=self.data()
        self.assertEqual(d['names'],{'demo':'学习群 📚','other':'学习群 📚'})
        self.assertNotEqual(d['tags']['demo'],d['tags']['other'])
        self.save(self.payload('  测试群  '))
        self.assertEqual(self.data()['names']['demo'],'测试群')
        self.save(self.payload('  '))
        self.assertEqual(self.data()['names'],{'other':'学习群 📚'})
        self.assertTrue(self.bot.current()[0].admin('demo','admin'))

    def test_unknown_and_injection(self):
        for bad in ('../bad','unknown','',42,None,'a/b'):
            self.save(self.payload(group=bad),400)
        for bad in ('群'*33,'a\n','\0','\u202e',123,{},None):
            self.save(self.payload(name=bad),400)
        self.save(dict(self.payload(),admins=['intruder']),400)
        self.save(dict(self.payload(),path='other'),400)
        self.assertFalse(self.path.exists())
        text='<img src=x onerror=alert(1)>'
        self.save(self.payload(text))
        self.assertEqual(self.data()['names']['demo'],text)
        self.assertNotIn(text.encode(),self.call('/')[1])

    def test_conflict_and_failure(self):
        a,b=self.payload('one'),self.payload('two')
        with ThreadPoolExecutor(2) as pool:
            results=list(pool.map(lambda body:self.call('/aliases',body)[0],[a,b]))
        self.assertEqual(sorted(results),[200,400])
        before=self.path.read_bytes()
        with patch.object(self.api,'atomic',side_effect=OSError):
            self.save(self.payload(),400)
        self.assertEqual(self.path.read_bytes(),before)

    def test_csrf(self):
        for key in ('Host','Origin','X-Token','Content-Type','Sec-Fetch-Site'):
            self.assertGreaterEqual(self.call('/aliases',self.payload(),**{key:'bad'})[0],400)
        self.assertEqual(self.call('/aliases?path=bad')[0],404)
        self.assertFalse(self.path.exists())

    def test_revoked_can_only_clear(self):
        self.save(self.payload())
        self.before=b'{}'
        self.settings.write_bytes(self.before)
        self.assertEqual(self.data()['inactive'],['demo'])
        self.save(self.payload('replacement'),400)
        self.save(self.payload(''),200)
        self.assertEqual(self.data()['names'],{})
