import hashlib,json,os,subprocess,sys,tempfile,threading,unittest
from contextlib import closing
from pathlib import Path
from echo import Service,Reject,serve
from urllib.request import urlopen
from unittest.mock import patch
import time,socket
class Reliability(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.s=Service(Path(t.name)/'app.sqlite3')
    def call(self,op,role,**data):return self.s.act(op,role,**data)
    def test_agent_failure_fairness_and_demo_filter(self):
        jobs=[]
        with patch('plan_agent.time.time',return_value=100):
            for i in range(11):
                j=self.call('import_plan','editor',title=f'方案 {i}',source=f'虚构方案 {i}：请记录签到核验、分组以及借用设备的归还过程。')
                k={f:j[f] for f in ('id','digest')}
                self.call('approve_plan','reviewer',**k)
                jobs.append(dict(**k,generation=1))
            self.assertEqual([j['id'] for j in self.call('agent_jobs','agent')['items']],[j['id'] for j in jobs[:10]])
            self.assertEqual(self.call('agent_jobs','agent',demo_digest=jobs[-1]['digest'])['items'][0]['id'],jobs[-1]['id'])
            for j in jobs[:10]:self.assertTrue(self.call('report_agent_failure','agent',**j)['recorded'])
            self.assertFalse(self.call('report_agent_failure','agent',**jobs[0])['recorded'])
            self.assertEqual(self.call('plan_overview','editor',id=jobs[0]['id'])['agent_retry'],{'attempts':1,'retry_at':115})
            self.assertEqual([x['id'] for x in self.call('agent_jobs','agent')['items']],[jobs[-1]['id']])
        with patch('plan_agent.time.time',return_value=120):
            self.assertEqual(self.call('agent_jobs','agent')['items'][0]['id'],jobs[-1]['id'])
            self.assertTrue(self.call('report_agent_failure','agent',**jobs[0])['recorded'])
            self.assertEqual(self.call('plan_overview','editor',id=jobs[0]['id'])['agent_retry'],{'attempts':2,'retry_at':150})
    def test_complete_pages_and_role_separation(self):
        expected=[];evidence=[]
        a=self.call('activity','editor',title='活动甲',nodes=[dict(id='签到',text='签到与领装备')])
        b=self.call('activity','editor',title='活动乙',nodes=[dict(id='签到',text='核对现场名单')])
        for n in range(251):
            r=self.call('feedback','public',token=a['token'],survey_version='qa-1',
                answers={'status':'smooth','reasons':[],'note':f'第 {n} 条'})
            expected.append(r['id'])
            ank=self.call('anchor','reviewer',feedback=r['id'],node='签到',rev=0)
            self.call('summarize','reviewer',anchor=ank['id'],kind='report',summary=f'现场观察 {n}')
            evidence.append(ank['id'])
        self.call('feedback','public',token=b['token'],survey_version='qa-1',
                  answers={'status':'smooth','reasons':[],'note':'另一活动'})
        all_feedback=[];all_evidence=[]
        cursor=None
        for _ in range(5):
            page=self.call('dashboard','reviewer',id=a['id'],feedback_cursor=cursor,feedback_limit=53)
            self.assertEqual(page['feedback_total'],251)
            self.assertEqual(len(page['feedback']),len(page['anchors']))
            self.assertEqual(len(page['anchors']),len(page['notes']))
            all_feedback.extend(x['id'] for x in page['feedback'])
            cursor=page['feedback_next_cursor']
        self.assertIsNone(cursor)
        self.assertEqual(all_feedback,expected[::-1])
        for _ in range(5):
            page=self.call('evidence_snapshot','agent',id=a['id'],cursor=cursor,limit=53)
            self.assertEqual(page['total'],251)
            all_evidence.extend(x['anchor'] for x in page['items'])
            cursor=page['next_cursor']
        self.assertIsNone(cursor)
        self.assertEqual(all_evidence,evidence)
        for invalid in (-1,True,2**65,'53'):
            with self.assertRaises(Reject): self.call('dashboard','reviewer',id=a['id'],feedback_cursor=invalid)
            with self.assertRaises(Reject): self.call('evidence_snapshot','agent',id=a['id'],cursor=invalid)
