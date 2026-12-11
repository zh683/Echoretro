"""Human-governed, project-scoped KB snapshots, kept separate from Plan Patch."""
import hashlib,json,time,re

DDL="""
CREATE TABLE IF NOT EXISTS kb_head(
 rule_id TEXT PRIMARY KEY REFERENCES rule(id),project TEXT NOT NULL,version INTEGER NOT NULL,
 state TEXT NOT NULL CHECK(state IN ('active','paused','withdrawn')));
CREATE TABLE IF NOT EXISTS kb_version(
 rule_id TEXT NOT NULL REFERENCES kb_head(rule_id),version INTEGER NOT NULL,body TEXT NOT NULL,
 review_due INTEGER NOT NULL,PRIMARY KEY(rule_id,version));
CREATE TABLE IF NOT EXISTS kb_plan_binding(
 plan_id TEXT PRIMARY KEY REFERENCES approved_plan_inbox(id),project TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS kb_decision(
 plan_id TEXT NOT NULL REFERENCES approved_plan_inbox(id),digest TEXT NOT NULL,
 rule_id TEXT NOT NULL,version INTEGER NOT NULL,decision TEXT NOT NULL CHECK(decision IN ('adopt','reject')),
 reason TEXT NOT NULL,verification TEXT,decided_at INTEGER NOT NULL,
 PRIMARY KEY(plan_id,rule_id),FOREIGN KEY(rule_id,version) REFERENCES kb_version(rule_id,version));
CREATE TABLE IF NOT EXISTS kb_verification(
 run_id TEXT NOT NULL REFERENCES execution_run(run_id),rule_id TEXT NOT NULL,version INTEGER NOT NULL,
 outcome TEXT NOT NULL CHECK(outcome IN ('confirmed','not_confirmed','insufficient')),reference TEXT NOT NULL,
 PRIMARY KEY(run_id,rule_id),FOREIGN KEY(rule_id,version) REFERENCES kb_version(rule_id,version));
CREATE TABLE IF NOT EXISTS kb_capability(
 id TEXT PRIMARY KEY,digest TEXT NOT NULL UNIQUE,project TEXT NOT NULL,expires INTEGER NOT NULL,revoked INTEGER);
"""
READ_OPS={'kb_manage','kb_rules','kb_plan_cards','kb_run_cards'}
ROLES={**{op:('editor','reviewer') for op in READ_OPS},
 'kb_snapshot':('reviewer',),'kb_stop':('reviewer',),'kb_plan_bind':('reviewer',),'kb_decide':('reviewer',),
 'kb_verify':('reviewer',),'kb_key_issue':('reviewer',),'kb_key_revoke':('reviewer',)}
NOW=lambda:int(time.time())
LIVE=""" FROM kb_head h JOIN kb_version v USING(rule_id,version) JOIN rule r ON r.id=h.rule_id
 WHERE h.project=? AND h.state='active' AND r.state='published' AND r.scope=? AND v.review_due>?"""
def published(d,s,Reject,project,scope):
    results=[]
    for row in d.execute('SELECT h.rule_id,h.version,v.body,v.review_due'+LIVE+' ORDER BY h.rowid DESC LIMIT 500',(project,scope,NOW())):
        try:s.eligible(d,row['rule_id'])
        except Reject:continue
        results.append(dict(rule_id=row['rule_id'],version=row['version'],review_due=row['review_due'],**json.loads(row['body'])))
        if len(results)>=50:break
    return results

def capability_search(s,token,payload,clean,Reject):
    from contextlib import closing
    if not re.fullmatch(r'kb_[A-Za-z0-9_-]{24}',token) or set(payload)!={'scope'}:
        raise Reject('此接口只接受项目知识读取令牌和适用范围')
    with closing(s.db()) as d,d:
        d.execute('BEGIN')
        row=d.execute('SELECT project FROM kb_capability WHERE digest=? AND revoked IS NULL AND expires>?',(hashlib.sha256(token.encode()).hexdigest(),NOW())).fetchone()
        if row is None:raise Reject('项目知识令牌无效或已过期')
        return dict(items=published(d,s,Reject,row['project'],clean(payload['scope'],120)))

def projects_for_rule(d,rid):
    return d.execute("""SELECT DISTINCT a.activity,x.project FROM rule_evidence e JOIN anchor a ON e.anchor=a.id
      LEFT JOIN execution_survey q ON q.activity=a.activity LEFT JOIN execution_run x ON x.run_id=q.run_id
      WHERE e.rule=?""",(rid,)).fetchall()

def run(s,d,op,actor,f,key,clean,Reject):
    q=d.execute
    now=NOW()
    if op=='kb_manage':
        rules=s.all(d,"""SELECT r.id,r.scope,r.trigger_text,r.action,h.project,h.version,h.state,v.review_due FROM rule r
           LEFT JOIN kb_head h ON h.rule_id=r.id LEFT JOIN kb_version v ON v.rule_id=h.rule_id AND h.version=v.version
           WHERE r.state='published' OR h.rule_id IS NOT NULL ORDER BY r.rowid DESC LIMIT 100""")
        for k in rules:
            pr=projects_for_rule(d,k['id'])
            k['candidate_project']=pr[0]['project'] if len(pr)>=2 and pr[0]['project'] and len({x['project'] for x in pr})==1 else None
            try:s.eligible(d,k['id']);k['evidence_current']=True
            except Reject:k['evidence_current']=False
        return dict(items=rules,keys=s.all(d,'SELECT id,project,expires,revoked FROM kb_capability ORDER BY rowid DESC LIMIT 100') if actor=='reviewer' else [])
    if op=='kb_rules':
        return dict(items=published(d,s,Reject,clean(f['project'],100),clean(f['scope'],120)))
    if op=='kb_snapshot':
        rid=f['rule_id'];due=f['review_due']
        if type(due) is not int or not now<due<=now+366*86400:raise Reject('复检时间须在未来一年内')
        item=s.one(d,"SELECT scope,trigger_text,action,metric,counterexample FROM rule WHERE state='published' AND id=?",rid)
        s.eligible(d,rid)
        pr=projects_for_rule(d,rid)
        if len(pr)<2 or not pr[0]['project'] or len({x['project'] for x in pr})!=1:raise Reject('两场独立证据须能追到同一项目的执行场次')
        project=pr[0]['project'];h=q('SELECT * FROM kb_head WHERE rule_id=?',(rid,)).fetchone()
        expected=f.get('version',0)
        if type(expected) is not int or (h and (h['state']=='withdrawn' or h['project']!=project or h['version']!=expected)) or (not h and expected!=0):
            raise Reject('版本已变、项目不符或已撤回')
        version=expected+1
        if h:q("UPDATE kb_head SET version=?,state='active' WHERE rule_id=?",(version,rid))
        else:q("INSERT INTO kb_head VALUES(?,?,?,'active')",(rid,project,version))
        q('INSERT INTO kb_version VALUES(?,?,?,?)',(rid,version,json.dumps(dict(item),ensure_ascii=False),due))
        s.audit(d,actor,op,rid);return dict(rule_id=rid,version=version)
    if op=='kb_stop':
        st=f['state'];rid=f['rule_id']
        if st not in ('paused','withdrawn') or type(f['version']) is not int:raise Reject('状态或版本无效')
        if not q("UPDATE kb_head SET state=? WHERE rule_id=? AND version=? AND state!='withdrawn'",(st,rid,f['version'])).rowcount:raise Reject('规则已撤回或版本变化')
        s.audit(d,actor,op,rid);return dict(state=st)
    if op=='kb_key_issue':
        p=clean(f['project'],100);ttl=f.get('ttl',86400)
        if type(ttl) is not int or not 60<=ttl<=7*86400 or not q('SELECT 1 FROM execution_run WHERE project=?',(p,)).fetchone():raise Reject('项目须有场次，令牌期限为 1 分钟至 7 日')
        token='kb_'+key();kid=key()
        q('INSERT INTO kb_capability VALUES(?,?,?,?,NULL)',(kid,hashlib.sha256(token.encode()).hexdigest(),p,now+ttl))
        s.audit(d,actor,op,kid);return dict(id=kid,token=token,expires=now+ttl)
    if op=='kb_key_revoke':
        kid=f['id']
        if not q('UPDATE kb_capability SET revoked=COALESCE(revoked,?) WHERE id=?',(now,kid)).rowcount:raise Reject('令牌不存在')
        s.audit(d,actor,op,kid);return dict(id=kid)
    run_info=None
    if op in ('kb_verify','kb_run_cards'):
        run_info=s.one(d,'SELECT run_id,project,plan_id,digest,state FROM execution_run WHERE run_id=?',f['run_id'])
        pid=run_info['plan_id']
    else:pid=f['plan_id']
    p=s.one(d,'SELECT id,digest FROM approved_plan_inbox WHERE id=?',pid)
    project=q('SELECT project FROM kb_plan_binding WHERE plan_id=?',(pid,)).fetchone()
    project=project['project'] if project else None
    if op in ('kb_plan_cards','kb_run_cards'):
        if run_info and run_info['project']!=project:return dict(project=None,items=[])
        rows=s.all(d,"""SELECT d.*,v.body,h.version AS current_version,h.state AS current_state
          FROM kb_decision d JOIN kb_version v USING(rule_id,version) JOIN kb_head h USING(rule_id) WHERE d.plan_id=? ORDER BY d.rowid""",pid)
        for row in rows:
            row['rule']=json.loads(row.pop('body'))
            if run_info:
                result=q('SELECT outcome,reference FROM kb_verification WHERE run_id=? AND rule_id=?',(run_info['run_id'],row['rule_id'])).fetchone()
                row['result']=dict(result) if result else None
        return dict(project=project,items=rows)
    if op=='kb_plan_bind':
        if f.get('digest')!=p['digest']:raise Reject('方案版本已变')
        want=clean(f['project'],100)
        if (project and project!=want) or q('SELECT 1 FROM execution_run WHERE plan_id=? AND project!=?',(pid,want)).fetchone():raise Reject('不能更改已绑定的项目')
        q('INSERT OR IGNORE INTO kb_plan_binding VALUES(?,?)',(pid,want))
        s.audit(d,actor,op,pid);return dict(project=want)
    if op=='kb_decide':
        rid=f['rule_id']
        if not project or f.get('digest')!=p['digest'] or type(f['version']) is not int:raise Reject('请绑定项目、冻结版本并选择现行规则')
        if q("SELECT 1 FROM execution_run WHERE plan_id=? AND state!='draft'",(pid,)).fetchone():raise Reject('开场后不得补写事前采纳决定，请在新版本登记')
        valid=q('SELECT 1'+LIVE+' AND h.rule_id=? AND h.version=?',(project,clean(f['scope'],120),now,rid,f['version'])).fetchone()
        if not valid:raise Reject('此版本规则不适用、已暂停、过期或撤回')
        s.eligible(d,rid)
        result=f['decision']
        if result not in ('adopt','reject'):raise Reject('请选择采纳或拒绝')
        check=clean(f.get('verification'),1000) if result=='adopt' else None
        q('INSERT INTO kb_decision VALUES(?,?,?,?,?,?,?,?)',(pid,p['digest'],rid,f['version'],result,clean(f['reason'],1000),check,now))
        s.audit(d,actor,op,pid);return dict(plan_id=pid)
    if op=='kb_verify':
        rid=f['rule_id'];value=f['outcome']
        if run_info['state']!='closed' or run_info['project']!=project or value not in ('confirmed','not_confirmed','insufficient'):raise Reject('仅同项目已结案的场次可登记核验')
        c=s.one(d,"SELECT version FROM kb_decision WHERE plan_id=? AND digest=? AND rule_id=? AND decision='adopt'",pid,run_info['digest'],rid)
        q('INSERT INTO kb_verification VALUES(?,?,?,?,?)',(run_info['run_id'],rid,c['version'],value,clean(f['reference'],1000)))
        s.audit(d,actor,op,run_info['run_id']);return dict(outcome=value)
    raise Reject('知识操作不支持')
