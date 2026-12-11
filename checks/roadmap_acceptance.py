"""Real Chromium / loopback HTTP / official MCP client. Run from repo root."""
import asyncio,json,os,socket,subprocess,sys,time,urllib.request
from contextlib import closing
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from test_roadmap import Roadmap
import pilot_staff
from echo import key,clean,Reject
from mcp import ClientSession,StdioServerParameters
from mcp.client.stdio import stdio_client
from playwright.sync_api import sync_playwright
from urllib.error import HTTPError
class Case(Roadmap):pass

def free():
    with socket.socket() as x:
        x.bind(('127.0.0.1',0))
        return x.getsockname()[1]
def wait(url):
    for _ in range(60):
        try:
            with urllib.request.urlopen(url,timeout=1):return
        except OSError:time.sleep(.1)
    raise AssertionError('回环服务未就绪')
def login(page,url,role,credential):
    page.goto(url);page.get_by_label('工作身份').select_option(role)
    page.get_by_label('本地访问密钥').fill(credential)
    page.get_by_role('button',name='进入工作台').click()
    page.get_by_role('heading',name='活动与复盘').wait_for()
async def check_mcp(port,token,expect):
    env={'PYTHONUTF8':'1','PYTHONDONTWRITEBYTECODE':'1','ECHO_PORT':str(port),'ECHO_KB_READ_KEY':token}
    params=StdioServerParameters(command=sys.executable,args=['mcp_readonly.py'],env=env)
    async with stdio_client(params) as (read,write):
        async with ClientSession(read,write) as s:
            await s.initialize()
            tools=(await s.list_tools()).tools
            assert [x.name for x in tools]==['search_published_rules']
            data=await s.call_tool('search_published_rules',{'scope':'导览试点'})
            assert not data.isError
            result=data.structuredContent or json.loads(data.content[0].text)
            assert len(result['items'])==(1 if expect else 0)
            if expect:assert result['items'][0]['rule_id']==expect
t=Case();t.setUp()
children=[]
try:
    operation=t.make_plan()
    ra,activity,a,_=t.with_proof(operation,1)
    rb,_,b,_=t.with_proof(operation,2)
    rid=t.rule([a,b])
    t.c('kb_snapshot','reviewer',rule_id=rid,review_due=int(time.time())+3600)
    scope_token=t.c('kb_key_issue','reviewer',project='东区')['token']
    other_port=free()
    port=free()
    url=f'http://127.0.0.1:{port}'
    for_role={'ECHO_EDITOR_KEY':'roadmap-check-editor-local','ECHO_REVIEWER_KEY':'roadmap-check-reviewer-local'}
    env=dict(os.environ,**for_role,PYTHONUTF8='1',PYTHONDONTWRITEBYTECODE='1')
    children.append(subprocess.Popen([sys.executable,'echo.py','--db',t.s.path,'--port',str(port)],env=env,stdout=subprocess.DEVNULL))
    children.append(subprocess.Popen([sys.executable,'pilot_cli.py','--db',t.s.path,'serve','--port',str(other_port)],env=env,stdout=subprocess.DEVNULL))
    wait(url)
    with closing(t.s.db()) as d,d:
        d.execute("INSERT INTO project_member VALUES('东区','staff-test','operator')")
        staff=pilot_staff.mint(d,'东区','staff-test')['token']
    guest=pilot_staff.act(t.s,staff,'guest_issue',dict(run_id=ra,audience='participant',ttl=600),key,clean,Reject)
    gu=f'http://127.0.0.1:{other_port}'+guest['path'];wait(gu)
    with sync_playwright() as w:
        b=w.chromium.launch(executable_path=os.getenv('ECHO_CHROMIUM'),args=['--no-sandbox'])
        p=b.new_page();p.on('dialog',lambda d:d.accept())
        login(p,url,'editor',for_role['ECHO_EDITOR_KEY'])
        p.get_by_role('button',name='场次执行',exact=True).click()
        p.get_by_label('场次名称').fill('浏览器独立场次')
        p.get_by_role('button',name='创建准备场次').click()
        p.get_by_role('heading',name='浏览器独立场次').wait_for()
        for label,what in {'活动目标':'记录现场核销','指标与计算方法':'同批核销比','基线或未知原因':'尚无可信口径','记录来源':'虚构台账','资源限制和护栏':'不填个人信息'}.items():
            p.get_by_label(label).fill(what)
        p.get_by_role('button',name='保存验收口径').click()
        p.get_by_text('验收口径已保存。',exact=True).wait_for()
        p.get_by_label('任务名称').fill('门口记录')
        p.get_by_label('负责人',exact=True).fill('测试值班员')
        p.get_by_label('完成期限').fill('2026-12-12T20:00')
        p.get_by_label('完成标准').fill('能够核对台账')
        p.get_by_label('方案原句').fill('两处场馆开展双向导览')
        p.get_by_role('button',name='保存场次任务').click()
        p.get_by_role('heading',name='门口记录').wait_for()
        p.get_by_role('button',name='确认开场').click()
        p.get_by_text('已确认开场。',exact=True).wait_for()
        p.get_by_role('button',name='填入 CSV 格式示例').click()
        p.get_by_role('button',name='预览指标 CSV').click()
        p.get_by_text('实际发卡数 · 未知 · 本场当班记录').wait_for()
        p.get_by_role('button',name='确认导入指标 CSV').click()
        p.get_by_text('实际发卡数：未知 · 待核对').wait_for()
        print('05 browser: real run creation, brief, exact plan quote, activation and CSV',flush=True)
        visitor=b.new_page(viewport={'width':360,'height':800})
        visitor.goto(gu)
        visitor.get_by_role('combobox').first.select_option('o1')
        visitor.get_by_text('在青禾书店签到时',exact=False).wait_for(state='visible')
        visitor.get_by_role('combobox').first.select_option('o4')
        visitor.get_by_text('在青禾书店签到时',exact=False).wait_for(state='hidden')
        attempt=visitor.locator('input[name=_echo_nonce]').input_value()
        visitor.get_by_role('textbox').fill('来自虚构访客的实录')
        visitor.get_by_role('button',name='提交反馈').click()
        visitor.get_by_role('heading',name='反馈已收到').wait_for()
        direct=t.c('dashboard',id=activity)
        assert sum(f['text']=='来自虚构访客的实录' for f in direct['feedback'])==1
        # Replay the very same normal form submission to simulate a dropped confirmation.
        response=visitor.request.post(gu,form={'p1':'o4','p5':'来自虚构访客的实录','_echo_nonce':attempt})
        assert response.ok
        assert len(t.c('dashboard',id=activity)['feedback'])==len(direct['feedback'])
        denied=visitor.request.post(gu,form={'p1':'o4','p5':'更改后的答案','_echo_nonce':attempt})
        assert denied.status==400
        assert visitor.goto(f'http://127.0.0.1:{other_port}/api/v1/dashboard').status==404
        pilot_staff.act(t.s,staff,'guest_revoke',dict(run_id=ra,grant_id=guest['grant_id']),key,clean,Reject)
        assert visitor.goto(gu).status==404
        print('06 browser: four-type visitor surface, conditional branch, real answer, safe retry and revocation',flush=True)
        b.close()
    asyncio.run(check_mcp(port,scope_token,rid))
    t.c('kb_stop','reviewer',rule_id=rid,version=1,state='paused')
    asyncio.run(check_mcp(port,scope_token,None))
    print('07 native SDK: stdio initialize, one read-only tool, valid current rule, paused rule absent',flush=True)
finally:
    for p in children:
        if p.poll() is None:p.terminate()
        p.wait(timeout=12)
    t.doCleanups()
