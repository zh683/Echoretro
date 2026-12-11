"""Bounded, atomic CSV import. Unknown is distinct from numeric zero."""
import csv,hashlib,io,json,re,time
from decimal import Decimal
DDL="""
CREATE TABLE IF NOT EXISTS execution_metric(
 run_id TEXT NOT NULL,task_id TEXT NOT NULL,row_key TEXT NOT NULL,metric TEXT NOT NULL,value TEXT,unit TEXT NOT NULL,
 source TEXT NOT NULL,status TEXT NOT NULL DEFAULT 'pending' CHECK(status IN ('pending','verified','rejected')),
 PRIMARY KEY(run_id,row_key),FOREIGN KEY(run_id,task_id) REFERENCES execution_task(run_id,task_id));
CREATE TABLE IF NOT EXISTS execution_metric_import(
 run_id TEXT NOT NULL REFERENCES execution_run(run_id), digest TEXT NOT NULL,count INTEGER NOT NULL,PRIMARY KEY(run_id,digest));
"""
COLS=['记录编号','任务编号','指标','数值','单位','来源']
READ_OPS={'run_metrics','run_metrics_preview'}
ROLES={**{op:('editor','reviewer') for op in READ_OPS},'run_metrics_import':('editor',),'run_metric_verify':('reviewer',)}

def run(s,d,op,actor,f,key,clean,Reject):
    rid=f['run_id']
    r=s.one(d,'SELECT run_id,state FROM execution_run WHERE run_id=?',rid)
    if op=='run_metrics':
        return dict(items=s.all(d,'SELECT m.*,t.task_key FROM execution_metric m JOIN execution_task t USING(task_id) WHERE m.run_id=? ORDER BY m.rowid',rid))
    if op=='run_metric_verify':
        v=f['verified']
        if type(v) is not bool:raise Reject('须明确选择采信或驳回')
        if r['state']!='active':raise Reject('仅执行中的场次可审核数据')
        state='verified' if v else 'rejected'
        if not d.execute("UPDATE execution_metric SET status=? WHERE run_id=? AND row_key=? AND status='pending'",(state,rid,f['row_key'])).rowcount:raise Reject('没有该待核对记录')
        s.audit(d,actor,op,rid);return dict(status=state)
    text=f['csv']
    if not isinstance(text,str) or not 1<=len(text.encode('utf-8'))<=64000:raise Reject('请提供 64 KB 以内 UTF-8 CSV')
    try:
        rd=csv.reader(io.StringIO(text.lstrip(chr(65279)),newline=''),strict=True)
        if next(rd,[])!=COLS:raise Reject('CSV 表头须为：'+','.join(COLS))
        tasks={x['task_key']:x['task_id'] for x in s.all(d,'SELECT task_key,task_id FROM execution_task WHERE run_id=?',rid)}
        rows=[];seen=set()
        for line in rd:
            if not line:continue
            if len(line)!=6 or len(rows)>=100:raise Reject('每次导入最多 100 行，每行须为 6 列')
            rk,tk,m,v,u,src=[x.strip() for x in line]
            if not re.fullmatch(r'[A-Za-z0-9_.-]{1,80}',rk) or rk in seen or tk not in tasks:raise Reject('记录编号重复/无效，或任务不属于本场')
            seen.add(rk)
            if v in ('','未知'):value=None
            elif re.fullmatch(r'[0-9]{1,10}(\.[0-9]{1,5})?',v):
                value=format(Decimal(v).normalize(),'f')
            else:raise Reject('数值须为非负十进制数，缺值请留空或填未知')
            rows.append(dict(row_key=rk,task_key=tk,metric=clean(m,80),value=value,unit=clean(u,30),source=clean(src,600)))
    except csv.Error as e:raise Reject('CSV 格式错误，请检查引号') from e
    if not rows:raise Reject('CSV 没有可预览的数据')
    fingerprint=hashlib.sha256(json.dumps(rows,sort_keys=True,ensure_ascii=False).encode()).hexdigest()
    if op=='run_metrics_preview':
        return dict(digest=fingerprint,items=rows)
    if f.get('digest')!=fingerprint:raise Reject('请重新预览并确认此批次')
    prev=d.execute('SELECT count FROM execution_metric_import WHERE run_id=? AND digest=?',(rid,fingerprint)).fetchone()
    if prev:return dict(count=prev['count'],duplicate=True)
    if r['state']!='active':raise Reject('仅执行中的场次可导入实绩')
    if d.execute('SELECT COUNT(*) FROM execution_metric WHERE run_id=?',(rid,)).fetchone()[0]+len(rows)>1000:raise Reject('每场最多登记 1000 条指标')
    for a in rows:
        if d.execute('SELECT 1 FROM execution_metric WHERE run_id=? AND row_key=?',(rid,a['row_key'])).fetchone():raise Reject('记录编号已存在，未覆盖旧结果')
        d.execute('INSERT INTO execution_metric(run_id,task_id,row_key,metric,value,unit,source) VALUES(?,?,?,?,?,?,?)',
                  (rid,tasks[a['task_key']],a['row_key'],a['metric'],a['value'],a['unit'],a['source']))
    d.execute('INSERT INTO execution_metric_import VALUES(?,?,?)',(rid,fingerprint,len(rows)))
    s.audit(d,actor,op,rid);return dict(count=len(rows),duplicate=False)
