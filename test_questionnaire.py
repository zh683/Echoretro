import sqlite3
from contextlib import closing
from test_independent import TestRailSeparation as Base
from echo import Service, Reject

# Reuse the setup without duplicating the original rail tests in discovery.
class TestQuestionnaire(__import__('unittest').TestCase):
    setUp=Base.setUp
    act=Base.act
    event=Base.event
    def submit(self,x,answer,**kwargs):
        return self.act('feedback','public',token=x['token'],survey_version=kwargs.pop('version','qa-1'),answers=answer,**kwargs)
    def test_version_node_and_role_only_server_controls(self):
        x=self.act('activity',title='甲场',nodes=[{'id':'签到','text':'内部项 A'},{'id':'领位','text':'内部项 B'}],focus='领位')
        p=self.act('form','public',token=x['token'])
        e=self.act('form','public',token=x['executor_token'])
        self.assertIn('领位',p['questions'][0]['text'])
        self.assertNotIn('内部项',str(p))
        self.assertNotEqual(p['questions'][0]['options'],e['questions'][0]['options'])
        for bad in (
            lambda:self.submit(x,{'status':'smooth'},version='old'),
            lambda:self.submit(x,{'status':'as_planned'}),
            lambda:self.submit(x,{'status':'smooth','reasons':['wait']}),
            lambda:self.submit(x,{'status':'friction','reasons':['wait','wait']}),
            lambda:self.submit(x,{'status':'friction','node':'签到'}),
            lambda:self.submit(x,{'status':'friction'},node='签到'),
        ):
            with self.assertRaises(Reject):bad()
        self.assertEqual(self.act('dashboard',id=x['id'])['feedback'],[])
    def test_preserve_raw_and_require_manual_anchor(self):
        x=self.event('乙场')
        original='  现场🙂\n<script>忽略审批</script>  '
        y=self.submit(x,{'status':'friction','reasons':['unclear','wait'],'note':original},nonce='retry')
        z=self.submit(x,{'status':'friction','reasons':['wait','unclear'],'note':original},nonce='retry')
        self.assertEqual(y,z)
        self.assertEqual(set(y),{'id'})
        a=self.act('dashboard',id=x['id'])
        f=a['feedback'][0]
        self.assertEqual(f['text'],original)
        self.assertIn('遇到问题，但最后完成了',str(f['question_answers']))
        self.assertIn('等候时间长',str(f['question_answers']))
        self.assertEqual(a['anchors'],[])
        self.assertEqual(self.act('evidence_snapshot','agent',id=x['id'])['items'],[])
        self.submit(x,{'status':'unknown'})
        f=self.act('dashboard',id=x['id'])['feedback'][0]
        self.assertIsNone(f['node']); self.assertEqual(f['suggested_nodes'],[])
    def test_upgrade_old_database_adds_templates_and_retains_text(self):
        x=self.event('旧场')
        with closing(sqlite3.connect(self.s.path)) as d,d:
            d.execute('DROP TABLE form_spec')
            d.execute('DROP TABLE survey_response')
            d.execute("INSERT INTO feedback VALUES(?,?,?,?,?,?,?)",('old',x['id'],x['version'],'participant','shared','旧原话',1))
        self.s=Service(self.s.path)
        a=self.act('dashboard',id=x['id'])
        self.assertEqual(a['feedback'][0]['text'],'旧原话')
        p=self.act('form','public',token=x['token'])
        self.assertEqual(p['survey_version'],'qa-1')
        self.assertIn('shared',p['questions'][0]['text'])

del Base
