'use strict';
let auth='', active=null, mode='editor';
const app=document.getElementById('app');
const el=(tag,txt,attrs={})=>{const n=document.createElement(tag);if(txt!=null)n.textContent=txt;for(const [k,v] of Object.entries(attrs))n.setAttribute(k,v);return n;};
const add=(p,...children)=>{p.append(...children);return p;};
const msg=el('div','',{class:'msg',role:'status','aria-live':'polite'});
const title=(p,h,sub)=>add(p,el('h2',h),...(sub?[el('p',sub,{class:'hint'})]:[]));
const field=(p,h,tag='input',value='',placeholder='')=>{const x=el(tag,null,{placeholder});x.value=value;add(p,add(el('label',h),x));return x;};
const button=(p,name,job,kind='')=>{const b=el('button',name,{type:'button',class:kind});b.onclick=async()=>{b.disabled=true;msg.textContent='';try{await job();}catch(e){msg.className='msg';msg.textContent=e.message;}finally{b.disabled=false;}};return add(p,b);};
const tell=(s)=>{msg.className='msg ok';msg.textContent=s;};
const api=async(op,data={},isPublic=false)=>{const headers={'Content-Type':'application/json'};if(!isPublic)headers.Authorization='Bearer '+auth;const res=await fetch((isPublic?'/forms/':'/api/v1/')+op,{method:'POST',headers,body:JSON.stringify(data)});const r=await res.json();if(!res.ok)throw Error(r.error||'请求失败');return r;};
const choose=(p,name,items,def='')=>{const n=field(p,name,'select');for(const [v,t] of items)add(n,el('option',t,{value:v}));n.value=def||items[0]?.[0]||'';return n;};
const stateMap={candidate:'候选 · 不可检索',submitted:'待审核',approved:'已审核 · 未发布',published:'已发布',withdrawn:'已撤回',rejected:'已驳回',invalidated:'锚点变更 · 已失效',draft:'局部草案',applied:'本场已应用'};
const itemBadge=(p,state)=>add(p,badge(stateMap[state]||state,qkind(state)));
const encode=(s)=>encodeURIComponent(s);

const ns='http://www.w3.org/2000/svg';
const icons={echo:'M3 10a6 6 0 0 1 6-6h5a6 6 0 0 1 0 12h-2l-4 3v-3H8a5 5 0 0 1-5-5z M9 10h5 m-3 3h3',grid:'M3 4h7v7H3zM14 4h7v7h-7zM3 15h7v6H3zM14 15h7v6h-7z',file:'M7 3h8l4 4v14H5V3z M13 3v6h6 M8 13h8 M8 17h6',inbox:'M4 5h16l2 10v5H2v-5z M2 15h6l2 2h4l2-2h6',book:'M4 5h5l3 2 3-2h5v14h-5l-3 2-3-2H4z M12 7v14',moon:'M21 13a9 9 0 0 1-10-10 9 9 0 1 0 10 10z',sun:'M12 7a5 5 0 1 0 0 10 5 5 0 0 0 0-10z M12 2v2 M12 20v2 M2 12h2 M20 12h2 M5 5l2 2 M17 17l2 2 M5 19l2-2 M17 7l2-2',arrow:'m9 6 6 6-6 6',link:'M10 13a4 4 0 0 0 6 0l3-3a4 4 0 0 0-6-6l-2 2 M14 11a4 4 0 0 0-6 0l-3 3a4 4 0 0 0 6 6l2-2'};
const ico=(name)=>{const svg=document.createElementNS(ns,'svg');svg.setAttribute('viewBox','0 0 24 24');svg.setAttribute('aria-hidden','true');
  const path=document.createElementNS(ns,'path');path.setAttribute('d',icons[name]);path.setAttribute('fill','none');path.setAttribute('stroke','currentColor');
  path.setAttribute('stroke-width','1.7');path.setAttribute('stroke-linecap','round');path.setAttribute('stroke-linejoin','round');svg.append(path);return svg;};
const badge=(text,kind='muted')=>el('span',text,{class:'tag','data-kind':kind});
function workbench(current='login') {
  const body=document.body;body.classList.add('workbench');
  let theme;
  try{theme=localStorage.getItem('echo-workbench-theme');}catch{}
  body.dataset.theme=theme==='light'?'light':'dark';
  body.classList.toggle('session',current!=='login');
  const top=document.getElementById('app-top'),rail=document.getElementById('workspace-rail');
  top.hidden=false;top.replaceChildren();
  const topRight=el('div',null,{class:'top-right'});
  add(top,add(el('span',null,{class:'brand-mark'}),ico('echo')),el('strong','回声复盘'),
    el('span','与 Plannotator 联动',{class:'brand-caption'}),topRight);
  if(current!=='login')add(topRight,badge(mode==='editor'?'活动负责人':'知识审核员'));
  const sw=el('button',null,{class:'theme-control',type:'button'});
  function refresh(){
    const dark=body.dataset.theme==='dark';
    sw.replaceChildren(ico(dark?'sun':'moon'),el('span',dark?'浅色':'深色'));
    sw.setAttribute('aria-label',dark?'切换到浅色主题':'切换到深色主题');
  }
  refresh();
  sw.onclick=()=>{body.dataset.theme=body.dataset.theme==='light'?'dark':'light';try{localStorage.setItem('echo-workbench-theme',body.dataset.theme);}catch{}refresh();};
  add(topRight,sw);
  rail.hidden=current==='login';rail.replaceChildren();
  if(!rail.hidden){
    const nav=el('nav',null,{'aria-label':'工作台导航',class:'nav-items'});
    add(rail,el('span','工作区',{class:'rail-label'}),nav);
    for(const [id,t,icon,run] of [['plans','方案与问卷','file',plans],['runs','场次执行','grid',()=>runs()],['activities','活动与反馈','inbox',home],['kb','知识库','book',knowledge]]){
      button(nav,t,run,'rail-btn');
      const b=nav.lastChild;b.prepend(ico(icon));
      if(current===id)b.setAttribute('aria-current','page');
    }
    add(rail,add(el('div',null,{class:'rail-bottom'}),el('div','本地工作台 · 0.7'),el('span','回声复盘')));
  }
}
function rowLink(parent,name,label,meta,kind,run,icon='file'){
  button(parent,'',run,'entry-btn');
  const b=parent.lastChild;b.setAttribute('aria-label',label);
  add(b,ico(icon),el('span',name,{class:'entry-label'}),badge(meta,kind),add(el('span',null,{class:'entry-arrow'}),ico('arrow')));
}
const qkind=(state)=>({candidate:'muted',submitted:'wait',approved:'wait',published:'good',withdrawn:'muted',rejected:'wait',draft:'muted',applied:'good',invalidated:'wait',awaiting_plan_review:'wait',queued:'muted',draft_ready:'wait'}[state]||'muted');
async function knowledge(){
  workbench('kb');app.replaceChildren();
  const hero=add(app,el('section',null,{class:'hero'})).lastChild;
  add(hero,el('span','经验沉淀',{class:'eyebrow'}),el('h1','知识库'),el('p','仅显示已经审核并发布、仍可复用的经验规则。'),msg);
  await governedKnowledge(app);
}


async function fill(){
  document.body.classList.add('survey-page');
  const token=new URLSearchParams(location.hash.slice(1)).get('t')||'';
  const form=el('form',null,{class:'survey-form'});
  const announce=el('p','',{class:'survey-status',role:'status','aria-live':'polite'});
  app.append(form);
  try {
    const d=await api('read',{token},true);
    const intro=el('div',null,{class:'survey-intro'});
    add(intro,el('span',d.role==='executor'?'执行者反馈':'参与者反馈',{class:'survey-kicker'}),
      el('h1',d.title),el('p','请按你实际看到或经历的情况回答。无需填写姓名或联系方式。'));
    add(form,intro);
    const fieldsets=new Map();
    const numbers=new Map();
    const sync=()=>{
      const picked=(key)=>[...form.querySelectorAll('input[type=radio]:checked')].find(x=>x.name===key)?.value;
      const status=picked('status');
      let i=0;
      for(const q of d.questions){
        const group=fieldsets.get(q.id);
        const hide=Boolean(q.when && (Array.isArray(q.when)?!q.when.includes(status):!q.when.options.includes(picked(q.when.question))));
        if(hide){group.querySelectorAll('input,textarea').forEach(x=>{if(x.type==='radio'||x.type==='checkbox')x.checked=false;else x.value='';});}
        group.hidden=hide;group.disabled=hide;
        if(hide){group.querySelectorAll('input[type=checkbox]').forEach(x=>{x.checked=false;});}
        else numbers.get(q.id).textContent=(++i)+'. ';
      }
    };
    for(const q of d.questions){
      const group=el('fieldset',null,{class:'survey-question'});
      const num=el('span','',{class:'survey-num','aria-hidden':'true'});
      const badge=el('span',q.required?'必答':'选填',{class:'survey-optional'});
      add(group,add(el('legend'),num,el('span',q.text),badge));
      fieldsets.set(q.id,group);numbers.set(q.id,num);
      if(q.type==='text'){
        const note=el('textarea',null,{name:q.id,maxlength:'1200','aria-label':q.id==='note'?'补充说明':q.text,placeholder:q.required?'请填写实际情况':'可留空'});
        if(q.required)note.required=true;
        add(group,note);
      } else if(q.type==='number'){
        const input=el('input',null,{type:'text',inputmode:'decimal',name:q.id,pattern:'[0-9]{1,8}([.][0-9]{1,3})?','aria-label':q.text,placeholder:'未知可留空，不要填 0'});
        if(q.required)input.required=true;
        add(group,input);
      } else {
        if(q.type==='multiple')add(group,el('p','可选多项，也可跳过。',{class:'survey-help'}));
        for(const [code,label] of q.options){
          const input=el('input',null,{type:q.type==='multiple'?'checkbox':'radio',name:q.id,value:code});
          if(q.required&&q.type==='single')input.required=true;
          if(q.type==='single')input.addEventListener('change',sync);
          add(group,add(el('label',null,{class:'survey-option'}),input,el('span',label)));
        }
      }
      add(form,group);
    }
    const send=el('button','提交问卷',{type:'submit',class:'survey-submit'});
    add(form,add(el('div',null,{class:'survey-actions'}),announce,send));
    sync();
    const nonce=crypto.randomUUID();
    form.addEventListener('submit',async e=>{
      e.preventDefault();
      send.disabled=true;send.textContent='提交中…';announce.textContent='';
      const data=new FormData(form);
      const answers=d.survey_version==='qa-1'
        ?{status:data.get('status'),reasons:data.getAll('reasons'),note:data.get('note')||''}
        :Object.fromEntries(d.questions.filter(q=>data.has(q.id)).map(q=>[q.id,q.type==='multiple'?data.getAll(q.id):data.get(q.id)]));
      try{
        await api('submit',{token,survey_version:d.survey_version,answers,nonce},true);
        const h=el('h1','反馈已收到',{tabindex:'-1'});
        form.replaceWith(add(el('div',null,{class:'survey-complete'}),h,el('p','谢谢，你现在可以关闭此页面。')));
        h.focus();
      }catch(error){
        announce.textContent=error.message==='Failed to fetch'?'暂时无法提交。内容仍在，检查连接后可重试。':error.message;
      }finally{send.disabled=false;send.textContent='提交问卷';}
    });
  }catch(error){
    form.replaceWith(add(el('div',null,{class:'survey-complete'}),el('h1','无法打开问卷'),el('p',error.message)));
  }
}
function login(){
  workbench();
  const b=add(app,el('section',null,{class:'form'})).lastChild;
  add(b,el('span','PLANNOTATOR 联动工作台',{class:'eyebrow'}));
  title(b,'打开本地工作台','活动负责人和审核员使用不同密钥。密钥由启动命令在终端中显示。');
  const role=choose(b,'工作身份',[['editor','活动负责人'],['reviewer','知识审核员']]);
  const t=field(b,'本地访问密钥');t.type='password';add(b,msg);
  button(b,'进入工作台',async()=>{auth=t.value.trim();mode=role.value;await home();});
  const enter=b.lastChild;t.addEventListener('keydown',e=>{if(e.key==='Enter'&&!enter.disabled)enter.click();});
}
async function home(){
  const d=await api('dashboard');
  workbench('activities');app.replaceChildren();const hero=add(app,el('section',null,{class:'hero'})).lastChild;
  add(hero,el('span','复盘工作区',{class:'eyebrow'}),el('h1','活动与复盘'),el('p','从已批准的计划发起问卷，再把实际反馈锚定回对应节点。'),msg);
  button(hero,'从已审批方案起草问卷',plans);
  button(hero,'切换身份',async()=>{auth='';app.replaceChildren();login();},'secondary');
  if(mode==='editor'){
    const b=add(app,el('section')).lastChild;title(b,'手动模板（不调用 Agent）','登记后锁定方案节点并开启两份本地反馈表。节点名称会对填写者显示，请勿填内部细节。');
    const t=field(b,'活动标题');const nodes=field(b,'方案节点（每行：名称 | 内部计划）','textarea','','入场核销 | 将签到中位等待控制在5分钟内');
    const focus=field(b,'问卷关注的节点（选填，默认首行）','input','','填写上方一个节点的名称');
    button(b,'冻结方案并创建链接',async()=>{const out=await api('activity',{title:t.value,focus:focus.value.trim(),nodes:nodes.value.split('\n').filter(x=>x.trim()).map(l=>{const [id,...r]=l.split('|');return{id:id.trim(),text:r.join('|').trim()};})});await activity(out.id);tell('活动已建立。');});
  }
  const dates=add(app,el('section')).lastChild;title(dates,'活动列表');
  if(!d.items.length)add(dates,el('p','还没有活动。问卷批准后，会出现在这里。',{class:'hint empty-row'}));
  else {const rows=add(dates,el('div',null,{class:'entry-rows'})).lastChild;
    for(const a of d.items)rowLink(rows,a.title,a.title,a.open?'正在回收':'已停止回收',a.open?'good':'muted',()=>activity(a.id),'inbox');}
  searchBox(app);
}
function searchBox(parent){
  const s=add(parent,el('section')).lastChild;title(s,'知识库 · 仅正式规则','仅此处的旧版规则检索。已纳入项目治理的规则，请通过经验引用卡或项目只读 MCP 查阅。');
  const scope=field(s,'精确适用范围','input','','例如：会员夜'),q=field(s,'可选关键词');
  const hits=el('div');
  button(s,'检索已发布规则',async()=>{const r=await api('search',{scope:scope.value,q:q.value});hits.replaceChildren();if(!r.items.length)add(hits,el('p','没有符合条件的正式规则。'));for(const x of r.items)add(hits,el('h3',x.trigger_text),el('p',x.action),el('p','验证：'+x.metric),el('p','不适用：'+x.counterexample));});
  add(s,hits);
}
async function activity(id,pages=[],focusFeedback=false){
  const d=await api('dashboard',{id,feedback_cursor:pages.at(-1)??null,feedback_limit:50});active=id;workbench('activities');app.replaceChildren();
  const hero=add(app,el('section',null,{class:'hero'})).lastChild;
  add(hero,el('span','活动与反馈',{class:'eyebrow'}),el('h1',d.title),badge(d.open?'正在回收':'已停止回收',d.open?'good':'muted'),el('p','方案已冻结'),msg);
  button(hero,'返回活动列表',home,'secondary');
  if(mode==='editor'&&d.open)button(hero,'关闭回收',async()=>{await api('close',{id});await activity(id);tell('两份问卷均已关闭。');},'secondary');
  const l=add(app,el('section')).lastChild;title(l,'两份问卷','此版只在同一台电脑本地演示，不是公网链接。');
  if(d.links[0]&&d.links[0].survey_version==='qa-1')add(l,el('p','当前问卷关注：'+d.links[0].focus+'（冻结时确定）',{class:'hint'}));
  const cards=add(l,el('div',null,{class:'grid'})).lastChild;
  for(const x of d.links)add(cards,add(el('a',null,{class:'link-card',href:'/fill#t='+encode(x.token),target:'_blank',rel:'noopener noreferrer'}),ico('link'),el('span',x.role==='executor'?'打开执行者问卷':'打开参与者问卷')));
  const notes=add(app,el('section')).lastChild;title(notes,'反馈与节点锚定','原话不会被改写。填写者选择或文字匹配只建议节点，确认后才成为补丁或规则证据。');
  notes.tabIndex=-1;
  add(notes,el('p','第 '+(pages.length+1)+' 页 · 本页 '+d.feedback.length+' 条 · 共 '+d.feedback_total+' 条',{class:'hint'}));
  const pager=add(notes,el('div',null,{class:'row'})).lastChild;
  if(pages.length)button(pager,'上一页反馈',()=>activity(id,pages.slice(0,-1),true),'secondary');
  if(d.feedback_next_cursor!==null)button(pager,'下一页反馈',()=>activity(id,[...pages,d.feedback_next_cursor],true),'secondary');
  const refreshFeedback=async()=>{const y=window.scrollY;await activity(id,pages);window.scrollTo(0,y);};
  if(focusFeedback)notes.focus();
  if(!d.feedback.length)add(notes,el('p','还没有反馈。',{class:'hint'}));
  for(const b of d.feedback){
    const card=add(notes,el('div',null,{class:'divider'})).lastChild;
    const history=d.anchors.filter(x=>x.feedback===b.id);const last=history[0];
    add(card,el('span',b.role==='executor'?'执行者':'参与者',{class:'tag'}));
    for(const [,question,answers] of b.question_answers||[])add(card,el('p',question),el('p','答：'+answers.join('、'),{class:'hint'}));
    if(b.text.length)add(card,el('blockquote',b.text));
    add(card,el('p',last?'已锚定：'+last.node+' · 第 '+last.rev+' 版':'未锚定 · '+(b.suggested_nodes.join('、')||'没有候选')));
    if(history.length){const details=add(card,add(el('details'),el('summary','锚定历史'),...history.map(a=>el('p','第 '+a.rev+' 版 · '+a.node+' · '+a.id)))).lastChild;if(b.anchor_history_truncated)add(details,el('p','此处只显示最近 20 版。',{class:'hint'}));}
    const preferred=last?.node||b.suggested_nodes[0]||'';
    const node=choose(card,'确认对应方案节点',[['','请选择节点'],...d.nodes.map(n=>[n.id,n.id])],preferred);
    button(card,last?'保存新锚点':'确认锚点',async()=>{await api('anchor',{feedback:b.id,node:node.value,rev:last?.rev||0});await refreshFeedback();tell('锚点已确认，历史已保留。');});
    if(last){
      const ready=d.notes.find(x=>x.anchor===last.id);
      if(ready)add(card,el('p','可供 Agent 使用的摘要：'+ready.summary,{class:'hint'}));
      else {
        const kind=choose(card,'证据类别',[['report','反馈陈述'],['record','负责人核过的现场记录']]);
        const note=field(card,'脱敏摘要','textarea','','去掉姓名和联系方式；没有现场记录不要选「现场记录」');
        button(card,'确认可供 Agent 使用',async()=>{await api('summarize',{anchor:last.id,kind:kind.value,summary:note.value});await refreshFeedback();tell('只会向 Agent 提供这个摘要，不会提供原话。');},'secondary');
      }
    }
    if(last&&mode==='editor'){
      const p=field(card,'本场补丁草案','textarea','','拟替换本场执行项的内容，不进入知识库');
      button(card,'保存局部补丁',async()=>{await api('patch',{anchor:last.id,text:p.value});await refreshFeedback();tell('已保存本场草案。');},'secondary');
    }
  }
  const grid=add(app,el('div',null,{class:'grid'})).lastChild;
  const a=add(grid,el('section')).lastChild;title(a,'Plan Patch · 本场','只覆盖本场冻结方案的展示，不改原方案。');
  for(const n of d.nodes){add(a,el('h3',n.id),el('p','原方案：'+n.text));if(n.local_overlay)add(a,el('blockquote','本场执行补丁：'+n.local_overlay));}
  for(const p of d.patches){const x=add(a,el('div',null,{class:'divider'})).lastChild;itemBadge(x,p.state);add(x,el('p',p.node+'：'+p.text));if(mode==='editor'&&p.state==='draft')button(x,'仅应用到本场',async()=>{await api('apply_patch',{id:p.id});await activity(id);tell('本场补丁已应用，未写入知识库。');});}
  const r=add(grid,el('section')).lastChild;title(r,'KB Rule · 跨场准入','规则从独立草案开始。正式发布至少需要两场证据和审核密钥。');
  if(mode==='editor'){
    const z=add(r,add(el('details'),el('summary','起草独立候选'))).lastChild;
    const sc=field(z,'精确适用范围'),tr=field(z,'触发条件'),ac=field(z,'建议行动'),me=field(z,'验证指标'),ce=field(z,'反例／不适用条件');
    const e=field(z,'已确认锚点 ID（每行一个）','textarea');
    button(z,'登记候选',async()=>{await api('rule',{scope:sc.value,trigger:tr.value,action:ac.value,metric:me.value,counterexample:ce.value,evidence:e.value.split('\n').map(x=>x.trim()).filter(Boolean)});await activity(id);tell('只登记了候选，不能在知识库检索。');});
  }
  for(const rr of d.rules) {
    const x=add(r,el('div',null,{class:'divider'})).lastChild;itemBadge(x,rr.state);add(x,el('h3',rr.trigger_text),el('p',rr.action),el('p','范围：'+rr.scope+' · 证据场次：'+rr.evidence_activities),el('p','指标：'+rr.metric),el('p','反例：'+rr.counterexample));
    if(rr.rejection)add(x,el('p','驳回理由：'+rr.rejection));
    for(const e of rr.sources||[])button(x,e.title+' / '+e.node+(e.current?'':'（旧锚点）'),()=>activity(e.activity),'secondary');
    if(mode==='reviewer'&&rr.state==='submitted'){
      const why=field(x,'可填写驳回理由');
      button(x,'驳回候选',async()=>{await api('reject_rule',{id:rr.id,reason:why.value});await activity(id);tell('候选已驳回，不会进入知识库。');},'secondary');
    }
    const next=mode==='editor'?{candidate:['送审','submit_rule']}:{submitted:['审核通过','review_rule'],approved:['正式发布','publish_rule'],published:['撤回发布','withdraw_rule']};
    if(next[rr.state]){const [name,op]=next[rr.state];button(x,name,async()=>{await api(op,{id:rr.id});await activity(id);tell(name+'完成。');});}
  }
  searchBox(app);
}

const planStates={awaiting_plan_review:'待审批方案',queued:'已审批 · 等待 Agent 起草',draft_ready:'问卷待人工审批',published:'问卷已发布'};
async function plans(){
  const result=await api('plan_overview');
  const bridge=await api('bridge_status');
  workbench('plans');app.replaceChildren();
  const b=add(app,el('section',null,{class:'hero'})).lastChild;
  add(b,el('span','方案与问卷',{class:'eyebrow'}),el('h1','从完整方案起草问卷'),el('p','先审批方案，Agent 再起草；问卷通过第二次审批后才创建填写链接。'),msg);
  const status=add(b,el('div',null,{class:'status-box'})).lastChild;
  add(status,badge(bridge.active?'Plannotator 联动已开启':'Plannotator 联动未开启',bridge.active?'good':'muted'),el('span',bridge.active?'  只接收新批准的版本':'  用联动启动方式连接本地目录',{class:'hint'}));
  if(bridge.counts.length){const labels={sent:'已送起草队列',pending:'待重试',pending_note:'待重试（附注）',blocked:'被校验拦截'};add(status,el('p',bridge.counts.map(x=>(labels[x.state]||x.state)+' '+x.count).join(' · '),{class:'hint'}));}
  button(b,'返回工作台',home,'secondary');
  button(b,'刷新状态',plans,'secondary');
  if(mode==='editor'){
    const s=add(app,el('section')).lastChild;
    title(s,'提交方案审批','整篇粘贴。原文随版本冻结，Agent 不会替你填待定经营数据。');
    const name=field(s,'方案标题');
    const source=field(s,'完整方案','textarea');source.rows=12;
    button(s,'保存完整方案并送审',async()=>{
      const p=await api('import_plan',{title:name.value,source:source.value});await planDetail(p.id);
    });
  }
  const l=add(app,el('section')).lastChild;
  title(l,'方案列表');
  if(!result.items.length)add(l,el('p','还没有方案。可在 Plannotator 批准一份方案，或在此手动提交。',{class:'hint empty-row'}));
  else {const list=add(l,el('div',null,{class:'entry-rows'})).lastChild;
    for(const p of result.items){const state=p.note_pending?'Plannotator 附注待确认':planStates[p.state];rowLink(list,p.title,p.title+' · '+state,state,qkind(p.state),()=>planDetail(p.id));}}
}
async function planDetail(id){
  const d=await api('plan_overview',{id});
  const stamp={id,digest:d.digest};
  workbench('plans');app.replaceChildren();
  const s=add(app,el('section',null,{class:'hero'})).lastChild;
  add(s,el('span','方案与问卷 / 审核详情',{class:'eyebrow'}),el('h1',d.title),add(el('div',null,{class:'row'}),badge(d.note_pending?'Plannotator 附注待确认':planStates[d.state],qkind(d.state)),el('small','方案版本 '+d.digest.slice(0,12))),msg);
  button(s,'返回方案列表',plans,'secondary');
  button(s,'刷新方案',()=>planDetail(id),'secondary');
  if(mode==='editor'&&d.state!=='awaiting_plan_review')button(s,'以此获批版本准备场次',()=>runs(d.id),'secondary');
  if(mode==='reviewer'&&d.state==='draft_ready')button(s,'前往问卷审批',async()=>{
    const panel=document.getElementById('questionnaire-review');panel?.scrollIntoView({block:'start'});panel?.focus({preventScroll:true});
  });
  if(d.plannotator)add(s,add(el('div',null,{class:'status-box'}),badge('Plannotator','good'),el('p',d.note_pending?'已在 Plannotator 批准；起草前须确认附注约束。':'已在 Plannotator 批准，无需重复审批方案。',{class:'hint'})));
  if(d.activity)button(s,'打开正式问卷与反馈',()=>activity(d.activity));
  const src=add(app,add(el('details'),el('summary','查看批准版本原文'),el('blockquote',d.source))).lastChild;
  if(d.note_pending){
    const note=add(app,el('section')).lastChild;
    title(note,'确认 Plannotator 批准附注','请回 Plannotator 查看附注，只填写允许提供给起草 Agent 的脱敏约束，不要粘贴附注原文。确认前不会启动起草。');
    if(mode==='reviewer'){
      const summary=field(note,'脱敏约束摘要','textarea');
      const decide=async(no_constraints)=>{await api('confirm_plannotator_notes',{...stamp,summary:no_constraints?'':summary.value,no_constraints});await planDetail(id);tell('附注已确认，等待 Agent 起草。');};
      button(note,'确认约束并起草',()=>decide(false));
      button(note,'明确无额外约束',async()=>{if(window.confirm('请确认已查看 Plannotator 原始附注，且没有需要转交的额外约束。'))await decide(true);},'secondary');
    }
  }else if(d.state==='awaiting_plan_review'){
    src.open=true;
    if(mode==='reviewer')button(s,'批准方案，交给 Agent',async()=>{await api('approve_plan',stamp);await planDetail(id);tell('方案已批准，等待已配置的 Agent 取走任务。');});
  }
  if(d.state==='queued')add(s,el('p','本地 Agent worker 开启后会领取这份已审批方案。没有配置模型时，任务会留在这里，不会自动发问卷。',{class:'hint'}));
  if(d.state==='queued'&&d.agent_retry)add(s,el('p','起草失败 '+d.agent_retry.attempts+' 次；下次可重试：'+new Date(d.agent_retry.retry_at*1000).toLocaleString('zh-CN'),{class:'hint'}));
  if(d.feedback)add(s,el('p','上次退回意见：'+d.feedback,{class:'hint'}));
  if(d.draft){
    const body=add(app,el('section')).lastChild;title(body,'问题、原文与核对证据','原文和证据要求只在审核台显示；填写者不会看到内部记录说明。');
    const pending=d.draft.pending;
    if(pending.length)add(body,add(el('div',null,{class:'pending-box'}),el('h3','待确认，不写成已发生'),...pending.map(x=>el('p',x.text+'（原文：「'+x.quote+'」）'))));
    const nodes=Object.fromEntries(d.draft.nodes.map(n=>[n.id,n.label]));
    for(const [role,questions] of Object.entries(d.draft.surveys)){
      add(body,el('h3',role==='participant'?'参与者问卷':'执行者问卷',{class:'lane-headers'}));
      for(const q of questions){
        const card=add(body,el('div',null,{class:'divider'})).lastChild;
        add(card,el('strong',q.text+(q.required?'（必答）':'')),el('p','问谁：'+q.who+' · 节点：'+nodes[q.node],{class:'hint'}));
        if(q.options)add(card,el('p',q.options.map(x=>x[1]).join(' / ')));
        if(q.when){
          const prior=questions.find(p=>p.id===q.when.question);
          add(card,el('p','仅当「'+prior.text+'」选择「'+prior.options.filter(x=>q.when.options.includes(x[0])).map(x=>x[1]).join(' / ')+'」时显示',{class:'hint'}));
        }
        add(card,el('p','核对证据：'+q.evidence),el('blockquote',q.quote));
      }
    }
    if(mode==='reviewer'&&d.state==='draft_ready'){
      const review=add(app,el('section',null,{id:'questionnaire-review',tabindex:'-1'})).lastChild;title(review,'审批问卷','批准后生成链接，不会替你向任何人发送。');
      const reason=field(review,'退回意见（退回时填写）','textarea');
      button(review,'退回让 Agent 修改',async()=>{await api('return_survey',{...stamp,draft_id:d.draft.id,reason:reason.value});await planDetail(id);tell('已退回。');},'secondary');
      button(review,'批准问卷并生成链接',async()=>{await api('publish_survey',{...stamp,draft_id:d.draft.id});await planDetail(id);tell('问卷已发布到本地，链接可从这里打开。');});
    }
  }
  await showPlanKnowledge(app,d);
}


if(location.pathname==='/fill')fill();else login();

