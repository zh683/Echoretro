"""New plan + real Plannotator archive + real local model, using no example draft."""
import hashlib,json,os,platform,socket,subprocess,sys,tempfile,time
from pathlib import Path
from urllib import request
ROOT=Path(__file__).resolve().parents[1]
PLAN='# 社区修补课堂\n上午签到时，参与者领取标有号码的工具。\n下午由志愿者演示旧物陈列。'
CONSTRAINT='只针对上午的签到和工具领取起草；不要提问下午活动。'
RAW_NOTE='验收标记：含私下备注。只审上午部分。'
def port():
    with socket.socket() as s:
        s.bind(('127.0.0.1',0))
        return s.getsockname()[1]
def fetch(url,data=None,key=None):
    h={'Content-Type':'application/json'}
    if key:h['Authorization']='Bearer '+key
    r=request.Request(url,data=json.dumps(data,ensure_ascii=False).encode('utf-8') if data is not None else None,headers=h)
    with request.build_opener(request.ProxyHandler({})).open(r,timeout=5) as x:return x.read()
def cli(url,operation,body,key=None):
    return json.loads(fetch(url+operation,body,key))
def until(fn,wait=30):
    last=None
    for _ in range(wait*5):
        try:
            if out:=fn():return out
        except (OSError,ValueError,KeyError,IndexError) as e:last=e
        time.sleep(.2)
    raise RuntimeError(f'readiness timed out: {type(last).__name__}')
def stop(p):
    if p.poll() is not None:return
    if os.name=='nt':
        subprocess.run(['taskkill','/PID',str(p.pid),'/T','/F'],capture_output=True,timeout=15)
    else:p.terminate()
    p.wait(15)
active_port=port()
ep=f'http://127.0.0.1:{active_port}'
rk='acceptance-only-reviewer-local'
ak='acceptance-only-agent-local'
env=dict(os.environ,PYTHONUTF8='1',ECHO_REVIEWER_KEY=rk,ECHO_AGENT_KEY=ak)
assert os.environ.get('PLANNOTATOR_TEST_EXE'), 'native Plannotator binary required'
exe=Path(os.environ['PLANNOTATOR_TEST_EXE']).resolve()
subprocess.run([str(exe),'--version'],check=True)
with tempfile.TemporaryDirectory(prefix='echo-accept-') as td:
    work=Path(td);store=work/'批准档案';store.mkdir()
    db=work/'echo.sqlite3'; ready=work/'ready.json'; home=work/'home';home.mkdir()
    fullenv=dict(env,PLANNOTATOR_DATA_DIR=str(store))
    eargs=['--db',str(db),'--port',str(active_port)]
    if os.name=='nt':
        launch=['cmd.exe','/d','/c','call',str(ROOT/'start-with-plannotator.cmd'),*eargs]
    else:
        launch=[sys.executable,str(ROOT/'echo.py'),'--plannotator-data',str(store),*eargs]
    child=subprocess.Popen(launch,env=fullenv,cwd=ROOT,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    try:
        until(lambda:fetch(ep+'/'))
        bh_env=dict(fullenv,HOME=str(home),XDG_DATA_HOME=str(home),PLANNOTATOR_ORIGIN='claude-code',PLANNOTATOR_PORT=str(port()),
                    PLANNOTATOR_READY_FILE=str(ready),PLANNOTATOR_BROWSER='none',PLANNOTATOR_AI='disabled',PLANNOTATOR_REMOTE='0',
                    PLANNOTATOR_SKIP_BROWSER_OPEN='1',PLANNOTATOR_SHARE='disabled',PLANNOTATOR_FEEDBACK_HISTORY='1',PLANNOTATOR_RELAY_URL='http://127.0.0.1:9')
        hook=subprocess.Popen([str(exe)],cwd=work,env=bh_env,stdin=subprocess.PIPE,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        try:
            inp={'hook_event_name':'PermissionRequest','tool_name':'ExitPlanMode','session_id':'echo-acceptance','permission_mode':'plan','tool_input':{'plan':PLAN}}
            hook.stdin.write(json.dumps(inp,ensure_ascii=False).encode('utf-8'));hook.stdin.close()
            hbase=until(lambda:'http://127.0.0.1:'+str(json.loads(ready.read_text(encoding='utf-8').splitlines()[0])['port']))
            plan=json.loads(fetch(hbase+'/api/plan'))
            assert cli(hbase,'/api/approve',{'serverSession':plan['serverSession'],'feedback':RAW_NOTE})['ok']
            assert hook.wait(20)==0
        finally:stop(hook)
        api=ep+'/api/v1/'
        item=until(lambda:cli(api,'plan_overview',{},rk)['items'])[0]
        assert item['note_pending'] and item['plannotator']
        assert cli(api,'agent_jobs',{},ak)['items']==[]
        stamp={k:item[k] for k in ('id','digest')}
        cli(api,'confirm_plannotator_notes',dict(**stamp,no_constraints=False,summary=CONSTRAINT),rk)
        job=cli(api,'agent_jobs',{},ak)['items'][0]
        assert job['source'].strip()==PLAN and job['approval_constraints']==CONSTRAINT
        assert RAW_NOTE not in json.dumps(job,ensure_ascii=False)
        started=time.monotonic()
        subprocess.run([sys.executable,str(ROOT/'agent_worker.py'),'--once','--port',str(active_port),'--agent-cmd',
                        sys.executable,str(ROOT/'checks'/'llamacpp_agent.py')],env=env,cwd=ROOT,check=True,timeout=300)
        draft=cli(api,'plan_overview',{'id':item['id']},rk)
        assert draft['state']=='draft_ready' and draft['activity'] is None
        for role,qs in draft['draft']['surveys'].items():
            assert qs and all('上午' in q['quote'] and '下午' not in q['text'] and q['quote'] in PLAN for q in qs)
            print(role, [q['text'] for q in qs], flush=True)
        ptext=draft['draft']['surveys']['participant'][0]['text']
        etext=draft['draft']['surveys']['executor'][0]['text']
        assert ptext!=etext and any(w in etext for w in ('发放','发了','发出','核对','登记','记录','发给')), 'executor question does not cover their actual duty or records'
        pub=cli(api,'publish_survey',dict(**stamp,draft_id=draft['draft']['id']),rk)
        links=cli(api,'dashboard',{'id':pub['activity']},rk)['links']
        assert {x['role'] for x in links}=={'participant','executor'}
        public=cli(ep,'/forms/read',{'token':next(x['token'] for x in links if x['role']=='participant')})
        assert public['questions'] and 'approval_constraints' not in public and RAW_NOTE not in str(public)
        print(f'PASS {platform.system()} {platform.release()}: real Plannotator approval with notes, human confirmation, real Qwen inference via llama.cpp in {time.monotonic()-started:.1f}s, separate survey release.',flush=True)
    finally:stop(child)
