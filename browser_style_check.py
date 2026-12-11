"""Chromium flow exercising the packaged Astra sample via the actual worker."""
import os, subprocess, sys, tempfile, time
from pathlib import Path
from urllib.request import urlopen
from playwright.sync_api import sync_playwright

PORT=18766
BASE=f'http://127.0.0.1:{PORT}'
KEYS={r:'test-'+r+'-only-0123456789' for r in ('editor','reviewer','agent')}
LABEL='书店与展厅 · 导览联动演示'

def login(p,role):
    p.goto(BASE)
    p.get_by_label('工作身份').select_option(role)
    p.get_by_label('本地访问密钥').fill(KEYS[role])
    p.get_by_role('button',name='进入工作台').click()
    p.get_by_role('button',name='从已审批方案起草问卷').click()

with tempfile.TemporaryDirectory() as tmp:
    env={**os.environ,**{'ECHO_'+k.upper()+'_KEY':v for k,v in KEYS.items()}}
    serv=subprocess.Popen([sys.executable,'echo.py','--db',str(Path(tmp)/'local.sqlite3'),'--port',str(PORT)],env=env,stdout=subprocess.DEVNULL)
    def demo_worker():
        subprocess.run([sys.executable,'agent_worker.py','--port',str(PORT),'--once','--demo'],env=env,check=True,timeout=20)
    try:
        for _ in range(60):
            try:urlopen(BASE,timeout=.3).close();break
            except OSError:time.sleep(.1)
        subprocess.run([sys.executable,'demo_import.py','--port',str(PORT)],env=env,check=True,timeout=10)
        demo_worker()
        with sync_playwright() as pw:
            b=pw.chromium.launch(executable_path=os.getenv('ECHO_CHROMIUM'),args=['--no-sandbox'])
            p=b.new_page()
            errs=[];p.on('pageerror',lambda e:errs.append(str(e)))
            login(p,'reviewer')
            p.get_by_role('button',name=LABEL+' · 待审批方案',exact=True).click()
            p.get_by_role('button',name='批准方案，交给 Agent').click()
            p.get_by_text('已审批 · 等待 Agent 起草',exact=True).wait_for()
            assert not p.get_by_role('button',name='打开正式问卷与反馈').count()
            demo_worker()
            p.get_by_role('button',name='刷新方案').click()
            p.get_by_text('问卷待人工审批',exact=True).wait_for()
            assert p.get_by_role('navigation',name='工作台导航').get_by_role('button',name='方案与问卷').get_attribute('aria-current')=='page'
            assert p.evaluate("document.body.dataset.theme")== 'dark'
            p.get_by_role('button',name='切换到浅色主题').click()
            assert p.evaluate("document.body.dataset.theme")== 'light'
            p.get_by_role('button',name='刷新方案').click()
            p.get_by_text('问卷待人工审批',exact=True).wait_for()
            assert p.evaluate("document.body.dataset.theme")== 'light'
            p.get_by_role('button',name='切换到深色主题').click()
            assert p.evaluate("document.body.dataset.theme")== 'dark'
            p.get_by_text('双方尚未确定是否统一延长活动时间，不预填时段',exact=False).wait_for()
            assert not p.get_by_role('button',name='打开正式问卷与反馈').count()
            if os.getenv('ECHO_DESKTOP_PNG'):
                p.screenshot(path=os.environ['ECHO_DESKTOP_PNG'],animations='disabled')
            p.get_by_role('button',name='批准问卷并生成链接').click()
            p.get_by_role('button',name='打开正式问卷与反馈').click()
            mobile=b.new_page(viewport={'width':360,'height':850},is_mobile=True,has_touch=True,device_scale_factor=1)
            href=p.get_by_role('link',name='打开参与者问卷').get_attribute('href')
            mobile.goto(BASE+href)
            assert not mobile.get_by_text('毛利',exact=False).count()
            r=mobile.get_by_role('radio',name='青禾书店 → 星桥展厅（当天）',exact=True)
            r.check()
            mobile.get_by_role('radio',name='收到了',exact=True).check()
            mobile.get_by_role('radio',name='到场但没出示',exact=True).check()
            both=mobile.get_by_role('radio',name='星桥展厅 → 青禾书店（次日）',exact=True)
            assert not mobile.get_by_role('radio',name='看到但没使用',exact=True).is_visible()
            both.check()
            assert not mobile.get_by_role('radio',name='收到了',exact=True).is_visible()
            mobile.get_by_role('radio',name='看到但没使用',exact=True).check()
            assert mobile.evaluate('document.documentElement.scrollWidth===window.innerWidth')
            assert mobile.evaluate("!document.body.classList.contains('workbench') && getComputedStyle(document.body).backgroundColor==='rgb(255, 255, 255)'")
            assert not mobile.get_by_role('navigation',name='工作台导航').is_visible()
            if os.getenv('ECHO_FORM_PNG'):mobile.screenshot(path=os.environ['ECHO_FORM_PNG'],full_page=True)
            mobile.get_by_role('button',name='提交问卷').click()
            mobile.get_by_role('heading',name='反馈已收到').wait_for()
            p.get_by_role('button',name='返回活动列表').click()
            p.get_by_role('button',name=LABEL,exact=True).click()
            p.get_by_text('答：看到但没使用',exact=True).wait_for()
            assert not p.get_by_text('答：收到了',exact=True).count()
            p.get_by_role('navigation',name='工作台导航').get_by_role('button',name='知识库',exact=True).click()
            p.get_by_role('heading',name='知识库',exact=True).wait_for()
            p.get_by_role('navigation',name='工作台导航').get_by_role('button',name='方案与问卷',exact=True).click()
            p.get_by_role('heading',name='从完整方案起草问卷',exact=True).wait_for()
            p.set_viewport_size({'width':320,'height':700})
            assert p.evaluate('document.documentElement.scrollWidth===window.innerWidth')
            assert not errs,errs
            b.close()
        print('Chromium 真浏览器 + worker：方案审批、生成草案、问卷审批、移动端互斥分支、后台答案节点，全通过。')
    finally:
        serv.terminate();serv.wait(timeout=5)

