"""Fictional but operationally realistic shift, cancellation and KB decisions."""
import time,unittest
from unittest.mock import patch
from echo import Reject
from test_roadmap import Roadmap as Fixture

class FieldScenarios(unittest.TestCase):
    setUp=Fixture.setUp
    c=Fixture.c
    make_plan=Fixture.make_plan
    prepare=Fixture.prepare
    complete=Fixture.complete
    with_proof=Fixture.with_proof
    rule=Fixture.rule

    def test_shift_handoff_and_cancellation_never_invent_results(self):
        plan=self.c('import_plan',title='虚构室外市集：夜间检票交接',
                    source='# 夜间检票交接\n值班员须在换班前把已核销票数和设备状态交给接班人。\n雷雨预警时暂停室外摊位。')
        stamp=dict(id=plan['id'],digest=plan['digest'])
        self.c('approve_plan','reviewer',**stamp)
        def opening(name,k):
            rid=self.c('run_create',project='虚构市集',plan_id=plan['id'],digest=plan['digest'],title=name,start_key=k)['run_id']
            task=self.c('run_task_create',run_id=rid,task_key='handover',node_quote='值班员须在换班前把已核销票数和设备状态交给接班人',
                        label='交接台账',owner='值班岗位',due_at='2026-12-12T21:00:00+08:00',acceptance='接班人签核的台账')['task_id']
            self.c('run_brief_set',run_id=rid,goal='检票交接',measure='实际核销张数',baseline='没有可比基线',
                   source='离线台账',boundary='下雨暂停')
            self.c('run_activate',run_id=rid)
            return rid,task
        first,a=opening('正常班','shift-ready')
        second,b=opening('雷雨暂停班','shift-cancelled')
        self.c('run_task_status',run_id=second,task_id=b,status='blocked')
        with self.assertRaises(Reject):self.c('run_close','reviewer',run_id=second)
        self.c('run_task_exception','reviewer',run_id=second,task_id=b,reason='雷雨预警，未开放室外摊位，台账未发生')
        self.c('run_close','reviewer',run_id=second)
        detail=self.c('run_detail',run_id=second)
        self.assertEqual(detail['tasks'][0]['status'],'not_done')
        self.assertIn('雷雨',detail['exceptions'][0]['reason'])
        self.assertEqual(self.c('run_metrics',run_id=second)['items'],[])
        self.assertIsNone(self.c('run_survey_lookup',run_id=second)['survey'])
        self.complete(first,a)
        self.assertEqual(self.c('run_detail',run_id=first)['tasks'][0]['status'],'completed')
        self.assertFalse(self.c('run_detail',run_id=first)['exceptions'])
        self.assertEqual(self.c('plan_overview',id=plan['id'])['digest'],plan['digest'])

    def test_declined_rule_and_all_governed_states_hidden_from_legacy(self):
        p=self.make_plan()
        _,_,a,_=self.with_proof(p,1);_,_,b,_=self.with_proof(p,2)
        rid=self.rule([a,b])
        self.assertIn(rid,[x['id'] for x in self.c('search','agent',scope='导览试点')['items']])
        due=int(time.time())+600
        self.c('kb_snapshot','reviewer',rule_id=rid,review_due=due)
        def old_ids():return [x['id'] for x in self.c('search','agent',scope='导览试点')['items']]
        self.assertNotIn(rid,old_ids())
        n=self.make_plan('下次改走单向',publish=False)
        self.c('kb_plan_bind','reviewer',plan_id=n['id'],digest=n['digest'],project='东区')
        decision=dict(plan_id=n['id'],digest=n['digest'],rule_id=rid,version=1,
                      scope='导览试点',decision='reject')
        with self.assertRaises(Reject):self.c('kb_decide','reviewer',**decision,reason='')
        self.c('kb_decide','reviewer',**decision,reason='改为单向路线，不满足前提')
        item=self.c('kb_plan_cards',plan_id=n['id'])['items'][0]
        self.assertEqual(item['decision'],'reject');self.assertIsNone(item['verification'])
        self.c('approve_plan','reviewer',id=n['id'],digest=n['digest'])
        run,task=self.prepare(n,5)
        self.complete(run,task)
        with self.assertRaises(Reject):self.c('kb_verify','reviewer',run_id=run,rule_id=rid,outcome='confirmed',reference='未采用')
        with patch('knowledge.NOW',return_value=due+1):
            self.assertEqual(self.c('kb_rules',project='东区',scope='导览试点')['items'],[])
            self.assertNotIn(rid,old_ids())
        self.c('kb_stop','reviewer',rule_id=rid,version=1,state='paused')
        self.assertNotIn(rid,old_ids())
        self.c('kb_stop','reviewer',rule_id=rid,version=1,state='withdrawn')
        self.assertEqual(self.c('kb_rules',project='东区',scope='导览试点')['items'],[])
        self.assertNotIn(rid,old_ids())
        self.assertEqual(self.c('kb_plan_cards',plan_id=n['id'])['items'][0]['version'],1)
del Fixture
