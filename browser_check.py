"""Optional Chromium check: run with ECHO_CHROMIUM=/path/to/chromium."""
import os, subprocess, sys, tempfile, time, urllib.request
from pathlib import Path
from playwright.sync_api import sync_playwright

BASE='http://127.0.0.1:18765'
EDITOR='test-editor-only-0123456789'
REVIEWER='test-reviewer-only-0123456789'
AGENT='test-agent-only-0123456789'

def login(page, role, key):
    page.goto(BASE)
    page.get_by_label('工作身份').select_option(role)
    page.get_by_label('本地访问密钥').fill(key)
    page.get_by_role('button',name='进入工作台').click()
    page.get_by_role('heading',name='活动与复盘').wait_for()

def event(page, title, message, intake):
    page.get_by_label('活动标题').fill(title)
    page.get_by_label('方案节点',exact=False).fill('核销 | 内部指标目标五分钟\n领位 | 内部方案不可显示')
    page.get_by_role('button',name='冻结方案并创建链接').click()
    page.get_by_role('heading',name=title).wait_for()
    href=page.get_by_role('link',name='打开'+intake+'问卷').get_attribute('href')
    tab=page.context.new_page()
    tab.goto(BASE+href)
    assert '内部指标' not in tab.locator('body').inner_text()
    assert tab.evaluate('document.documentElement.scrollWidth===window.innerWidth')
    worked='按原计划完成' if intake=='执行者' else '顺利完成'
    note=tab.get_by_role('textbox',name='补充说明')
    if intake=='参与者':
        tab.get_by_role('radio',name='遇到问题，但最后完成了').check()
        tab.get_by_role('checkbox',name='等候时间长').check()
        note.fill(message)
        if os.environ.get('ECHO_DEMO_PNG'):
            tab.screenshot(path=os.environ['ECHO_DEMO_PNG'],full_page=True,scale='css',animations='disabled')
        # A network error must leave all answers available for retry.
        tab.route('**/forms/submit',lambda route: route.abort())
        tab.get_by_role('button',name='提交问卷').click()
        tab.get_by_text('内容仍在',exact=False).wait_for()
        assert tab.get_by_role('checkbox',name='等候时间长').is_checked()
        assert note.input_value()==message
        tab.unroute('**/forms/submit')
        tab.get_by_role('radio',name=worked).check()
        assert not tab.get_by_role('checkbox',name='等候时间长').is_visible()
    else:
        tab.get_by_role('radio',name=worked).check()
    note.fill(message)
    tab.get_by_role('button',name='提交问卷').click()
    tab.get_by_role('heading',name='反馈已收到').wait_for()
    tab.close()
    page.get_by_role('button',name='返回活动列表').click()
    page.get_by_role('button',name=title,exact=True).click()
    page.get_by_text(message,exact=True).wait_for()
    page.get_by_role('button',name='确认锚点').click()
    page.get_by_text('已锚定：核销',exact=False).wait_for()
    page.get_by_label('脱敏摘要').fill('负责人核对的示例去身份摘要')
    page.get_by_role('button',name='确认可供 Agent 使用').click()
    page.get_by_text('可供 Agent 使用的摘要',exact=False).wait_for()
    page.get_by_text('锚定历史',exact=True).click()
    return page.locator('details p').filter(has_text='第 1 版').first.inner_text().split(' · ')[-1]

with tempfile.TemporaryDirectory() as tmp:
    env=dict(os.environ,ECHO_EDITOR_KEY=EDITOR,ECHO_REVIEWER_KEY=REVIEWER,ECHO_AGENT_KEY=AGENT)
    server=subprocess.Popen([sys.executable,'echo.py','--db',str(Path(tmp)/'run.sqlite3'),'--port','18765'],env=env,stdout=subprocess.DEVNULL)
    try:
        for _ in range(50):
            try:
                urllib.request.urlopen(BASE,timeout=0.2).close()
                break
            except OSError: time.sleep(0.1)
        with sync_playwright() as pw:
            browser=pw.chromium.launch(executable_path=os.getenv('ECHO_CHROMIUM'),args=['--no-sandbox'])
            ctx=browser.new_context(viewport={'width':320,'height':844},is_mobile=True,has_touch=True,device_scale_factor=1)
            page=ctx.new_page()
            errors=[]
            page.on('pageerror',lambda e: errors.append(str(e)))
            login(page,'editor',EDITOR)
            a=event(page,'会员夜甲','第一场：核销等待约八分钟。','参与者')
            page.get_by_label('本场补丁草案').fill('本次在门口增设临时领位')
            page.get_by_role('button',name='保存局部补丁').click()
            page.get_by_role('button',name='仅应用到本场').click()
            page.get_by_text('本场执行补丁：本次在门口增设临时领位').wait_for()
            page.get_by_role('button',name='返回活动列表').click()
            b=event(page,'会员夜乙','第二场：实测队列等待过长。','执行者')
            page.get_by_text('起草独立候选',exact=True).click()
            for l,v in {'精确适用范围':'会员夜','触发条件':'集中到场','建议行动':'拆分签到与查座','验证指标':'等待少于五分钟','反例／不适用条件':'自由入场','已确认锚点 ID（每行一个）':a+'\n'+b}.items():
                page.get_by_label(l,exact=True).first.fill(v)
            page.get_by_role('button',name='登记候选').click()
            page.get_by_text('候选 · 不可检索',exact=True).wait_for()
            page.get_by_role('button',name='送审').click()
            page.get_by_text('待审核',exact=True).wait_for()
            review=browser.new_page()
            login(review,'reviewer',REVIEWER)
            review.get_by_role('button',name='会员夜乙',exact=True).click()
            review.get_by_role('button',name='审核通过').click()
            review.get_by_role('button',name='正式发布').click()
            review.get_by_text('已发布',exact=True).wait_for()
            def search(q=''):
                res=ctx.request.post(BASE+'/api/v1/search',headers={'Authorization':'Bearer '+AGENT},data={'scope':'会员夜','q':q})
                assert res.ok,res.text()
                return res.json()['items']
            assert len(search())==1
            assert not search('临时领位')
            assert not search('核销等待约八分钟')
            assert ctx.request.post(BASE+'/api/v1/dashboard',headers={'Authorization':'Bearer '+AGENT},data={}).status==400
            review.get_by_role('button',name='撤回发布').click()
            review.get_by_text('已撤回',exact=True).wait_for()
            assert not search()
            assert not errors,errors
            browser.close()
            print('Chromium 移动视口与审核端：分角色作答 → 人工锚定 → 本场补丁 → 跨场送审 → 发布检索 → 撤回，全部通过。')
    finally:
        server.terminate()
        server.wait(timeout=5)

