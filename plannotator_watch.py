"""Watch local Plannotator's committed plan approvals, not browser clicks."""
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path
import json, os, stat, time
from contextlib import closing

DDL="""
CREATE TABLE IF NOT EXISTS bridge_watch(root TEXT PRIMARY KEY, since REAL NOT NULL);
CREATE TABLE IF NOT EXISTS bridge_cursor(root TEXT NOT NULL, project TEXT NOT NULL, file_id TEXT NOT NULL, offset INTEGER NOT NULL, trail BLOB NOT NULL, PRIMARY KEY(root,project));
CREATE TABLE IF NOT EXISTS bridge_pending(root TEXT NOT NULL,event_id TEXT NOT NULL, project TEXT NOT NULL,slug TEXT NOT NULL,version INTEGER NOT NULL,target TEXT NOT NULL,state TEXT NOT NULL,last_issue TEXT, last_try REAL NOT NULL DEFAULT 0,
 PRIMARY KEY(root,event_id));
"""
LIMIT=2_000_000
def bounded_name(s):
    return isinstance(s,str) and 1<=len(s)<=200 and s not in ('.','..') and not any(c in s for c in ('/',chr(92),':',chr(0)))
def clock(ts):
    try:
        d=datetime.fromisoformat(ts.replace('Z','+00:00'))
        return d.timestamp() if d.tzinfo else -1
    except (ValueError,TypeError,AttributeError,OverflowError):
        return -1
def identifier(st):return f'{st.st_dev}:{st.st_ino}'
def open_plain(f):
    st=f.lstat()
    if not stat.S_ISREG(st.st_mode) or f.is_symlink():raise ValueError('not_plain_file')
    return f.open('rb')

class PlannotatorWatch:
    def __init__(self,service,root):
        self.s=service
        self.root=Path(root).expanduser().resolve()
        if not self.root.is_dir():raise ValueError('Plannotator 数据目录不存在；请指定已有目录')
        self.key=str(self.root)
        # On first connection begin now, never create questionnaires for historical approvals.
        with closing(self.s.db()) as d,d:
            d.execute('BEGIN IMMEDIATE')
            added=d.execute('INSERT OR IGNORE INTO bridge_watch VALUES(?,?)',(self.key,time.time())).rowcount
            if added:
                for project,f in self.files():
                    try:
                        with open_plain(f) as src:
                            count=src.seek(0,2)
                            # Ignore complete historical records. An in-progress line is re-read using its time gate.
                            src.seek(max(count-65536,0));buf=src.read(65536)
                            last=buf.rfind(b'\n')
                            if last<0:continue
                            end=max(count-65536,0)+last+1
                            src.seek(max(0,end-64));tail=src.read(min(64,end))
                            d.execute('INSERT OR IGNORE INTO bridge_cursor VALUES(?,?,?,?,?)',(self.key,project,identifier(os.fstat(src.fileno())),end,tail))
                    except (ValueError,OSError):continue
    def files(self):
        fb=self.root/'feedback'
        if not fb.is_dir() or fb.is_symlink() or fb.resolve()!=fb:return
        for p in fb.iterdir():
            if not p.is_dir() or p.is_symlink() or p.resolve()!=p or not bounded_name(p.name):continue
            f=p/'index.jsonl'
            if f.is_file() and not f.is_symlink():yield p.name,f
    def _clean_record(self,line,since,project):
        try:raw=json.loads(line)
        except (ValueError,UnicodeError):return None
        if not isinstance(raw,dict) or raw.get('v')!=1 or raw.get('client')!='plannotator' or raw.get('surface')!='plan' or raw.get('decision') not in ('approved','approved-with-notes') or raw.get('project')!=project or clock(raw.get('ts'))<since:return None
        target=raw.get('target')
        if not isinstance(target,dict):return None
        slug=target.get('slug'); version=target.get('planVersion'); name=target.get('planVersionFile')
        if not bounded_name(slug) or type(version) is not int or not 1<=version<=999999 or not isinstance(name,str) or len(name)>4096:
            return None
        # Same plan + version means same task, even across index replay and overlapping scanners.
        key=sha256(json.dumps([self.key,project,slug,version],ensure_ascii=False).encode()).hexdigest()
        return key,project,slug,version,name,('pending_note' if raw['decision']=='approved-with-notes' else 'pending')
    def _scan(self,project,f):
        # Cursor is advanced in the same transaction that records pending approvals.
        with open_plain(f) as src, closing(self.s.db()) as d,d:
            fid=identifier(os.fstat(src.fileno()))
            d.execute('BEGIN IMMEDIATE')
            since=d.execute('SELECT since FROM bridge_watch WHERE root=?',(self.key,)).fetchone()[0]
            prev=d.execute('SELECT file_id,offset,trail FROM bridge_cursor WHERE root=? AND project=?',(self.key,project)).fetchone()
            pos=0
            if prev and prev['file_id']==fid:
                tail=prev['trail']; off=prev['offset']
                src.seek(max(0,off-len(tail)))
                if (off==0 or tail) and src.read(len(tail))==tail:pos=off
            src.seek(pos)
            for _ in range(120):
                line=src.readline(LIMIT+1)
                if not line:break
                if not line.endswith(b'\n'):
                    if len(line)<=LIMIT:break # A partial current line stays unconsumed.
                    # Bounded scan past an oversized record. Do not parse any suffix.
                    for _ in range(16):
                        line=src.readline(LIMIT+1)
                        if line.endswith(b'\n'):pos=src.tell();break
                        if not line:break
                    break
                pos=src.tell()
                good=self._clean_record(line,since,project)
                if good:
                    d.execute("INSERT OR IGNORE INTO bridge_pending(root,event_id,project,slug,version,target,state) VALUES(?,?,?,?,?,?,?)",(self.key,*good))
                    if good[-1]=='pending_note':
                        d.execute("UPDATE bridge_pending SET state='pending_note' WHERE root=? AND event_id=? AND state='pending'",(self.key,good[0]))
            src.seek(max(0,pos-64));trail=src.read(min(64,pos))
            d.execute('INSERT INTO bridge_cursor VALUES(?,?,?,?,?) ON CONFLICT(root,project) DO UPDATE SET file_id=excluded.file_id,offset=excluded.offset,trail=excluded.trail',(self.key,project,fid,pos,trail))
    def _source(self,x):
        relative=Path('history')/x['project']/x['slug']/f"{x['version']:03}.md"
        want=self.root/relative
        provided=Path(x['target'])
        if not provided.is_absolute():raise ValueError('path_mismatch')
        if provided!=want:
            # Windows can spell the same directory using an 8.3 alias (e.g. TEMP).
            # Check its identity, but always open the computed, checked archive path below.
            if os.name!='nt' or provided.resolve(strict=False)!=want:
                raise ValueError('path_mismatch')
        for p in (self.root/'history',want.parent.parent,want.parent,want):
            if p.is_symlink() or p.resolve()!=p:raise ValueError('path_mismatch')
        with open_plain(want) as f:data=f.read(168001)
        if len(data)>168000:raise ValueError('plan_too_large')
        source=data.decode('utf-8')
        title=next((line.lstrip('# ').strip() for line in source.splitlines() if line.startswith('# ') and line.strip('# ').strip()),x['slug'])
        if not source.strip():raise ValueError('plan_empty')
        return source,sha256(data).hexdigest(),title[:140]
    def tick(self):
        for project,f in self.files():
            try:self._scan(project,f)
            except (ValueError,OSError):continue
        with closing(self.s.db()) as d:
            work=d.execute("SELECT * FROM bridge_pending WHERE root=? AND state IN ('pending','pending_note') ORDER BY last_try,rowid LIMIT 50",(self.key,)).fetchall()
        for x in work:
            state='sent';issue=None
            try:
                source,digest,title=self._source(x)
                # Only forward the decision flag. Never transfer the archive's raw note.
                decision='approved-with-notes' if x['state']=='pending_note' else 'approved'
                self.s.act('ingest_plannotator','bridge',schema='plannotator.approved.v1',decision=decision,
                           event_id=x['event_id'],title=title,source=source,digest=digest)
            except FileNotFoundError:
                state=x['state'];issue='批准版本文件暂缺，稍后重试'
            except PermissionError:
                state=x['state'];issue='版本文件暂不可读，稍后重试'
            except (ValueError,UnicodeError):
                state='blocked';issue='版本路径或内容不符合要求，未读取替代版本'
            except OSError:
                state=x['state'];issue='本地输入暂不可用，稍后重试'
            with closing(self.s.db()) as d,d:
                d.execute("UPDATE bridge_pending SET state=?,last_issue=?,last_try=? WHERE root=? AND event_id=? AND state=?",(state,issue,time.time(),self.key,x['event_id'],x['state']))
    def loop(self):
        import sqlite3
        while True:
            try:self.tick()
            except (OSError,ValueError,sqlite3.Error) as exc:
                print('Plannotator 联动暂缓：'+type(exc).__name__+'，将自动重试。',flush=True)
            time.sleep(2)

