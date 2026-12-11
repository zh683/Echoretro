"""A frozen, human-approved questionnaire can be reused without sharing an activity or token."""
import json

DDL="""
CREATE TABLE IF NOT EXISTS execution_survey(
 run_id TEXT PRIMARY KEY REFERENCES execution_run(run_id),
 activity TEXT NOT NULL UNIQUE REFERENCES activity(id),
 draft TEXT NOT NULL REFERENCES generated_draft(id),
 opened_at INTEGER NOT NULL);
"""
ROLES={'run_survey_open':('reviewer',),'run_survey_lookup':('editor','reviewer')}
READ_OPS={'run_survey_lookup'}

def run(service,d,op,actor,f,key,clean,Reject):
    import time
    from plan_agent import GEN_VERSION,encode
    rid=clean(f['run_id'],100)
    r=service.one(d,'SELECT * FROM execution_run WHERE run_id=?',rid)
    existing=d.execute('SELECT activity,draft,opened_at FROM execution_survey WHERE run_id=?',(rid,)).fetchone()
    if op=='run_survey_lookup':
        return dict(survey=dict(existing) if existing else None)
    if existing:return dict(existing)
    if r['state']!='closed':
        raise Reject('请在本场执行验收后再开启独立问卷')
    template=service.one(d,"""SELECT g.id,g.payload FROM generated_draft g
        JOIN approved_plan_inbox p ON p.id=g.plan
        WHERE p.id=? AND p.digest=? AND g.status='published' ORDER BY g.rowid DESC LIMIT 1""",r['plan_id'],r['digest'])
    payload=json.loads(template['payload'])
    names={n['id']:n['label'] for n in payload['nodes']}
    a=service.run(d,'activity',actor,dict(title=r['title'][:138],nodes=[dict(id=n['label'],text=n['quote']) for n in payload['nodes']]))
    for role,tok in (('participant',a['token']),('executor',a['executor_token'])):
        qs=payload['surveys'][role]
        for item in qs:item['node']=names[item['node']]
        d.execute('DELETE FROM form_spec WHERE token=?',(tok,))
        d.execute('INSERT INTO form_spec VALUES(?,?,?,?,?,?)',(tok,a['id'],a['version'],qs[0]['node'],GEN_VERSION,encode(qs)))
    now=int(time.time())
    d.execute('INSERT INTO execution_survey VALUES(?,?,?,?)',(rid,a['id'],template['id'],now))
    service.audit(d,actor,op,rid)
    return dict(activity=a['id'],draft=template['id'],opened_at=now)
