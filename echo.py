import plannotator_events, plannotator_watch
import plan_agent
import run_service,run_survey,run_metrics,knowledge,pilot_access,pilot_staff
import argparse, hmac, json, os, secrets, sqlite3, time
from contextlib import closing
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit, parse_qs

class Reject(ValueError): pass

DDL = """
CREATE TABLE IF NOT EXISTS activity(id TEXT PRIMARY KEY, title TEXT NOT NULL, version TEXT NOT NULL, open INTEGER NOT NULL DEFAULT 1, UNIQUE(id,version));
CREATE TABLE IF NOT EXISTS node(activity TEXT NOT NULL, version TEXT NOT NULL, id TEXT NOT NULL, text TEXT NOT NULL, PRIMARY KEY(activity,version,id), FOREIGN KEY(activity,version) REFERENCES activity(id,version));
CREATE TABLE IF NOT EXISTS invitation(token TEXT PRIMARY KEY, activity TEXT NOT NULL REFERENCES activity(id), role TEXT NOT NULL CHECK(role IN ('participant','executor')), UNIQUE(activity,role));
CREATE TABLE IF NOT EXISTS form_spec(token TEXT PRIMARY KEY REFERENCES invitation(token), activity TEXT NOT NULL, version TEXT NOT NULL, node TEXT NOT NULL, survey_version TEXT NOT NULL, questions TEXT NOT NULL, FOREIGN KEY(activity,version,node) REFERENCES node(activity,version,id));
CREATE TABLE IF NOT EXISTS feedback(id TEXT PRIMARY KEY, activity TEXT NOT NULL, version TEXT NOT NULL, role TEXT NOT NULL, node TEXT, text TEXT NOT NULL, created INTEGER NOT NULL, FOREIGN KEY(activity,version) REFERENCES activity(id,version), FOREIGN KEY(activity,version,node) REFERENCES node(activity,version,id), UNIQUE(id,activity,version));
CREATE INDEX IF NOT EXISTS feedback_by_activity ON feedback(activity);
CREATE TABLE IF NOT EXISTS anchor(id TEXT PRIMARY KEY, feedback TEXT NOT NULL, activity TEXT NOT NULL, version TEXT NOT NULL, node TEXT NOT NULL, rev INTEGER NOT NULL, actor TEXT NOT NULL, UNIQUE(feedback,rev), UNIQUE(id,activity,version,node), FOREIGN KEY(feedback,activity,version) REFERENCES feedback(id,activity,version), FOREIGN KEY(activity,version,node) REFERENCES node(activity,version,id));
CREATE INDEX IF NOT EXISTS anchor_by_activity ON anchor(activity);
CREATE TABLE IF NOT EXISTS evidence_note(anchor TEXT PRIMARY KEY REFERENCES anchor(id), summary TEXT NOT NULL, kind TEXT NOT NULL CHECK(kind IN ('report','record')), actor TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS patch(id TEXT PRIMARY KEY, activity TEXT NOT NULL, version TEXT NOT NULL, node TEXT NOT NULL, anchor TEXT NOT NULL, text TEXT NOT NULL, state TEXT NOT NULL CHECK(state IN ('draft','applied','invalidated')), FOREIGN KEY(anchor,activity,version,node) REFERENCES anchor(id,activity,version,node));
CREATE UNIQUE INDEX IF NOT EXISTS patch_one_current ON patch(activity,version,node) WHERE state='applied';
CREATE TABLE IF NOT EXISTS rule(id TEXT PRIMARY KEY, scope TEXT NOT NULL, trigger_text TEXT NOT NULL, action TEXT NOT NULL, metric TEXT NOT NULL, counterexample TEXT NOT NULL, owner TEXT NOT NULL, state TEXT NOT NULL CHECK(state IN ('candidate','submitted','approved','published','withdrawn','rejected')), reviewer TEXT, rejection TEXT);
CREATE TABLE IF NOT EXISTS rule_evidence(rule TEXT NOT NULL REFERENCES rule(id), anchor TEXT NOT NULL REFERENCES anchor(id), PRIMARY KEY(rule,anchor));
CREATE TABLE IF NOT EXISTS survey_response(feedback TEXT PRIMARY KEY REFERENCES feedback(id), survey_version TEXT NOT NULL, question_answers TEXT NOT NULL, answer_payload TEXT NOT NULL);
CREATE TRIGGER IF NOT EXISTS answers_immutable BEFORE UPDATE ON survey_response BEGIN SELECT RAISE(ABORT,'immutable structured answers'); END;
CREATE TRIGGER IF NOT EXISTS form_spec_immutable BEFORE UPDATE ON form_spec BEGIN SELECT RAISE(ABORT,'immutable survey'); END;
CREATE TABLE IF NOT EXISTS submission_nonce(token TEXT NOT NULL REFERENCES invitation(token), nonce TEXT NOT NULL, feedback TEXT NOT NULL REFERENCES feedback(id), PRIMARY KEY(token,nonce));
CREATE TABLE IF NOT EXISTS audit(seq INTEGER PRIMARY KEY, time INTEGER NOT NULL, actor TEXT NOT NULL, op TEXT NOT NULL, object TEXT NOT NULL);
CREATE TRIGGER IF NOT EXISTS feedback_immutable BEFORE UPDATE ON feedback BEGIN SELECT RAISE(ABORT,'immutable feedback'); END;
CREATE TRIGGER IF NOT EXISTS anchor_immutable BEFORE UPDATE ON anchor BEGIN SELECT RAISE(ABORT,'immutable anchor'); END;
CREATE TRIGGER IF NOT EXISTS node_immutable BEFORE UPDATE ON node BEGIN SELECT RAISE(ABORT,'immutable node'); END;
"""

def key(): return secrets.token_urlsafe(18)
def clean(x, limit=4000):
    if not isinstance(x,str) or not x.strip() or len(x)>limit: raise Reject('字段不能为空或超过长度限制')
    return x.strip()

SURVEY_VERSION='qa-1'

def survey_questions(role, label):
    if role=='executor':
        status='这一步最终是怎么执行的？'
        options=[('as_planned','按原计划完成'),('adjusted','调整后完成'),('partial','只完成了一部分'),('not_done','没有执行'),('unknown','我不负责这一步或不确定')]
        reasons=[('timing','时间或顺序调整'),('staff','人员或分工变化'),('material','物料、设备或系统问题'),('process','现场流程变化'),('other','其他原因')]
        detail='如有补充，现场发生了什么？可写时间、处理动作或记录来源。'
    else:
        status='你在这一步的实际经历是？'
        options=[('smooth','顺利完成'),('friction','遇到问题，但最后完成了'),('stopped','没能完成'),('unknown','没有经历这一步或不确定')]
        reasons=[('wait','等候时间长'),('unclear','不知道下一步怎么做'),('instructions','现场和事先收到的说明不同'),('others','其他问题')]
        detail='还有什么想补充的吗？可以写发生的时间、地点或你的建议。'
    return [
        dict(id='status',type='single',text=f'关于「{label}」，{status}',required=True,options=options),
        dict(id='reasons',type='multiple',text=('主要偏差是什么？' if role=='executor' else '你遇到了哪些问题？'),required=False,
             when=(['adjusted','partial','not_done'] if role=='executor' else ['friction','stopped']),options=reasons),
        dict(id='note',type='text',text=detail,required=False),
    ]

def normalized_choices(questions, answers):
    if not isinstance(answers,dict) or set(answers)-{'status','reasons','note'}:
        raise Reject('答案格式不正确')
    q1,q2,q3=questions
    status=answers.get('status')
    m1=dict(q1['options']);m2=dict(q2['options'])
    if not isinstance(status,str) or status not in m1: raise Reject('请先回答关于实际情况的第一题')
    choices=answers.get('reasons',[])
    if not isinstance(choices,list) or not all(isinstance(x,str) and x in m2 for x in choices) or len(choices)!=len(set(choices)):
        raise Reject('问题选项不正确，请刷新问卷')
    if choices and status not in q2['when']: raise Reject('当前答案不需要补充问题选项')
    note=answers.get('note','')
    if not isinstance(note,str) or len(note)>1200: raise Reject('补充内容最多 1200 字')
    rows=[(q1['id'],q1['text'],[m1[status]])]
    if choices: rows.append((q2['id'],q2['text'],[m2[x] for x in sorted(choices)]))
    return rows,note


def page_args(f,prefix=''):
    cursor=f.get(prefix+'cursor')
    limit=f.get(prefix+'limit',250)
    if cursor is not None and (type(cursor) is not int or not 1<=cursor<=2**63-1):
        raise Reject('分页游标无效')
    if type(limit) is not int or not 1<=limit<=250:
        raise Reject('每页须为 1–250 条')
    return cursor,limit

def finish_page(rows,limit):
    more=len(rows)>limit
    rows=rows[:limit]
    token=rows[-1]['_cursor'] if more else None
    for row in rows:row.pop('_cursor')
    return rows,token

class Service:
    def __init__(self,path):
        self.path=str(path)
        with closing(self.db()) as db:
            db.executescript(DDL+plan_agent.DDL+plannotator_events.DDL+plannotator_watch.DDL+run_service.DDL+run_survey.DDL+run_metrics.DDL+knowledge.DDL+pilot_access.SCHEMA+pilot_staff.DDL)
            with db:
                db.execute('BEGIN IMMEDIATE')
                for row in db.execute('SELECT i.token,i.role,a.id,a.version FROM invitation i JOIN activity a ON a.id=i.activity LEFT JOIN form_spec f ON f.token=i.token WHERE f.token IS NULL').fetchall():
                    n=self.one(db,'SELECT id FROM node WHERE activity=? AND version=? ORDER BY rowid LIMIT 1',row['id'],row['version'])
                    self.form_spec(db,row['token'],row['role'],row['id'],row['version'],n['id'])
    def form_spec(self,d,token,role,id,version,node_id):
        questions=json.dumps(survey_questions(role,node_id),ensure_ascii=False,separators=(',',':'))
        d.execute('INSERT INTO form_spec VALUES(?,?,?,?,?,?)',(token,id,version,node_id,SURVEY_VERSION,questions))
    def db(self):
        db=sqlite3.connect(self.path,timeout=5)
        db.row_factory=sqlite3.Row
        db.execute('PRAGMA foreign_keys=ON')
        return db
    def one(self,d,sql,*p):
        r=d.execute(sql,p).fetchone()
        if r is None: raise Reject('记录不存在或不属于当前方案')
        return r
    def all(self,d,sql,*p): return [dict(x) for x in d.execute(sql,p)]
    def audit(self,d,actor,op,id): d.execute('INSERT INTO audit(time,actor,op,object) VALUES(?,?,?,?)',(int(time.time()),actor,op,id))
    def current(self,d,id):
        a=self.one(d,'SELECT * FROM anchor WHERE id=?',id)
        r=self.one(d,'SELECT MAX(rev) AS rev FROM anchor WHERE feedback=?',a['feedback'])
        if a['rev']!=r['rev']: raise Reject('锚点已变更，旧证据不得用于新操作')
        return a
    def eligible(self,d,id):
        evidence=self.all(d,'SELECT anchor FROM rule_evidence WHERE rule=?',id)
        scopes=set()
        for e in evidence:
            a=self.current(d,e['anchor'])
            self.one(d,'SELECT anchor FROM evidence_note WHERE anchor=?',a['id'])
            scopes.add(a['activity'])
        if len(scopes)<2: raise Reject('至少需要两个不同活动的已确认锚点；单场证据只能留作候选')
    def act(self,op,actor,**f):
        # Roles here are trusted by the in-process caller; HTTP authenticates keys first.
        roles={
            'activity':('editor',),'summarize':('editor','reviewer'),'evidence_snapshot':('editor','reviewer','agent'),'close':('editor',),'dashboard':('editor','reviewer'),
            'form':('public',),'feedback':('public',),'anchor':('editor','reviewer'),
            'patch':('editor','agent'),'apply_patch':('editor',),
            'rule':('agent','editor'),'submit_rule':('editor',),
            'review_rule':('reviewer',),'reject_rule':('reviewer',),'publish_rule':('reviewer',),
            'withdraw_rule':('reviewer',),'search':('editor','reviewer','agent')}
        roles.update(plan_agent.ROLES)
        roles.update(run_service.ROLES)
        roles.update(run_survey.ROLES)
        roles.update(run_metrics.ROLES)
        roles.update(knowledge.ROLES)
        roles.update(ingest_plannotator=('bridge',),bridge_status=('editor','reviewer'))
        if actor not in roles.get(op,()): raise Reject('此角色无权执行该操作')
        with closing(self.db()) as d, d:
            d.execute('BEGIN IMMEDIATE' if op not in ('search','form','dashboard','evidence_snapshot') and op not in (plan_agent.READ_OPS|run_service.READ_OPS|run_survey.READ_OPS|run_metrics.READ_OPS|knowledge.READ_OPS) else 'BEGIN')
            try: return self.run(d,op,actor,f)
            except sqlite3.IntegrityError as ex: raise Reject('操作冲突：重复、失配或已发生变更') from ex
            except (KeyError,TypeError,OverflowError) as ex: raise Reject('参数缺失或格式不正确') from ex
    def run(self,d,op,actor,f):
        apply=d.execute
        if op=='ingest_plannotator':return plannotator_events.ingest(self,d,f,key,clean,Reject)
        if op=='bridge_status':
            return dict(active=bool(getattr(self,'watch',None)),counts=self.all(d,'SELECT state,COUNT(*) AS count FROM bridge_pending GROUP BY state'))
        if op in plan_agent.ROLES:return plan_agent.run(self,d,op,actor,f,key,clean,Reject)
        if op in run_service.ROLES:return run_service.run(self,d,op,actor,f,key,clean,Reject)
        if op in run_survey.ROLES:return run_survey.run(self,d,op,actor,f,key,clean,Reject)
        if op in run_metrics.ROLES:return run_metrics.run(self,d,op,actor,f,key,clean,Reject)
        if op in knowledge.ROLES:return knowledge.run(self,d,op,actor,f,key,clean,Reject)
        id=f.get('id')
        if op=='activity':
            title=clean(f['title'],140); ns=f['nodes']
            if not isinstance(ns,list) or not 1<=len(ns)<=60: raise Reject('需要 1–60 个方案节点')
            id,version,token,et=key(),key(),key(),key()
            apply('INSERT INTO activity(id,title,version) VALUES(?,?,?)',(id,title,version))
            for n in ns: apply('INSERT INTO node VALUES(?,?,?,?)',(id,version,clean(n['id'],100),clean(n['text'])))
            apply('INSERT INTO invitation VALUES(?,?,?)',(token,id,'participant'))
            apply('INSERT INTO invitation VALUES(?,?,?)',(et,id,'executor'))
            focus=f.get('focus') or ns[0]['id']
            focus=clean(focus,100)
            self.one(d,'SELECT id FROM node WHERE activity=? AND version=? AND id=?',id,version,focus)
            self.form_spec(d,token,'participant',id,version,focus)
            self.form_spec(d,et,'executor',id,version,focus)
            self.audit(d,actor,op,id)
            return dict(id=id,version=version,token=token,executor_token=et)
        if op in ('form','feedback'):
            a=self.one(d,'SELECT a.*,i.role FROM invitation i JOIN activity a ON a.id=i.activity WHERE i.token=?',f['token'])
            if not a['open']: raise Reject('问卷已关闭')
            spec=self.one(d,'SELECT * FROM form_spec WHERE token=?',f['token'])
            questions=json.loads(spec['questions'])
            if spec['survey_version']==plan_agent.GEN_VERSION:
                if op=='form':return dict(title=a['title'],role=a['role'],survey_version=spec['survey_version'],questions=plan_agent.for_public(questions))
                return self.generated_feedback(d,a,spec,questions,f,actor)
            if op=='form':
                return dict(title=a['title'],role=a['role'],survey_version=spec['survey_version'],questions=questions)
            if f.get('survey_version')!=spec['survey_version']: raise Reject('问卷版本已变更，请刷新后填写')
            if 'node' in f or 'text' in f: raise Reject('节点关联只能由问卷版本确定')
            answers=f['answers']
            rows,text=normalized_choices(questions,answers)
            compact=json.dumps(rows,ensure_ascii=False,separators=(',',':'))
            preserved=json.dumps({'choices':rows,'note':text},ensure_ascii=False,separators=(',',':'))
            # The template contributes a candidate, not a confirmed anchor.
            # If the respondent did not experience the step, leave it unassigned by default.
            node=spec['node'] if answers['status']!='unknown' else None
            nonce=f.get('nonce')
            if nonce is not None:
                nonce=clean(nonce,100)
                prev=apply('SELECT f.id,s.answer_payload FROM submission_nonce n JOIN feedback f ON f.id=n.feedback LEFT JOIN survey_response s ON s.feedback=f.id WHERE n.token=? AND n.nonce=?',(f['token'],nonce)).fetchone()
                if prev:
                    if prev['answer_payload']!=preserved: raise Reject('提交编号已用于不同内容')
                    return dict(id=prev['id'])
            id=key()
            apply('INSERT INTO feedback VALUES(?,?,?,?,?,?,?)',(id,a['id'],a['version'],a['role'],node,text,int(time.time())))
            apply('INSERT INTO survey_response VALUES(?,?,?,?)',(id,spec['survey_version'],compact,preserved))
            if nonce: apply('INSERT INTO submission_nonce VALUES(?,?,?)',(f['token'],nonce,id))
        elif op=='anchor':
            b=self.one(d,'SELECT * FROM feedback WHERE id=?',f['feedback'])
            n=clean(f['node'],100)
            self.one(d,'SELECT id FROM node WHERE activity=? AND version=? AND id=?',b['activity'],b['version'],n)
            old=self.one(d,'SELECT COALESCE(MAX(rev),0) AS r FROM anchor WHERE feedback=?',b['id'])['r']
            if not isinstance(f['rev'],int) or isinstance(f['rev'],bool) or f['rev']!=old: raise Reject('锚定版本冲突，请刷新')
            id=key()
            apply('INSERT INTO anchor VALUES(?,?,?,?,?,?,?)',(id,b['id'],b['activity'],b['version'],n,old+1,actor))
            apply("UPDATE patch SET state='invalidated' WHERE anchor IN (SELECT id FROM anchor WHERE feedback=? AND rev<?) AND state IN ('draft','applied')",(b['id'],old+1))
            self.audit(d,actor,op,id)
            return dict(id=id,rev=old+1)
        elif op=='summarize':
            a=self.current(d,f['anchor']); id=a['id']
            if f['kind'] not in ('report','record'): raise Reject('证据类型无效')
            apply('INSERT INTO evidence_note VALUES(?,?,?,?)',(id,clean(f['summary'],1000),f['kind'],actor))
        elif op=='evidence_snapshot':
            a=self.one(d,'SELECT id,title,version FROM activity WHERE id=?',id)
            cursor,limit=page_args(f)
            base=' FROM anchor a JOIN evidence_note e ON a.id=e.anchor WHERE a.activity=? AND a.rev=(SELECT MAX(x.rev) FROM anchor x WHERE x.feedback=a.feedback)'
            total=apply('SELECT COUNT(*)'+base,(id,)).fetchone()[0]
            tail,params=(' AND a.rowid>?',(id,cursor)) if cursor is not None else ('',(id,))
            rows=self.all(d,'SELECT a.rowid AS _cursor,a.id AS anchor,a.node,a.rev,e.summary,e.kind'+base+tail+' ORDER BY a.rowid LIMIT ?',*params,limit+1)
            items,next_cursor=finish_page(rows,limit)
            return dict(activity=dict(a),items=items,total=total,next_cursor=next_cursor)
        elif op=='patch':
            a=self.current(d,f['anchor']); id=key()
            apply("INSERT INTO patch VALUES(?,?,?,?,?,?,'draft')",(id,a['activity'],a['version'],a['node'],a['id'],clean(f['text'])))
        elif op=='apply_patch':
            p=self.one(d,"SELECT * FROM patch WHERE id=? AND state='draft'",id)
            self.current(d,p['anchor'])
            apply("UPDATE patch SET state='applied' WHERE id=?",(id,))
        elif op=='rule':
            evidence=f['evidence']
            if not isinstance(evidence,list) or not 1<=len(evidence)<=40 or not all(isinstance(x,str) for x in evidence): raise Reject('需要 1–40 个已确认锚点')
            id=key()
            apply("INSERT INTO rule VALUES(?,?,?,?,?,?,?,'candidate',NULL,NULL)",(id,clean(f['scope'],120),clean(f['trigger']),clean(f['action']),clean(f['metric']),clean(f['counterexample']),actor))
            for aid in dict.fromkeys(evidence):
                self.current(d,aid)
                apply('INSERT INTO rule_evidence VALUES(?,?)',(id,aid))
        elif op in ('submit_rule','review_rule','reject_rule','publish_rule','withdraw_rule'):
            old,new={'submit_rule':('candidate','submitted'),'review_rule':('submitted','approved'),'reject_rule':('submitted','rejected'),'publish_rule':('approved','published'),'withdraw_rule':('published','withdrawn')}[op]
            r=self.one(d,'SELECT * FROM rule WHERE id=? AND state=?',id,old)
            if op not in ('withdraw_rule','reject_rule'): self.eligible(d,id)
            if op=='reject_rule': apply('UPDATE rule SET reviewer=?, rejection=? WHERE id=?',(actor,clean(f['reason']),id))
            if op=='review_rule':
                if actor==r['owner']: raise Reject('不能审核自己起草的规则')
                apply('UPDATE rule SET reviewer=? WHERE id=?',(actor,id))
            if op=='publish_rule' and not r['reviewer']: raise Reject('须先审核')
            apply('UPDATE rule SET state=? WHERE id=?',(new,id))
        elif op=='close':
            self.one(d,'SELECT id FROM activity WHERE id=?',id)
            apply('UPDATE activity SET open=0 WHERE id=?',(id,))
        elif op=='dashboard':
            if id is None: return dict(items=self.all(d,'SELECT * FROM activity ORDER BY rowid DESC LIMIT 100'))
            a=dict(self.one(d,'SELECT * FROM activity WHERE id=?',id))
            a['links']=self.all(d,'SELECT i.role,i.token,s.node AS focus,s.survey_version FROM invitation i JOIN form_spec s ON s.token=i.token WHERE i.activity=?',id)
            a['nodes']=self.all(d,'SELECT n.id,n.text,p.text AS local_overlay FROM node n LEFT JOIN patch p ON p.activity=n.activity AND p.version=n.version AND p.node=n.id AND p.state=\'applied\' WHERE n.activity=? ORDER BY n.rowid',id)
            cursor,limit=page_args(f,'feedback_')
            a['feedback_total']=apply('SELECT COUNT(*) FROM feedback WHERE activity=?',(id,)).fetchone()[0]
            tail,params=(' AND rowid<?',(id,cursor)) if cursor is not None else ('',(id,))
            rows=self.all(d,'SELECT rowid AS _cursor,* FROM feedback WHERE activity=?'+tail+' ORDER BY rowid DESC LIMIT ?',*params,limit+1)
            a['feedback'],a['feedback_next_cursor']=finish_page(rows,limit)
            a['anchors']=[];a['notes']=[]
            a['patches']=self.all(d,'SELECT * FROM patch WHERE activity=? ORDER BY rowid DESC LIMIT 250',id)
            a['rules']=self.all(d,'SELECT r.*,(SELECT COUNT(DISTINCT a.activity) FROM rule_evidence e JOIN anchor a ON a.id=e.anchor WHERE e.rule=r.id) AS evidence_activities FROM rule r ORDER BY r.rowid DESC LIMIT 250')
            for r in a['rules']:
                r['sources']=self.all(d,'SELECT a.id AS anchor,a.activity,a.node,t.title,a.rev,(a.rev=(SELECT MAX(x.rev) FROM anchor x WHERE x.feedback=a.feedback)) AS current FROM rule_evidence e JOIN anchor a ON a.id=e.anchor JOIN activity t ON t.id=a.activity WHERE e.rule=?',r['id'])
            for b in a['feedback']:
                anchors=self.all(d,'SELECT * FROM anchor WHERE feedback=? ORDER BY rev DESC LIMIT 21',b['id'])
                b['anchor_history_truncated']=len(anchors)>20
                a['anchors'].extend(anchors[:20])
                if anchors:a['notes'].extend(self.all(d,'SELECT * FROM evidence_note WHERE anchor=?',anchors[0]['id']))
                resp=apply('SELECT survey_version, question_answers FROM survey_response WHERE feedback=?',(b['id'],)).fetchone()
                b['question_version']=resp['survey_version'] if resp else None
                b['question_answers']=json.loads(resp['question_answers']) if resp else []
                b['suggested_nodes']=[n['id'] for n in a['nodes'] if n['id']==b['node'] or (len(n['id'])>=2 and n['id'] in b['text'])]
            return a
        elif op=='search':
            scope=clean(f['scope'],120); q=f.get('q','')
            if not isinstance(q,str) or len(q)>300: raise Reject('检索词过长')
            # Ungoverned legacy rules only. Governed rules are project-scoped and enter only the new search.
            rows=self.all(d,"SELECT r.id,r.scope,r.trigger_text,r.action,r.metric,r.counterexample FROM rule r WHERE r.state='published' AND r.scope=? AND NOT EXISTS (SELECT 1 FROM kb_head h WHERE h.rule_id=r.id) ORDER BY r.rowid DESC",scope)
            items=[]
            for row in rows:
                try: self.eligible(d,row['id'])
                except Reject: continue
                if not q or q.casefold() in ' '.join(row.values()).casefold(): items.append(row)
                if len(items)==100: break
            return dict(items=items)
        self.audit(d,actor,op,id)
        return dict(id=id)

    def generated_feedback(self,d,a,spec,questions,f,actor):
        if set(f)-{'token','survey_version','answers','nonce'}:raise Reject('只允许提交本问卷答案')
        if f.get('survey_version')!=spec['survey_version']:raise Reject('问卷版本失效，请刷新后填写')
        decoded=plan_agent.read_answers(questions,f['answers'],Reject)
        nonce=f.get('nonce')
        if nonce is not None:nonce=clean(nonce,100)
        encoded=plan_agent.encode([(q['id'],v) for q,v in decoded])
        if nonce:
            old=d.execute('SELECT n.feedback,s.answer_payload FROM submission_nonce n JOIN survey_response s ON s.feedback=n.feedback WHERE n.token=? AND n.nonce=?',(f['token'],nonce)).fetchone()
            if old:
                if old['answer_payload']!=encoded:raise Reject('提交编号已用于不同答案')
                return dict(id=old['feedback'])
        # Keep independent question provenance, so neither direction nor free text is merged.
        first=None
        for q,values in decoded:
            id=key()
            first=first or id
            raw=values[0] if q['type']=='text' else ''
            # Free text is a suggested question node only; it is never marked verified.
            d.execute('INSERT INTO feedback VALUES(?,?,?,?,?,?,?)',(id,a['id'],a['version'],a['role'],q['node'],raw,int(time.time())))
            choices=plan_agent.encode([(q['id'],q['text'],values if not raw else ['见原文'])])
            d.execute('INSERT INTO survey_response VALUES(?,?,?,?)',(id,spec['survey_version'],choices,encoded if id==first else ''))
            self.audit(d,actor,'feedback',id)
        if not first:raise Reject('请至少填写一道题')
        if nonce:d.execute('INSERT INTO submission_nonce VALUES(?,?,?)',(f['token'],nonce,first))
        return dict(id=first)


ROOT=Path(__file__).resolve().parent
def serve(service, port, keys):
    class Handler(BaseHTTPRequestHandler):
        server_version='EchoLocal/0.7'
        def log_message(self,*args): pass  # do not log invite URLs
        def output(self, status, payload, mime='application/json; charset=utf-8'):
            if not isinstance(payload,bytes): payload=json.dumps(payload,ensure_ascii=False).encode()
            self.send_response(status)
            self.send_header('Content-Type',mime)
            self.send_header('Content-Length',str(len(payload)))
            self.send_header('Cache-Control','no-store')
            self.send_header('Referrer-Policy','no-referrer')
            self.send_header('X-Content-Type-Options','nosniff')
            self.send_header('Content-Security-Policy',"default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'")
            self.end_headers()
            self.wfile.write(payload)
        def local(self):
            origin=self.headers.get('Origin')
            host=self.headers.get('Host','')
            return host in (f'127.0.0.1:{port}',f'localhost:{port}') and (not origin or origin==f'http://{host}')
        def do_GET(self):
            if not self.local(): return self.output(403,{'error':'仅允许本地打开'})
            path=urlsplit(self.path).path
            if path in ('/','/fill'):
                return self.output(200,(ROOT/'index.html').read_bytes(),'text/html; charset=utf-8')
            asset={'/knowledge_workbench.js':('knowledge_workbench.js','text/javascript; charset=utf-8'),'/run_workbench.js':('run_workbench.js','text/javascript; charset=utf-8'),'/app.js':('app.js','text/javascript; charset=utf-8'),'/style.css':('style.css','text/css; charset=utf-8'),'/workbench.css':('workbench.css','text/css; charset=utf-8')}.get(path)
            if asset: return self.output(200,(ROOT/asset[0]).read_bytes(),asset[1])
            self.output(404,{'error':'不存在'})
        def do_POST(self):
            if not self.local(): return self.output(403,{'error':'仅允许本地访问'})
            p=urlsplit(self.path).path
            try:
                length=int(self.headers.get('Content-Length','0'))
                if not 1<=length<=256000 or self.headers.get_content_type()!='application/json': raise Reject('需要 JSON，大小不超过 256 KB')
                body=json.loads(self.rfile.read(length))
                if not isinstance(body,dict): raise Reject('需要 JSON 对象')
                if p in ('/forms/read','/forms/submit'):
                    op={'/forms/read':'form','/forms/submit':'feedback'}[p]
                    actor='public'
                elif p.startswith('/api/pilot/'):
                    credential=self.headers.get('Authorization','')
                    if not credential.startswith('Bearer '):return self.output(401,{'error':'需要项目员工凭证'})
                    return self.output(200,pilot_staff.act(service,credential[7:],p[len('/api/pilot/'):],body,key,clean,Reject))
                elif p=='/api/v1/kb_search':
                    credential=self.headers.get('Authorization','')
                    if not credential.startswith('Bearer '):return self.output(401,{'error':'需要项目知识读取令牌'})
                    return self.output(200,knowledge.capability_search(service,credential[7:],body,clean,Reject))
                elif p.startswith('/api/v1/'):
                    op=p[len('/api/v1/'):]
                    auth=self.headers.get('Authorization','')
                    actor=next((r for r,k in keys.items() if hmac.compare_digest(auth.encode(),('Bearer '+k).encode())),None)
                    if not actor: return self.output(401,{'error':'需要有效的本地访问密钥'})
                else: return self.output(404,{'error':'不存在'})
                if set(body)&{'op','actor'}: raise Reject('角色仅由访问密钥或问卷入口决定')
                self.output(200,service.act(op,actor,**body))
            except (Reject,ValueError,TypeError) as ex:
                self.output(400,{'error':str(ex) if isinstance(ex,Reject) else '请求格式错误'})
    server=ThreadingHTTPServer(('127.0.0.1',port),Handler)
    server.serve_forever()

def main():
    p=argparse.ArgumentParser(description='回声复盘 · 本地验证版')
    p.add_argument('--db',default='echo.sqlite3')
    p.add_argument('--port',default=8765,type=int)
    p.add_argument('--plannotator-data',help='显式连接本机 Plannotator 数据目录；只接入首次连接后的批准')
    p.add_argument('--bridge-once',action='store_true',help='扫描已连接的批准档案一次，然后退出')
    options=p.add_mutually_exclusive_group()
    options.add_argument('--ollama-model',help='选填：同时启动本地 Agent worker')
    options.add_argument('--demo-agent',action='store_true',help='选填：仅重放包内星桥展厅草案，不调用模型')
    args=p.parse_args()
    keys={r:(os.getenv('ECHO_'+r.upper()+'_KEY') or key()) for r in ('editor','reviewer','agent')}
    if len(set(keys.values()))!=3 or any(len(x)<20 or not x.isascii() for x in keys.values()):
        p.error('三种密钥必须不同，至少 20 个 ASCII 字符')
    service=Service(args.db)
    data_dir=args.plannotator_data or os.getenv('ECHO_PLANNOTATOR_DATA')
    if data_dir:
        try:service.watch=plannotator_watch.PlannotatorWatch(service,data_dir)
        except (ValueError,OSError) as exc:p.error(str(exc))
        if args.bridge_once:
            service.watch.tick();print('已检查 Plannotator 新批准。');return
        from threading import Thread
        Thread(target=service.watch.loop,daemon=True).start()
        print('Plannotator 联动已开启；不会导入首次连接前的历史批准。',flush=True)
    elif args.bridge_once:p.error('请指定 Plannotator 数据目录')
    print('打开 http://127.0.0.1:'+str(args.port),flush=True)
    for role,token in keys.items(): print(role+': '+token,flush=True)
    model=args.ollama_model or os.getenv('ECHO_OLLAMA_MODEL')
    worker=None
    if model or args.demo_agent:
        import subprocess,sys
        selection=['--demo'] if args.demo_agent else ['--ollama-model',model]
        worker=subprocess.Popen([sys.executable,str(ROOT/'agent_worker.py'),'--port',str(args.port),*selection],
                                env=dict(os.environ,ECHO_AGENT_KEY=keys['agent']))
    try:serve(service,args.port,keys)
    finally:
        if worker is not None and worker.poll() is None:
            worker.terminate()
            worker.wait(timeout=5)
if __name__=='__main__': main()

