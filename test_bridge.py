import tempfile, unittest, json, hashlib
from datetime import datetime, timezone, timedelta
from pathlib import Path
from echo import Service, Reject
from plannotator_watch import PlannotatorWatch

class Bridge(unittest.TestCase):
    def setUp(self):
        d=tempfile.TemporaryDirectory();self.addCleanup(d.cleanup)
        self.root=Path(d.name)
        self.s=Service(self.root/'echo.sqlite3')
        self.idx=self.root/'feedback'/'proj'/'index.jsonl'
        self.idx.parent.mkdir(parents=True)
    def record(self,ver=1,status='approved',when=None,surface='plan',client='plannotator',**kw):
        p=self.root/'history'/'proj'/'test-slug'/f'{ver:03}.md'
        data={'client':client,'v':1,'project':'proj','decision':status,'surface':surface,'ts':(when or datetime.now(timezone.utc)).isoformat(),
              'target':{'planVersion':ver,'planVersionFile':str(p),'slug':'test-slug'},**kw}
        return data,p
    def append(self,*records):
        with self.idx.open('ab') as f:
            for row in records:f.write((json.dumps(row)+'\n').encode())
    def jobs(self):return self.s.act('agent_jobs','agent')['items']
    def fake_file(self,p,src='# 会员夜\r\n\r\n精确的方案原文 🧪\r\n'):
        p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(src.encode())
        return src
    def test_ignore_old_and_deny_non_plan_lgtm(self):
        previous,p=self.record();self.fake_file(p)
        self.append(previous);w=PlannotatorWatch(self.s,self.root)
        for i,status,surface,client in [(2,'denied','plan','plannotator'),(3,'approved','annotate','plannotator'),(4,'approved','plan','another'),(5,'lgtm','plan','plannotator')]:
            row,f=self.record(i,status,surface=surface,client=client);self.fake_file(f);self.append(row)
        w.tick();self.assertEqual(self.jobs(),[])
    def test_exact_bytes_and_duplicate_and_new_version(self):
        w=PlannotatorWatch(self.s,self.root)
        a,p=self.record(1,'approved');src=self.fake_file(p)
        b,q=self.record(2);two=self.fake_file(q,'# 会员夜\n第二版，而不是第一版。')
        self.append(a,a,b);w.tick();w.tick()
        self.assertEqual([x['source'] for x in self.jobs()],[src,two])
        self.assertEqual(self.jobs()[0]['digest'],hashlib.sha256(src.encode()).hexdigest())
        self.assertEqual(len(self.s.act('dashboard','editor')['items']),0)
        with self.assertRaises(Reject):self.s.act('approve_plan','reviewer',id=self.jobs()[0]['id'],digest=self.jobs()[0]['digest'])
    def test_offline_restart_and_partial_line(self):
        w=PlannotatorWatch(self.s,self.root)
        row,p=self.record();self.fake_file(p)
        with self.idx.open('wb') as f:f.write(json.dumps(row).encode())
        w.tick();self.assertEqual(self.jobs(),[])
        with self.idx.open('ab') as f:f.write(b'\n')
        PlannotatorWatch(self.s,self.root).tick()
        self.assertEqual(len(self.jobs()),1)
    def test_missing_recovers_wrong_path_is_never_used(self):
        w=PlannotatorWatch(self.s,self.root)
        row,wanted=self.record(1)
        wrong,_=self.record(2);wrong['target']['planVersionFile']=str(wanted)
        self.append(row,wrong);w.tick();self.assertEqual(self.jobs(),[])
        self.fake_file(wanted);w.tick();self.assertEqual(len(self.jobs()),1)
        self.assertEqual({x['state']:x['count'] for x in self.s.act('bridge_status','reviewer')['counts']},{'blocked':1,'sent':1})
    def test_rotation_replays_only_new_and_no_duplicates(self):
        old,_=self.record(1,when=datetime.now(timezone.utc)-timedelta(hours=1))
        self.append(old);w=PlannotatorWatch(self.s,self.root)
        done,p=self.record(2);self.fake_file(p);self.append(done);w.tick()
        self.idx.rename(self.idx.with_suffix('.bak'))
        new,q=self.record(3);self.fake_file(q,'# 另一次方案\n不同版本内容')
        self.append(old,done,new);w.tick();self.assertEqual(len(self.jobs()),2)
    def test_reject_unauthorized_or_conflicting_digest(self):
        src='# 本地方案\n带精确来源的文本'
        args={'schema':'plannotator.approved.v1','decision':'approved','event_id':'event_1234567890','title':'原始','source':src,'digest':hashlib.sha256(src.encode()).hexdigest()}
        with self.assertRaises(Reject):self.s.act('ingest_plannotator','agent',**args)
        first=self.s.act('ingest_plannotator','bridge',**args)
        self.assertEqual(self.s.act('ingest_plannotator','bridge',**args)['id'],first['id'])
        with self.assertRaises(Reject):self.s.act('ingest_plannotator','bridge',**{**args,'digest':'0'*64})
        new='变更过的内容'
        with self.assertRaises(Reject):self.s.act('ingest_plannotator','bridge',**{**args,'source':new,'digest':hashlib.sha256(new.encode()).hexdigest()})
    def test_attached_approval_waits_and_releases_only_reviewed_summary(self):
        w=PlannotatorWatch(self.s,self.root)
        raw='测试附注原文不应被传给起草进程'
        row,p=self.record(1,'approved-with-notes',notes=raw,feedback=raw)
        self.append(row);w.tick()
        self.assertEqual(self.jobs(),[])
        self.fake_file(p);PlannotatorWatch(self.s,self.root).tick()
        plan=self.s.act('plan_overview','reviewer')['items'][0]
        stamp={k:plan[k] for k in ('id','digest')}
        self.assertTrue(plan['note_pending'])
        self.assertEqual(self.jobs(),[])
        with self.assertRaises(Reject):self.s.act('confirm_plannotator_notes','editor',**stamp,summary='仅上午',no_constraints=False)
        with self.assertRaises(Reject):self.s.act('approve_plan','reviewer',**stamp)
        with self.assertRaises(Reject):self.s.act('confirm_plannotator_notes','reviewer',**stamp,summary='',no_constraints=False)
        confirmed='仅为上午场起草'
        self.s.act('confirm_plannotator_notes','reviewer',**stamp,summary=confirmed,no_constraints=False)
        job=self.jobs()[0]
        self.assertEqual(job['approval_constraints'],confirmed)
        self.assertNotIn(raw,str(job))
        self.assertNotIn(raw.encode(),(self.root/'echo.sqlite3').read_bytes())
        self.assertFalse(self.s.act('plan_overview','reviewer',id=plan['id'])['note_pending'])
        w.tick();self.assertEqual(len(self.jobs()),1)
