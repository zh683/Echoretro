"""Approved-plan inbox and generated survey validation. No outbound calls."""
import hashlib, json, re, time

DDL = """
CREATE TABLE IF NOT EXISTS approved_plan_inbox(
 id TEXT PRIMARY KEY, title TEXT NOT NULL, source TEXT NOT NULL, digest TEXT NOT NULL,
 state TEXT NOT NULL CHECK(state IN ('awaiting_plan_review','queued','draft_ready','published')),
 activity TEXT REFERENCES activity(id), feedback TEXT NOT NULL DEFAULT '', generation INTEGER NOT NULL DEFAULT 1);
CREATE TABLE IF NOT EXISTS agent_retry(
 plan TEXT NOT NULL REFERENCES approved_plan_inbox(id), generation INTEGER NOT NULL,
 attempts INTEGER NOT NULL, retry_at INTEGER NOT NULL, PRIMARY KEY(plan,generation));
CREATE TABLE IF NOT EXISTS generated_draft(
 id TEXT PRIMARY KEY, plan TEXT NOT NULL REFERENCES approved_plan_inbox(id),
 payload TEXT NOT NULL, status TEXT NOT NULL CHECK(status IN ('ready','returned','published')));
CREATE UNIQUE INDEX IF NOT EXISTS one_ready_generated ON generated_draft(plan) WHERE status='ready';
CREATE TRIGGER IF NOT EXISTS frozen_inbox_source BEFORE UPDATE OF source,digest,title ON approved_plan_inbox
BEGIN SELECT RAISE(ABORT,'plan source immutable'); END;
CREATE TRIGGER IF NOT EXISTS frozen_draft_payload BEFORE UPDATE OF payload,plan ON generated_draft
BEGIN SELECT RAISE(ABORT,'draft immutable'); END;
"""

ROLES={
 'import_plan':('editor',), 'plan_overview':('editor','reviewer'),
 'approve_plan':('reviewer',), 'confirm_plannotator_notes':('reviewer',), 'agent_jobs':('agent',),
 'report_agent_failure':('agent',),
 'submit_survey_draft':('agent',), 'return_survey':('reviewer',),
 'publish_survey':('reviewer',),
}

READ_OPS={'plan_overview','agent_jobs'}
GEN_VERSION='agent-qa-1'
MAX_SOURCE=42000
KEY_PATTERN=re.compile(r'^[a-z][a-z0-9_]{0,31}$')

def encode(data): return json.dumps(data,ensure_ascii=False,separators=(',',':'))

def schema(payload,source,clean,Reject):
    def check(x,allowed):
        if not isinstance(x,dict) or set(x)-set(allowed):raise Reject('草案字段不符合契约')
    def code(x):
        if not isinstance(x,str) or not KEY_PATTERN.fullmatch(x):raise Reject('节点和题目 ID 需由小写字母、数字、下划线组成')
        return x
    def quote(x):
        if not isinstance(x,str) or not 3<=len(x)<=1200 or x not in source:raise Reject('原文依据必须是方案中的逐字片段')
        return x
    def many(x,lo,hi):
        if not isinstance(x,list) or not lo<=len(x)<=hi:raise Reject('草案条目数量不符合要求')
        return x
    check(payload,('nodes','surveys','pending'))
    nodes=[]; known={}; labels=set()
    for n in many(payload['nodes'],1,18):
        check(n,('id','label','quote')); nid=code(n['id']); label=clean(n['label'],60)
        if nid in known or label in labels:raise Reject('节点 ID 或名称重复')
        item=dict(id=nid,label=label,quote=quote(n['quote']))
        known[nid]=item; labels.add(label); nodes.append(item)
    check(payload['surveys'],('participant','executor'))
    surveys={}
    for role in ('participant','executor'):
        items=[]; question_ids={}
        for q in many(payload['surveys'][role],1,16):
            check(q,('id','node','type','text','required','options','when','who','evidence','quote'))
            qid=code(q['id']); nid=code(q['node']); kind=q['type']
            if qid in question_ids or nid not in known or kind not in ('single','multiple','number','text'):
                raise Reject('题型、节点或题目 ID 不正确')
            evidence=clean(q['evidence'],250); who=clean(q['who'],90); exact=quote(q['quote'])
            if exact not in known[nid]['quote']:raise Reject('题目原文必须位于它所关联的节点原文中')
            if not isinstance(q['required'],bool):raise Reject('必答必须为真或假')
            item=dict(id=qid,node=nid,type=kind,text=clean(q['text'],180),required=q['required'],
                      who=who,evidence=evidence,quote=exact)
            if kind in ('single','multiple'):
                opts=[]
                for o in many(q.get('options'),2,12):opts.append(clean(o,100))
                if len(set(opts))!=len(opts):raise Reject('题目选项重复')
                item['options']=list(zip([f'o{i+1}' for i in range(len(opts))],opts))
            elif 'options' in q:raise Reject('简答或数字题不能带选项')
            if 'when' in q:
                cond=q['when'];check(cond,('question','options'))
                prev=question_ids.get(cond['question'])
                if not prev or prev['type']!='single':raise Reject('追问必须关联同一角色前面的一道单选题')
                values=many(cond['options'],1,12); mapping={v:k for k,v in prev['options']}
                if not all(isinstance(v,str) and v in mapping for v in values):raise Reject('追问条件未匹配到前一道单选题')
                item['when']=dict(question=cond['question'],options=[mapping[v] for v in values])
            question_ids[qid]=item;items.append(item)
        if not any(q['required'] and not q.get('when') for q in items):raise Reject('每份问卷至少有一道无条件必答题')
        surveys[role]=items
    pending=[]
    for p in many(payload.get('pending',[]),0,20):
        check(p,('text','quote'));pending.append(dict(text=clean(p['text'],240),quote=quote(p['quote'])))
    return dict(nodes=nodes,surveys=surveys,pending=pending)

def for_public(questions):
    return [{k:v for k,v in q.items() if k in ('id','type','text','required','options','when')} for q in questions]

def read_answers(questions,answers,Reject):
    if not isinstance(answers,dict) or set(answers)-{q['id'] for q in questions}:raise Reject('含不属于本问卷的题目')
    accepted={}; result=[]
    for q in questions:
        id=q['id']; v=answers.get(id); rule=q.get('when')
        visible=not rule or accepted.get(rule['question']) in rule['options']
        blank=(v is None or v=='' or v==[])
        if not visible:
            if not blank:raise Reject('隐藏题不接受答案')
            continue
        if blank:
            if q['required']:raise Reject('还有必答题未完成')
            continue
        kind=q['type']
        if kind=='text':
            if not isinstance(v,str) or len(v)>1200:raise Reject('简答不得超过 1200 字')
            if not v.strip() and q['required']:raise Reject('请填写实际情况')
            if not v.strip():continue
            display=[v]
        elif kind=='number':
            if not isinstance(v,str) or not re.fullmatch(r'[0-9]{1,8}([.][0-9]{1,3})?',v):raise Reject('请填写非负数字；未知时不要填 0')
            display=[v]
        else:
            opts=dict(q['options'])
            vs=[v] if kind=='single' else v
            if not isinstance(vs,list) or not all(isinstance(x,str) and x in opts for x in vs) or len(set(vs))!=len(vs):raise Reject('答案不属于这道题')
            display=[label for code,label in q['options'] if code in vs]
        accepted[id]=v
        result.append((q,display))
    return result

def run(s,d,op,actor,f,key,clean,Reject):
    apply=d.execute; id=f.get('id')
    if op=='import_plan':
        source=f['source']
        if not isinstance(source,str) or len(source)>MAX_SOURCE or len(source.strip())<20:raise Reject('请粘贴 20–42000 字的完整方案')
        title=clean(f['title'],140); id=key()
        digest=hashlib.sha256(source.encode()).hexdigest()
        apply("INSERT INTO approved_plan_inbox(id,title,source,digest,state) VALUES(?,?,?,?,'awaiting_plan_review')",(id,title,source,digest))
        s.audit(d,actor,op,id);return dict(id=id,digest=digest,state='awaiting_plan_review')
    if op=='agent_jobs':
        demo=f.get('demo_digest')
        if demo is not None and (not isinstance(demo,str) or not re.fullmatch('[a-f0-9]{64}',demo)):
            raise Reject('演示方案指纹不正确')
        return dict(items=s.all(d,"""SELECT i.id,i.title,i.source,i.digest,i.feedback,i.generation,
            COALESCE(n.summary,'') AS approval_constraints
            FROM approved_plan_inbox i
            LEFT JOIN plannotator_note_check n ON n.plan=i.id
            LEFT JOIN agent_retry r ON r.plan=i.id AND r.generation=i.generation
            WHERE i.state='queued' AND (r.retry_at IS NULL OR r.retry_at<=?)
            AND (? IS NULL OR (i.digest=? AND i.feedback='' AND COALESCE(n.summary,'')=''))
            ORDER BY COALESCE(r.attempts,0),i.rowid LIMIT 10""",int(time.time()),demo,demo))
    if op=='plan_overview':
        if not id:
            return dict(items=s.all(d,'SELECT i.id,i.title,i.digest,i.state,i.activity,(a.plan IS NOT NULL) AS plannotator, EXISTS(SELECT 1 FROM plannotator_note_check n WHERE n.plan=i.id AND n.summary IS NULL) AS note_pending FROM approved_plan_inbox i LEFT JOIN plannotator_approval a ON a.plan=i.id ORDER BY i.rowid DESC LIMIT 100'))
        plan=dict(s.one(d,'SELECT i.*,(a.plan IS NOT NULL) AS plannotator, EXISTS(SELECT 1 FROM plannotator_note_check n WHERE n.plan=i.id AND n.summary IS NULL) AS note_pending FROM approved_plan_inbox i LEFT JOIN plannotator_approval a ON a.plan=i.id WHERE i.id=?',id))
        retry=apply('SELECT attempts,retry_at FROM agent_retry WHERE plan=? AND generation=?',(id,plan['generation'])).fetchone()
        if retry:plan['agent_retry']=dict(retry)
        r=apply("SELECT id,payload,status FROM generated_draft WHERE plan=? ORDER BY rowid DESC LIMIT 1",(id,)).fetchone()
        if r:plan['draft']=dict(id=r['id'],status=r['status'],**json.loads(r['payload']))
        return plan
    row=s.one(d,'SELECT * FROM approved_plan_inbox WHERE id=?',id)
    if f.get('digest')!=row['digest']:raise Reject('方案版本不吻合，请重新读取')
    if op=='approve_plan':
        if apply('SELECT 1 FROM plannotator_note_check WHERE plan=?',(id,)).fetchone():
            raise Reject('Plannotator 附注待单独确认')
        if row['state']!='awaiting_plan_review':raise Reject('方案已审批或已进入下一步')
        apply("UPDATE approved_plan_inbox SET state='queued' WHERE id=?",(id,))
    elif op=='confirm_plannotator_notes':
        note=apply('SELECT summary FROM plannotator_note_check WHERE plan=?',(id,)).fetchone()
        if note is None or note['summary'] is not None or row['state']!='awaiting_plan_review':
            raise Reject('当前方案没有待确认的 Plannotator 附注')
        no_constraints=f.get('no_constraints')
        summary=f.get('summary','')
        if type(no_constraints) is not bool or not isinstance(summary,str) or (no_constraints and summary.strip()):
            raise Reject('请填写脱敏约束，或明确确认没有额外约束')
        value='' if no_constraints else clean(summary,1000)
        apply('UPDATE plannotator_note_check SET summary=? WHERE plan=?',(value,id))
        apply("UPDATE approved_plan_inbox SET state='queued' WHERE id=?",(id,))
    elif op=='report_agent_failure':
        generation=f.get('generation')
        if row['state']!='queued' or type(generation) is not int or generation!=row['generation']:
            return dict(recorded=False)
        old=apply('SELECT attempts,retry_at FROM agent_retry WHERE plan=? AND generation=?',(id,generation)).fetchone()
        now=int(time.time())
        if old and old['retry_at']>now:return dict(recorded=False)
        attempts=min(32,(old['attempts'] if old else 0)+1)
        retry_at=now+min(900,15*2**min(6,attempts-1))
        apply('INSERT INTO agent_retry VALUES(?,?,?,?) ON CONFLICT(plan,generation) DO UPDATE SET attempts=excluded.attempts,retry_at=excluded.retry_at',(id,generation,attempts,retry_at))
        return dict(recorded=True,attempts=attempts,retry_at=retry_at)
    elif op=='submit_survey_draft':
        if row['state']!='queued':raise Reject('仅可为已审批、待起草的方案提交问卷')
        if type(f.get('generation')) is not int or f['generation']!=row['generation']:raise Reject('起草任务已更新，旧 Agent 结果不能覆盖新草案')
        draft=schema(f['draft'],row['source'],clean,Reject); did=key()
        apply("INSERT INTO generated_draft VALUES(?,?,?,'ready')",(did,id,encode(draft)))
        apply("UPDATE approved_plan_inbox SET state='draft_ready' WHERE id=?",(id,))
        apply('DELETE FROM agent_retry WHERE plan=? AND generation=?',(id,row['generation']))
        s.audit(d,actor,op,id);return dict(id=id,draft_id=did,state='draft_ready')
    elif op in ('return_survey','publish_survey'):
        if row['state']!='draft_ready':raise Reject('必须先收到一版待审问卷')
        q=s.one(d,"SELECT * FROM generated_draft WHERE id=? AND plan=? AND status='ready'",f.get('draft_id'),id)
        if op=='return_survey':
            reason=clean(f['reason'],1000)
            apply("UPDATE generated_draft SET status='returned' WHERE id=?",(q['id'],))
            apply("UPDATE approved_plan_inbox SET state='queued',feedback=?,generation=generation+1 WHERE id=?",(reason,id))
        else:
            payload=json.loads(q['payload'])
            names={n['id']:n['label'] for n in payload['nodes']}
            a=s.run(d,'activity',actor,dict(title=row['title'],nodes=[dict(id=n['label'],text=n['quote']) for n in payload['nodes']]))
            for role,tok in (('participant',a['token']),('executor',a['executor_token'])):
                qs=payload['surveys'][role]
                for item in qs:item['node']=names[item['node']]
                apply('DELETE FROM form_spec WHERE token=?',(tok,))
                apply('INSERT INTO form_spec VALUES(?,?,?,?,?,?)',(tok,a['id'],a['version'],qs[0]['node'],GEN_VERSION,encode(qs)))
            apply("UPDATE generated_draft SET status='published' WHERE id=?",(q['id'],))
            apply("UPDATE approved_plan_inbox SET state='published',activity=? WHERE id=?",(a['id'],id))
            s.audit(d,actor,op,id)
            return dict(id=id,activity=a['id'],state='published')
    s.audit(d,actor,op,id)
    return dict(id=id)

