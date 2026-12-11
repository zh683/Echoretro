"""Authenticated, idempotent Plannotator approval ingestion."""
import hashlib, re
DDL="""
CREATE TABLE IF NOT EXISTS plannotator_approval(
 event_id TEXT PRIMARY KEY, plan TEXT NOT NULL UNIQUE REFERENCES approved_plan_inbox(id),
 digest TEXT NOT NULL, source_title TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS plannotator_note_check(
 plan TEXT PRIMARY KEY REFERENCES approved_plan_inbox(id), summary TEXT);
"""
TOKEN=re.compile(r'^[A-Za-z0-9_-]{12,100}$')
SHA=re.compile(r'^[a-f0-9]{64}$')
SCHEMA='plannotator.approved.v1'

def ingest(s,d,f,key,clean,Reject):
    if set(f)!={'schema','decision','event_id','title','source','digest'}:
        raise Reject('事件结构不正确')
    if f['schema']!=SCHEMA or f['decision'] not in ('approved','approved-with-notes'):
        raise Reject('仅接受已确认的方案批准事件')
    eid=f['event_id']; digest=f['digest']
    if not isinstance(eid,str) or not TOKEN.fullmatch(eid) or not isinstance(digest,str) or not SHA.fullmatch(digest):
        raise Reject('事件编号或版本指纹无效')
    source=f['source'];title=clean(f['title'],140)
    if not isinstance(source,str) or not source.strip() or len(source)>42000:
        raise Reject('需要完整方案原文（最多 42000 字）')
    if hashlib.sha256(source.encode('utf-8')).hexdigest()!=digest:
        raise Reject('版本指纹与收到的方案原文不符')
    prior=d.execute('SELECT plan,digest,source_title FROM plannotator_approval WHERE event_id=?',(eid,)).fetchone()
    if prior:
        if prior['digest']!=digest or prior['source_title']!=title:
            raise Reject('同一事件编号不能绑定另一份方案')
        return dict(id=prior['plan'],duplicate=True)
    id=key()
    has_note=f['decision']=='approved-with-notes'
    state='awaiting_plan_review' if has_note else 'queued'
    d.execute("INSERT INTO approved_plan_inbox(id,title,source,digest,state) VALUES(?,?,?,?,?)",(id,title,source,digest,state))
    if has_note:
        d.execute('INSERT INTO plannotator_note_check(plan) VALUES(?)',(id,))
    d.execute("INSERT INTO plannotator_approval VALUES(?,?,?,?)",(eid,id,digest,title))
    s.audit(d,'bridge','plannotator_approved',id)
    return dict(id=id,state=state,duplicate=False)

