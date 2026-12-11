"""Chromium regression for feedback pagination and staying on page after confirmation."""
import json,os,subprocess,sys,tempfile,time,urllib.request
from pathlib import Path
from playwright.sync_api import sync_playwright
BASE='http://127.0.0.1:18771'
EDITOR='browser-reliability-editor'
REVIEWER='browser-reliability-reviewer'
def post(path,payload,key=None):
    h={'Content-Type':'application/json'}
    if key:h['Authorization']='Bearer '+key
    r=urllib.request.Request(BASE+path,data=json.dumps(payload).encode(),headers=h)
    with urllib.request.urlopen(r,timeout=5) as response:return json.load(response)
with tempfile.TemporaryDirectory() as td:
    env=dict(os.environ,ECHO_EDITOR_KEY=EDITOR,ECHO_REVIEWER_KEY=REVIEWER)
    p=subprocess.Popen([sys.executable,'echo.py','--db',str(Path(td)/'app.sqlite3'),'--port','18771'],env=env,stdout=subprocess.DEVNULL)
    try:
        for _ in range(60):
            try:
                urllib.request.urlopen(BASE,timeout=.3).close()
                break
            except OSError:time.sleep(.1)
        a=post('/api/v1/activity',{'title':'反馈分页测试','nodes':[{'id':'签到','text':'填写签到信息'}]},EDITOR)
        for i in range(51):
            post('/forms/submit',{'token':a['token'],'survey_version':'qa-1','answers':{'status':'smooth','reasons':[],'note':f'现场记录 {i:02d}'}},None)
        with sync_playwright() as pw:
            b=pw.chromium.launch(executable_path=os.environ.get('ECHO_CHROMIUM'),args=['--no-sandbox'])
            page=b.new_page()
            page.goto(BASE)
            page.get_by_label('工作身份').select_option('reviewer')
            page.get_by_label('本地访问密钥').fill(REVIEWER)
            page.get_by_role('button',name='进入工作台').click()
            page.get_by_role('button',name='反馈分页测试',exact=True).click()
            page.get_by_text('第 1 页 · 本页 50 条 · 共 51 条',exact=True).wait_for()
            assert not page.get_by_text('现场记录 00',exact=True).count()
            page.get_by_role('button',name='下一页反馈').click()
            page.get_by_text('现场记录 00',exact=True).wait_for()
            page.get_by_role('button',name='确认锚点',exact=True).click()
            page.get_by_text('第 2 页 · 本页 1 条 · 共 51 条',exact=True).wait_for()
            page.get_by_text('已锚定：签到',exact=False).wait_for()
            page.get_by_role('button',name='上一页反馈').click()
            page.get_by_text('现场记录 50',exact=True).wait_for()
            page.get_by_text('第 1 页 · 本页 50 条 · 共 51 条',exact=True).wait_for()
            b.close()
        print('Chromium: 51 条反馈可翻页，确认第二页锚点后仍留在原页。')
    finally:
        p.terminate();p.wait(8)
