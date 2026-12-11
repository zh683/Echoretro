"""End-to-end business acceptance with fictional data only."""
import json,tempfile,unittest,time
from contextlib import closing
from pathlib import Path
from unittest.mock import patch
from echo import Service,Reject,clean,key
from pilot_access import AccessDenied,issue,revoke,guest_transaction
from pilot_bind import bindings,resolve_form
import pilot_staff,knowledge

SOURCE=(Path(__file__).parent/'examples/guide-demo-excerpt.txt').read_text(encoding='utf-8')
DRAFT=json.loads((Path(__file__).parent/'examples/guide-demo-draft.json').read_text(encoding='utf-8'))
NODE=DRAFT['nodes'][0]['quote']

class Roadmap(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory();self.addCleanup(t.cleanup)
        self.s=Service(Path(t.name)/'app.sqlite3')
    def c(self,op,role='editor',**kw):return self.s.act(op,role,**kw)
    def make_plan(self,title='虚构：双场导览',publish=True):
        p=self.c('import_plan',title=title,source=SOURCE)
        if publish:
            st={'id':p['id'],'digest':p['digest']}
            self.c('approve_plan','reviewer',**st)
            d=self.c('submit_survey_draft','agent',**st,generation=1,draft=DRAFT)
            self.c('publish_survey','reviewer',**st,draft_id=d['draft_id'])
        return p
    def prepare(self,p,n,project='东区'):
        req=dict(project=project,plan_id=p['id'],digest=p['digest'],title=f'虚构导览 {n}',start_key=str(n))
        run=self.c('run_create',**req)['run_id'];self.assertEqual(self.c('run_create',**req)['run_id'],run)
        t=dict(run_id=run,task_key='counter',node_quote=NODE,label='导览卡确认',owner='+虚构员工',due_at='2026-12-12T08:00:00+08:00',acceptance='台账可以核对')
        tid=self.c('run_task_create',**t)['task_id'];self.assertEqual(self.c('run_task_create',**t)['task_id'],tid)
        self.c('run_brief_set',run_id=run,goal='核对实际发放',measure='同批有效回收/实际发卡数',baseline='未知，首次记录',source='虚构值班表',boundary='不收联系人')
        self.c('run_activate',run_id=run)
        return run,tid
    def complete(self,run,tid):
        e=self.c('run_evidence_submit',run_id=run,task_id=tid,kind='record',summary='虚构台账编号 T-A')['evidence_id']
        self.c('run_evidence_verify','reviewer',run_id=run,evidence_id=e,verified=True)
        self.c('run_task_status',run_id=run,task_id=tid,status='completed')
        self.c('run_close','reviewer',run_id=run)
    def with_proof(self,p,n,project='东区'):
        run,tid=self.prepare(p,n,project)
        self.complete(run,tid)
        a=self.c('run_survey_open','reviewer',run_id=run)['activity']
        self.assertEqual(self.c('run_survey_open','reviewer',run_id=run)['activity'],a)
        dash=self.c('dashboard',id=a)
        tok=next(x['token'] for x in dash['links'] if x['role']=='participant')
        form=self.c('form','public',token=tok)
        self.c('feedback','public',token=tok,survey_version=form['survey_version'],answers={'p1':'o4','p5':'虚构来访自述'})
        feedback=next(x for x in self.c('dashboard',id=a)['feedback'] if x['text']=='虚构来访自述')
        anch=self.c('anchor','reviewer',feedback=feedback['id'],node=dash['nodes'][0]['id'],rev=0)['id']
        self.c('summarize','reviewer',anchor=anch,kind='report',summary='虚构脱敏结论')
        return run,a,anch,feedback['id']
    def rule(self,evidence):
        r=self.c('rule',scope='导览试点',trigger='发卡不清楚',action='复核现场说明',counterexample='单向活动',metric='现场核实率',evidence=evidence)['id']
        self.c('submit_rule',id=r)
        self.c('review_rule','reviewer',id=r)
        self.c('publish_rule','reviewer',id=r)
        return r
    def test_05_run_isolation_metrics_and_known_zero(self):
        p=self.make_plan()
        r,t=self.prepare(p,1);other,other_t=self.prepare(p,2)
        self.assertNotEqual(r,other)
        with self.assertRaises(Reject):self.c('run_evidence_submit',run_id=other,task_id=t,kind='record',summary='错场')
        with self.assertRaises(Reject):self.c('run_task_status',run_id=r,task_id=t,status='completed')
        report=self.c('run_evidence_submit',run_id=r,task_id=t,kind='report',summary='仅自述')['evidence_id']
        self.c('run_evidence_verify','reviewer',run_id=r,evidence_id=report,verified=True)
        with self.assertRaises(Reject):self.c('run_task_status',run_id=r,task_id=t,status='completed')
        csv='记录编号,任务编号,指标,数值,单位,来源\nA,counter,发卡,未知,张,待查\nB,counter,核销,0,张,虚构台账'
        ph=self.c('run_metrics_preview',run_id=r,csv=csv)['digest']
        self.assertEqual(self.c('run_metrics',run_id=r)['items'],[])
        with self.assertRaises(Reject):self.c('run_metrics_import',run_id=r,csv=csv+'1',digest=ph)
        self.assertEqual(self.c('run_metrics_import',run_id=r,csv=csv,digest=ph)['count'],2)
        self.assertTrue(self.c('run_metrics_import',run_id=r,csv=csv,digest=ph)['duplicate'])
        self.assertEqual([x['value'] for x in self.c('run_metrics',run_id=r)['items']],[None,'0'])
        self.assertEqual(self.c('run_metrics',run_id=other)['items'],[])
        self.complete(r,t)
        self.c('run_task_exception','reviewer',run_id=other,task_id=other_t,reason='下雨取消，未发生')
        self.c('run_close','reviewer',run_id=other)
        self.assertNotEqual(self.c('run_survey_open','reviewer',run_id=r)['activity'],self.c('run_survey_open','reviewer',run_id=other)['activity'])
        csv_out=self.c('run_csv',run_id=r)['csv']
        self.assertIn("'+虚构员工",csv_out);self.assertNotIn('T-A',csv_out)
    def test_06_membership_guest_scope_revoke_and_replay(self):
        p=self.make_plan()
        r,form,_,_=self.with_proof(p,1)
        q,other,_,_=self.with_proof(p,2,'西区')
        with closing(self.s.db()) as d,d:
            d.execute("INSERT INTO project_member VALUES('东区','worker','operator')")
            staff=pilot_staff.mint(d,'东区','worker')['token']
            with self.assertRaises(AccessDenied):issue(d,'worker',('东区',q,other,'participant'),resolve_form)
        allowed=pilot_staff.act(self.s,staff,'run_detail',{'run_id':r},key,clean,Reject)
        self.assertEqual(allowed['run_id'],r)
        with self.assertRaises(Reject):pilot_staff.act(self.s,staff,'run_detail',{'run_id':q},key,clean,Reject)
        with self.assertRaises(Reject):pilot_staff.act(self.s,staff,'kb_manage',{},key,clean,Reject)
        g=pilot_staff.act(self.s,staff,'guest_issue',dict(run_id=r,audience='participant',ttl=600),key,clean,Reject)
        token=g['path'].split('/')[-1]
        with closing(self.s.db()) as d:
            with guest_transaction(d,token,resolve_form,write=True) as scope:
                self.assertEqual(scope,('东区',r,form,'participant'))
                read,submit=bindings(self.s,Reject)
                qs=read(d,scope)
                self.assertEqual(qs[0]['id'],'p1');self.assertNotIn('原文',str(qs))
                before=len(d.execute('SELECT id FROM feedback WHERE activity=?',(form,)).fetchall())
                submit(d,scope,{'p1':'o4','p5':'访客正常提交'})
                after=len(d.execute('SELECT id FROM feedback WHERE activity=?',(form,)).fetchall())
                self.assertGreater(after,before)
        pilot_staff.act(self.s,staff,'guest_revoke',dict(run_id=r,grant_id=g['grant_id']),key,clean,Reject)
        with closing(self.s.db()) as d,d:
            with self.assertRaises(AccessDenied):
                with guest_transaction(d,token,resolve_form):self.fail('撤回后不应读取')
            d.execute("DELETE FROM project_member WHERE principal='worker'")
        with self.assertRaises(Reject):pilot_staff.act(self.s,staff,'run_list',{},key,clean,Reject)
    def test_07_version_pause_scope_and_next_use(self):
        p=self.make_plan()
        _,_,a,fb=self.with_proof(p,1);_,_,b,_=self.with_proof(p,2)
        _,_,c,_=self.with_proof(p,3,'西区')
        invalid=self.rule([a,c])
        with self.assertRaises(Reject):self.c('kb_snapshot','reviewer',rule_id=invalid,review_due=int(time.time())+3600)
        rid=self.rule([a,b])
        patch_id=self.c('patch',anchor=a,text='只修本场')['id']
        with self.assertRaises(Reject):self.c('kb_snapshot','reviewer',rule_id=patch_id,review_due=int(time.time())+3600)
        self.assertIn(rid,[x['id'] for x in self.c('search','agent',scope='导览试点')['items']])
        k=self.c('kb_snapshot','reviewer',rule_id=rid,review_due=int(time.time())+3600)
        self.assertEqual(k['version'],1)
        self.assertNotIn(rid,[x['id'] for x in self.c('search','agent',scope='导览试点')['items']])
        self.assertEqual(self.c('kb_rules',project='西区',scope='导览试点')['items'],[])
        token=self.c('kb_key_issue','reviewer',project='东区')['token']
        self.assertEqual(knowledge.capability_search(self.s,token,{'scope':'导览试点'},clean,Reject)['items'][0]['rule_id'],rid)
        with self.assertRaises(Reject):knowledge.capability_search(self.s,token,{'scope':'导览试点','project':'西区'},clean,Reject)
        self.c('kb_stop','reviewer',rule_id=rid,version=1,state='paused')
        self.assertNotIn(rid,[x['id'] for x in self.c('search','agent',scope='导览试点')['items']])
        self.assertEqual(knowledge.capability_search(self.s,token,{'scope':'导览试点'},clean,Reject)['items'],[])
        k=self.c('kb_snapshot','reviewer',rule_id=rid,version=1,review_due=int(time.time())+3600)
        self.assertEqual(k['version'],2)
        n=self.make_plan('虚构下一版',publish=False)
        self.c('kb_plan_bind','reviewer',plan_id=n['id'],digest=n['digest'],project='东区')
        request=dict(plan_id=n['id'],digest=n['digest'],rule_id=rid,scope='导览试点',decision='adopt',reason='现场说明可复测',verification='负责人甲；以有效核验率比较')
        with self.assertRaises(Reject):self.c('kb_decide','reviewer',version=1,**request)
        self.c('kb_decide','reviewer',version=2,**request)
        self.c('approve_plan','reviewer',id=n['id'],digest=n['digest'])
        run,tid=self.prepare(n,4)
        self.complete(run,tid)
        self.c('kb_verify','reviewer',run_id=run,rule_id=rid,outcome='insufficient',reference='虚构台账仍缺同口径分母')
        self.assertEqual(self.c('kb_run_cards',run_id=run)['items'][0]['result']['outcome'],'insufficient')
        with patch('knowledge.NOW',return_value=int(time.time())+3700):
            self.assertEqual(self.c('kb_rules',project='东区',scope='导览试点')['items'],[])
        old=self.c('dashboard',id=self.c('run_survey_lookup',run_id=self.c('run_list')['items'][-1]['run_id'])['survey']['activity'])
        nname=old['nodes'][0]['id']
        self.c('anchor','reviewer',feedback=fb,node=nname,rev=1)
        self.assertEqual(self.c('kb_rules',project='东区',scope='导览试点')['items'],[])
        self.assertEqual(self.c('kb_plan_cards',plan_id=n['id'])['items'][0]['version'],2)

