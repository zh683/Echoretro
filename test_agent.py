import os, json, tempfile, unittest
from pathlib import Path
from copy import deepcopy
from echo import Service,Reject

root=Path(__file__).resolve().parent/'examples'
class DraftFlow(unittest.TestCase):
    def setUp(self):
        d=tempfile.TemporaryDirectory(); self.addCleanup(d.cleanup)
        self.s=Service(Path(d.name)/'case.sqlite3')
        self.source=Path(os.getenv('ECHO_TEST_FULL_PLAN',str(root/'guide-demo-excerpt.txt'))).read_text(encoding='utf-8')
        self.draft=json.loads((root/'guide-demo-draft.json').read_text(encoding='utf-8'))
        self.plan=self.s.act('import_plan','editor',title='导览试点',source=self.source)
        self.args={k:self.plan[k] for k in ('id','digest')}
    def queue(self): return self.s.act('approve_plan','reviewer',**self.args)
    def submit(self,payload=None,generation=1): return self.s.act('submit_survey_draft','agent',**self.args,generation=generation,draft=payload or self.draft)
    def test_two_separate_approvals_and_source_access(self):
        self.assertEqual(self.s.act('agent_jobs','agent')['items'],[])
        with self.assertRaises(Reject):self.submit()
        with self.assertRaises(Reject):self.s.act('approve_plan','agent',**self.args)
        with self.assertRaises(Reject):self.s.act('approve_plan','reviewer',**{**self.args,'digest':'wrong'})
        self.queue()
        self.assertEqual(self.s.act('agent_jobs','agent')['items'][0]['source'],self.source)
        draft=self.submit()
        self.assertEqual(self.s.act('agent_jobs','agent')['items'],[])
        self.assertEqual(self.s.act('dashboard','editor')['items'],[])
        with self.assertRaises(Reject):self.s.act('publish_survey','agent',**self.args,draft_id=draft['draft_id'])
        with self.assertRaises(Reject):self.s.act('publish_survey','reviewer',**self.args,draft_id='unknown')
        result=self.s.act('publish_survey','reviewer',**self.args,draft_id=draft['draft_id'])
        self.assertTrue(result['activity'])
        self.assertEqual(self.s.act('search','agent',scope='会员夜')['items'],[])
    def test_quote_and_branch_validation_without_partial_write(self):
        self.queue()
        for corrupt in ('quote','wrong_node','future_link'):
            invalid=deepcopy(self.draft)
            q=invalid['surveys']['participant'][1]
            if corrupt=='quote':q['quote']='一段被杜撰的证据'
            if corrupt=='wrong_node':q['node']='next'
            if corrupt=='future_link':q['when']['question']='p4'
            with self.assertRaises(Reject):self.submit(invalid)
            self.assertEqual(self.s.act('plan_overview','reviewer',id=self.plan['id'])['state'],'queued')
        self.submit()
    def test_return_requires_new_agent_round(self):
        self.queue(); first=self.submit()
        self.s.act('return_survey','reviewer',**self.args,draft_id=first['draft_id'],reason='请核对不同场次')
        with self.assertRaises(Reject):self.submit()
        second=self.submit(generation=2)
        self.assertNotEqual(first['draft_id'],second['draft_id'])
        with self.assertRaises(Reject):self.s.act('publish_survey','reviewer',**self.args,draft_id=first['draft_id'])
    def test_public_isolated_branches_and_question_anchors(self):
        self.queue();x=self.submit()
        a=self.s.act('publish_survey','reviewer',**self.args,draft_id=x['draft_id'])['activity']
        links=self.s.act('dashboard','editor',id=a)['links']
        token=next(x['token'] for x in links if x['role']=='participant')
        form=self.s.act('form','public',token=token)
        self.assertNotIn('阅读活动容量尚待确认',str(form));self.assertNotIn('evidence',str(form));self.assertNotIn('quote',str(form))
        def send(answers,**extra):return self.s.act('feedback','public',token=token,survey_version=form['survey_version'],answers=answers,**extra)
        for answers in ({'p1':'o1','p2':'o1','p3':'o1','p4':'o1'},{'p1':'o2','p2':'o1','p4':'o1'},{'e1':'o1'},{'p1':'o1'}):
            with self.assertRaises(Reject):send(answers)
        with self.assertRaises(Reject):send({'p1':'o2','p4':'o1'},node='其他场')
        raw='  自述🙂\n<p>原话</p> '
        answers={'p1':'o1','p2':'o1','p3':'o2','p5':raw}
        self.assertEqual(send(answers,nonce='retry'),send(answers,nonce='retry'))
        send({'p1':'o2','p4':'o2'})
        all_data=self.s.act('dashboard','editor',id=a)
        self.assertEqual(all_data['anchors'],[])
        self.assertEqual(len(all_data['feedback']),6)
        self.assertIn(raw,[q['text'] for q in all_data['feedback']])
        self.assertEqual({q['node'] for q in all_data['feedback']},{'双向线下互导','当天 · 青禾书店发卡','当天 · 星桥展厅核验','次日 · 青禾书店活动'})
        self.assertEqual(self.s.act('evidence_snapshot','agent',id=a)['items'],[])
