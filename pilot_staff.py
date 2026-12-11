"""Project bearer scopes for the isolated internal-pilot API, not SSO."""
import hashlib,re,time
from contextlib import closing
from pilot_access import AccessDenied,require_member,issue,revoke
from pilot_bind import resolve_form

DDL="""
CREATE TABLE IF NOT EXISTS pilot_staff_token(
 id TEXT PRIMARY KEY,digest TEXT NOT NULL UNIQUE,project TEXT NOT NULL,principal TEXT NOT NULL,expires INTEGER NOT NULL,
 revoked INTEGER);
"""
READ={'run_list','run_detail','run_metrics','run_csv','run_survey_lookup'}
WRITE={'run_evidence_submit','run_task_status','guest_issue','guest_revoke'}

def digest(token):return hashlib.sha256(token.encode('ascii')).hexdigest()

def mint(d,project,principal,ttl=86400):
    import secrets
    if type(ttl) is not int or not 60<=ttl<=7*86400:raise ValueError('有效期必须为 1 分钟至 7 天')
    require_member(d,principal,project)
    ident=secrets.token_urlsafe(18);raw='staff_'+secrets.token_urlsafe(24)
    d.execute('INSERT INTO pilot_staff_token VALUES(?,?,?,?,?,NULL)',(ident,digest(raw),project,principal,int(time.time())+ttl))
    return dict(staff_id=ident,token=raw)

def act(s,token,op,f,key,clean,Reject):
    if op not in READ|WRITE or not re.fullmatch(r'staff_[A-Za-z0-9_-]{32}',token):
        raise Reject('未授权的项目操作')
    # Scoped operations only. The unscoped local workbench still requires its distinct owner/reviewer keys.
    with closing(s.db()) as d,d:
        d.execute('BEGIN IMMEDIATE' if op in WRITE else 'BEGIN')
        row=d.execute('SELECT project,principal FROM pilot_staff_token WHERE digest=? AND revoked IS NULL AND expires>?',(digest(token),int(time.time()))).fetchone()
        if row is None:raise Reject('项目工作凭证无效')
        project,principal=row
        try:
            require_member(d,principal,project,'operator' if op in WRITE else 'viewer')
            if op=='run_list':
                if f:raise Reject('此项目列表不接收筛选字段')
                return s.run(d,op,'editor',{'project':project})
            rid=clean(f.get('run_id'),100)
            check=d.execute('SELECT project FROM execution_run WHERE run_id=?',(rid,)).fetchone()
            if not check or check['project']!=project:raise Reject('未授权的项目场次')
            if op=='guest_issue':
                spec=s.one(d,'SELECT activity FROM execution_survey WHERE run_id=?',rid)
                grant,guest=issue(d,principal,(project,rid,spec['activity'],f.get('audience')),resolve_form,f.get('ttl',86400))
                s.audit(d,'staff',op,rid)
                return dict(grant_id=grant,path='/g/'+guest)
            if op=='guest_revoke':
                grant=clean(f.get('grant_id'),100)
                if not d.execute('SELECT 1 FROM guest_grant WHERE run_id=? AND project_id=? AND id=?',(rid,project,grant)).fetchone():raise Reject('此链接不属于本场')
                revoke(d,principal,project,grant)
                s.audit(d,'staff',op,rid);return dict(revoked=True)
            return s.run(d,op,'editor',{**f,'run_id':rid})
        except AccessDenied as ex:raise Reject('项目权限不足') from ex
        except (KeyError,TypeError) as ex:raise Reject('项目操作参数不正确') from ex
