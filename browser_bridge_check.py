"""Real Plannotator CLI/browser → on-disk approval → Echo watcher → questionnaire draft."""
import hashlib,json,os,subprocess,sys,tempfile,time,re
from pathlib import Path
from urllib import request
from playwright.sync_api import sync_playwright

N=18768
LOCAL=f'http://127.0.0.1:{N}'
KEYS={k:'bridge-test-only-'+k+'-0123456789' for k in ('editor','reviewer','agent')}
A=Path(os.environ['PLANNOTATOR_TEST_EXE']).resolve()
SRC=(Path.cwd()/'examples'/'guide-demo-excerpt.txt').read_text(encoding='utf-8')
SELF=Path(__file__).resolve()

def wait(f):
    for _ in range(160):
        try:
            ans=f()
            if ans:return ans
        except (OSError,ValueError,KeyError):pass
        time.sleep(.1)
    raise AssertionError('未观察到期待状态')

def api(base,op,body,key=None):
    headers={'Content-Type':'application/json'}
    if key:headers['Authorization']='Bearer '+key
    req=request.Request(base+op,data=json.dumps(body).encode(),headers=headers)
    return json.load(request.urlopen(req,timeout=4))

with tempfile.TemporaryDirectory() as td:
    work=Path(td);data=work/'plannotator-data';data.mkdir();safehome=work/'home';safehome.mkdir()
    inspect=work/'echo.sqlite3'
    env=dict(os.environ,**{'ECHO_'+k.upper()+'_KEY':v for k,v in KEYS.items()})
    log=(work/'echo.log').open('w+')
    echo=subprocess.Popen([sys.executable,str(SELF.parent/'echo.py'),'--db',str(inspect),'--port',str(N),'--plannotator-data',str(data),'--demo-agent'],env=env,stdout=log,stderr=log)
    def plans():return api(LOCAL,'/api/v1/plan_overview',{},KEYS['reviewer'])['items']
    def launch(seq,plan):
        ready=work/f'ready-{seq}'
        pe=dict(os.environ,HOME=str(safehome),PLANNOTATOR_DATA_DIR=str(data),PLANNOTATOR_ORIGIN='claude-code',PLANNOTATOR_PORT='0',
                PLANNOTATOR_READY_FILE=str(ready),PLANNOTATOR_REMOTE='0',PLANNOTATOR_BROWSER='none',PLANNOTATOR_SKIP_BROWSER_OPEN='1',
                PLANNOTATOR_AI='disabled',PLANNOTATOR_SHARE='disabled',PLANNOTATOR_FEEDBACK_HISTORY='1',PLANNOTATOR_RELAY_URL='http://127.0.0.1:9')
        pout=(work/f'hook-{seq}.out').open('w+b')
        p=subprocess.Popen([str(A)],cwd=work,env=pe,stdin=subprocess.PIPE,stdout=pout,stderr=pout)
        payload={'hook_event_name':'PermissionRequest','tool_name':'ExitPlanMode','session_id':'bridge-demo','permission_mode':'plan','tool_input':{'plan':plan}}
        p.stdin.write(json.dumps(payload,ensure_ascii=False).encode());p.stdin.close()
        base=wait(lambda:f"http://localhost:{json.loads(ready.read_text().splitlines()[0])['port']}")
        plan_data=json.load(request.urlopen(base+'/api/plan',timeout=4))
        return p,pout,base,plan_data
    try:
        wait(lambda:request.urlopen(LOCAL,timeout=1).status==200)
        p,logs,base,d=launch(1,'# 只退回的计划\n\n不应该创建问卷。')
        try:
            api(base,'/api/deny',{'serverSession':d['serverSession'],'feedback':'请修改并重新提交'},None)
            assert p.wait(timeout=10)==0
        finally:
            if p.poll() is None:p.terminate()
            logs.close()
        time.sleep(2.3)
        assert not plans(), '退回不应触发'
        p,logs,base,d=launch(2,SRC)
        try:
            with sync_playwright() as pw:
                chrome=pw.chromium.launch(executable_path=os.getenv('ECHO_CHROMIUM'),args=['--no-sandbox'])
                t=chrome.new_page();t.goto(base)
                t.wait_for_timeout(1150)
                for _ in range(4):
                    candidates=t.get_by_role('button',name=re.compile(r'^(继续|Continue|知道了|Got it)$'))
                    hit=next((e for e in reversed(candidates.all()) if e.is_visible()),None)
                    if hit is None:break
                    hit.click(timeout=5000);t.wait_for_timeout(200)
                t.locator('button[data-decision-primary]').first.click(timeout=8000)
                try:
                    p.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    # Some browser hosts present a separate confirmation menu.
                    for label in ('批准方案','批准并继续','确认批准','批准并提交','批准'):
                        hits=t.get_by_role('button',name=label,exact=True)
                        if hits.count() and hits.last.is_visible():
                            hits.last.click(timeout=3000)
                            try:p.wait(timeout=2);break
                            except subprocess.TimeoutExpired:pass
                assert p.poll()==0, t.locator('body').inner_text()[:1200]
                draft=wait(lambda:next((x for x in plans() if x['state']=='draft_ready'),None))
                assert len(plans())==1 and draft['plannotator'] and draft['activity'] is None
                k=api(LOCAL,'/api/v1/plan_overview',{'id':draft['id']},KEYS['reviewer'])
                assert k['source']==SRC and k['digest']==hashlib.sha256(SRC.encode()).hexdigest()
                assert k['draft']['surveys']['participant'][1]['text'].startswith('在青禾书店签到时')
                other=chrome.new_page();other.goto(LOCAL)
                other.get_by_label('工作身份').select_option('reviewer')
                other.get_by_label('本地访问密钥').fill(KEYS['reviewer'])
                other.get_by_role('button',name='进入工作台').click()
                other.get_by_role('button',name='从已审批方案起草问卷').click()
                other.get_by_role('button',name=k['title']+' · 问卷待人工审批',exact=True).click()
                other.get_by_text('已在 Plannotator 批准，无需重复审批方案。').wait_for()
                assert not other.get_by_role('button',name='打开正式问卷与反馈').count()
                other.get_by_role('button',name='批准问卷并生成链接').click()
                other.get_by_role('button',name='打开正式问卷与反馈').click()
                other.get_by_role('link',name='打开参与者问卷').wait_for()
                chrome.close()
        finally:
            if p.poll() is None:p.terminate()
            logs.close()
        print('真实 Plannotator 中文浏览器「批准」→ 本地批准档案 → 自动问卷草案 → 人工批准后显示链接；退回零导入，原文哈希一致。')
    finally:
        echo.terminate();echo.wait(timeout=8);log.close()
