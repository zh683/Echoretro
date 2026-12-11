"""Local execution ledger pinned to a reviewed, immutable plan revision."""
import csv,io,time
from datetime import datetime,timezone

DDL="""
CREATE TABLE IF NOT EXISTS execution_run(
 run_id TEXT PRIMARY KEY, project TEXT NOT NULL, plan_id TEXT NOT NULL REFERENCES approved_plan_inbox(id),
 digest TEXT NOT NULL, title TEXT NOT NULL, start_key TEXT NOT NULL, started_at INTEGER NOT NULL,
 state TEXT NOT NULL CHECK(state IN ('draft','active','closed')), UNIQUE(project,start_key));
CREATE TABLE IF NOT EXISTS execution_task(
 task_id TEXT PRIMARY KEY, run_id TEXT NOT NULL REFERENCES execution_run(run_id), task_key TEXT NOT NULL,
 node_quote TEXT NOT NULL, label TEXT NOT NULL, owner TEXT NOT NULL, due_at TEXT NOT NULL,
 acceptance TEXT NOT NULL, status TEXT NOT NULL CHECK(status IN ('pending','in_progress','blocked','completed','not_done')),
 UNIQUE(run_id,task_key), UNIQUE(run_id,task_id));
CREATE TABLE IF NOT EXISTS execution_evidence(
 evidence_id TEXT PRIMARY KEY, run_id TEXT NOT NULL, task_id TEXT NOT NULL,
 kind TEXT NOT NULL CHECK(kind IN ('report','record')), summary TEXT NOT NULL,
 status TEXT NOT NULL CHECK(status IN ('pending','verified','rejected')),
 submitted_by TEXT NOT NULL, reviewed_by TEXT, created_at INTEGER NOT NULL,
 FOREIGN KEY(run_id,task_id) REFERENCES execution_task(run_id,task_id));
CREATE INDEX IF NOT EXISTS execution_evidence_by_task ON execution_evidence(run_id,task_id,status);
CREATE TABLE IF NOT EXISTS execution_exception(
 run_id TEXT NOT NULL, task_id TEXT NOT NULL, reason TEXT NOT NULL, decided_at INTEGER NOT NULL,
 PRIMARY KEY(run_id,task_id),FOREIGN KEY(run_id,task_id) REFERENCES execution_task(run_id,task_id));
CREATE TABLE IF NOT EXISTS execution_brief(
 run_id TEXT PRIMARY KEY REFERENCES execution_run(run_id), goal TEXT NOT NULL, measure TEXT NOT NULL,
 baseline TEXT NOT NULL, source TEXT NOT NULL, boundary TEXT NOT NULL);
"""
READ_OPS={'run_list','run_detail','run_eligible','run_csv'}
ROLES={**{op:('editor','reviewer') for op in READ_OPS},
 'run_create':('editor',),'run_activate':('editor',),'run_close':('reviewer',),
 'run_brief_set':('editor',),'run_task_create':('editor',),'run_task_status':('editor',),
 'run_evidence_submit':('editor',),'run_evidence_verify':('reviewer',),'run_task_exception':('reviewer',)}

def csv_cell(value):
    text=str(value if value is not None else '')
    if text.lstrip().startswith(('=','+','-','@','＝','＋','－','＠')) or text.startswith(('\t','\r','\n')):
        return "'"+text
    return text

def run(s,d,op,actor,f,key,clean,Reject):
    execute=d.execute
    def seconds():return int(time.time())
    def state(item,new):
        execute('UPDATE execution_run SET state=? WHERE run_id=?',(new,item['run_id']))
        s.audit(d,actor,op,item['run_id'])
        return dict(run_id=item['run_id'],state=new)
    approved="""i.state IN ('queued','draft_ready','published') AND NOT EXISTS(
      SELECT 1 FROM plannotator_note_check n WHERE n.plan=i.id AND n.summary IS NULL)"""
    if op=='run_eligible':
        return dict(items=s.all(d,'SELECT i.id,i.title,i.digest,i.state FROM approved_plan_inbox i WHERE '+approved+' ORDER BY i.rowid DESC LIMIT 100'))
    if op=='run_list':
        p=clean(f['project'],100) if 'project' in f else None
        return dict(items=s.all(d,'SELECT run_id,project,plan_id,digest,title,started_at,state FROM execution_run WHERE (? IS NULL OR project=?) ORDER BY rowid DESC LIMIT 100',p,p))
    if op=='run_create':
        p=clean(f['project'],100); title=clean(f['title'],140); k=clean(f['start_key'],100)
        kbp=execute('SELECT project FROM kb_plan_binding WHERE plan_id=?',(f['plan_id'],)).fetchone()
        if kbp and kbp['project']!=p:raise Reject('方案的知识引用已绑定其他项目')
        plan=s.one(d,'SELECT i.id,i.digest FROM approved_plan_inbox i WHERE i.id=? AND '+approved,f['plan_id'])
        if f['digest']!=plan['digest']:raise Reject('方案版本失配，请重新选择已批准的版本')
        old=execute('SELECT * FROM execution_run WHERE project=? AND start_key=?',(p,k)).fetchone()
        if old:
            if (old['plan_id'],old['digest'],old['title'])!=(plan['id'],plan['digest'],title):
                raise Reject('开场编号已绑定其他请求')
            return dict(run_id=old['run_id'],state=old['state'],duplicate=True)
        rid=key()
        execute("INSERT INTO execution_run VALUES(?,?,?,?,?,?,?,'draft')",(rid,p,plan['id'],plan['digest'],title,k,seconds()))
        s.audit(d,actor,op,rid)
        return dict(run_id=rid,state='draft',duplicate=False)
    r=s.one(d,'SELECT * FROM execution_run WHERE run_id=?',f['run_id']); rid=r['run_id']
    if op=='run_detail':
        out=dict(r);out.pop('start_key',None)
        out['tasks']=s.all(d,'SELECT * FROM execution_task WHERE run_id=? ORDER BY rowid',rid)
        out['evidence']=s.all(d,'SELECT * FROM execution_evidence WHERE run_id=? ORDER BY rowid',rid)
        out['exceptions']=s.all(d,'SELECT task_id,reason,decided_at FROM execution_exception WHERE run_id=?',rid)
        brief=execute('SELECT goal,measure,baseline,source,boundary FROM execution_brief WHERE run_id=?',(rid,)).fetchone()
        out['brief']=dict(brief) if brief else None
        return out
    if op=='run_csv':
        out=io.StringIO(newline='');w=csv.writer(out)
        w.writerow(['场次','方案版本','任务编号','任务','负责人','截止','验收条件','状态','已核实凭证数'])
        for t in s.all(d,"""SELECT t.*, (SELECT count(*) FROM execution_evidence e WHERE e.run_id=t.run_id AND e.task_id=t.task_id
            AND e.kind='record' AND e.status='verified') AS verified FROM execution_task t WHERE t.run_id=? ORDER BY t.rowid""",rid):
            w.writerow([csv_cell(v) for v in (r['title'],r['digest'],t['task_key'],t['label'],t['owner'],t['due_at'],t['acceptance'],t['status'],t['verified'])])
        return dict(csv=out.getvalue())
    if op=='run_brief_set':
        if r['state']!='draft':raise Reject('开场后不再改写验收口径')
        values=[clean(f[k],600) for k in ('goal','measure','baseline','source','boundary')]
        execute('INSERT INTO execution_brief VALUES(?,?,?,?,?,?) ON CONFLICT(run_id) DO UPDATE SET goal=excluded.goal,measure=excluded.measure,baseline=excluded.baseline,source=excluded.source,boundary=excluded.boundary',(rid,*values))
        s.audit(d,actor,op,rid);return dict(run_id=rid)
    if op=='run_activate':
        if r['state']=='active':return dict(run_id=rid,state='active')
        if r['state']!='draft' or not execute('SELECT 1 FROM execution_task WHERE run_id=? LIMIT 1',(rid,)).fetchone():
            raise Reject('只有已登记任务的草稿场次可以开场')
        if not execute('SELECT 1 FROM execution_brief WHERE run_id=?',(rid,)).fetchone():
            raise Reject('开场前须确认目标、指标、基线、数据来源与边界')
        return state(r,'active')
    if op=='run_close':
        if r['state']=='closed':return dict(run_id=rid,state='closed')
        if r['state']!='active' or execute("SELECT 1 FROM execution_task WHERE run_id=? AND status NOT IN ('completed','not_done') LIMIT 1",(rid,)).fetchone():
            raise Reject('请先核实全部任务，或由审核员登记未完成原因')
        return state(r,'closed')
    if op=='run_task_create':
        if r['state']!='draft':raise Reject('仅准备阶段能增列任务；涉及方案范围变化，请重新发起审阅')
        quote=f['node_quote']
        if not isinstance(quote,str) or not quote.strip() or len(quote)>1800:raise Reject('节点原句不能为空或过长')
        source=s.one(d,'SELECT source FROM approved_plan_inbox WHERE id=? AND digest=?',r['plan_id'],r['digest'])['source']
        if quote not in source:raise Reject('节点原句不在此场批准版本内')
        k=clean(f['task_key'],100);label=clean(f['label'],140);owner=clean(f['owner'],100);acceptance=clean(f['acceptance'],700)
        raw=clean(f['due_at'],45)
        try:
            due=datetime.fromisoformat(raw.replace('Z','+00:00'))
            if not due.tzinfo:raise ValueError()
            deadline=due.astimezone(timezone.utc).isoformat()
        except (ValueError,OverflowError):raise Reject('截止须为含时区的日期时间')
        old=execute('SELECT * FROM execution_task WHERE run_id=? AND task_key=?',(rid,k)).fetchone()
        if old:
            if (old['node_quote'],old['label'],old['owner'],old['due_at'],old['acceptance'])!=(quote,label,owner,deadline,acceptance):raise Reject('任务编号已绑定其他请求')
            return dict(task_id=old['task_id'],status=old['status'],duplicate=True)
        if execute('SELECT count(*) FROM execution_task WHERE run_id=?',(rid,)).fetchone()[0]>=150:raise Reject('每个场次最多登记 150 个执行任务')
        tid=key();execute("INSERT INTO execution_task VALUES(?,?,?,?,?,?,?,?,'pending')",(tid,rid,k,quote,label,owner,deadline,acceptance))
        s.audit(d,actor,op,tid);return dict(task_id=tid,status='pending',duplicate=False)
    if r['state']!='active':raise Reject('只有执行中的场次可以登记进度或证据')
    if op=='run_evidence_verify':
        e=s.one(d,'SELECT * FROM execution_evidence WHERE run_id=? AND evidence_id=?',rid,f['evidence_id'])
        if type(f['verified']) is not bool:raise Reject('必须明确选择核实或驳回')
        if e['status']!='pending':raise Reject('该凭证已审核')
        out='verified' if f['verified'] else 'rejected'
        execute('UPDATE execution_evidence SET status=?,reviewed_by=? WHERE run_id=? AND evidence_id=?',(out,actor,rid,e['evidence_id']))
        s.audit(d,actor,op,e['evidence_id']);return dict(evidence_id=e['evidence_id'],status=out)
    t=s.one(d,'SELECT * FROM execution_task WHERE run_id=? AND task_id=?',rid,f['task_id']);tid=t['task_id']
    if op=='run_task_exception':
        if t['status'] not in ('pending','in_progress','blocked'):raise Reject('任务已有最终结论')
        execute('INSERT INTO execution_exception VALUES(?,?,?,?)',(rid,tid,clean(f['reason'],600),seconds()))
        execute("UPDATE execution_task SET status='not_done' WHERE run_id=? AND task_id=?",(rid,tid))
        s.audit(d,actor,op,tid);return dict(task_id=tid,status='not_done')
    if op=='run_evidence_submit':
        if f['kind'] not in ('report','record'):raise Reject('证据类别只能为反馈陈述或现场记录')
        if execute('SELECT count(*) FROM execution_evidence WHERE run_id=?',(rid,)).fetchone()[0]>=300:raise Reject('每个场次最多登记 300 条证据')
        eid=key()
        execute("INSERT INTO execution_evidence VALUES(?,?,?,?,?,'pending',?,NULL,?)",(eid,rid,tid,f['kind'],clean(f['summary'],700),actor,seconds()))
        s.audit(d,actor,op,eid);return dict(evidence_id=eid,status='pending')
    if op=='run_task_status':
        nxt=f['status']
        if nxt not in ('pending','in_progress','blocked','completed') or t['status']=='not_done':raise Reject('执行状态无效')
        if nxt=='completed' and not execute("SELECT 1 FROM execution_evidence WHERE run_id=? AND task_id=? AND kind='record' AND status='verified' LIMIT 1",(rid,tid)).fetchone():
            raise Reject('完成前须由独立审核员核实至少一份现场记录；自述不替代凭证')
        execute('UPDATE execution_task SET status=? WHERE run_id=? AND task_id=?',(nxt,rid,tid))
        s.audit(d,actor,op,tid);return dict(task_id=tid,status=nxt)
    raise Reject('场次操作不支持')
