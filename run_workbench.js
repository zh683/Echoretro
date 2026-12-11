'use strict';
// The workbench uses the same role keys and design tokens as the existing local UI.
const runStates={draft:'准备中',active:'执行中',closed:'已结案'};
const taskStates={pending:'待执行',in_progress:'进行中',blocked:'受阻',completed:'已完成',not_done:'未完成已确认'};
const proofStates={pending:'待核对',verified:'已核对',rejected:'未采信'};
async function runs(prefill=null){
  const r=await api('run_list');
  const eligible=mode==='editor'?(await api('run_eligible')).items:[];
  workbench('runs');app.replaceChildren();
  const h=add(app,el('section',null,{class:'hero'})).lastChild;
  add(h,el('span','活动运营',{class:'eyebrow'}),el('h1','场次执行'),el('p','从获批版本准备场次。任务、现场记录和反馈按场次隔离。'),msg);
  if(mode==='editor'){
    const b=add(app,el('section')).lastChild;title(b,'准备新场次','创建不等于开场，不会外发任何任务。');
    if(eligible.length){
      const byId=new Map(eligible.map(p=>[p.id,p]));
      const plan=choose(b,'获批方案版本',eligible.map(p=>[p.id,p.title+' · '+p.digest.slice(0,12)]),prefill);
      const name=field(b,'场次名称','input','','例如：周六体验场');
      const project=field(b,'项目','input','local');
      const start_key=crypto.randomUUID();
      button(b,'创建准备场次',async()=>{
        const p=byId.get(plan.value);if(!p)throw Error('请选择获批版本');
        const a=await api('run_create',{project:project.value,plan_id:p.id,digest:p.digest,title:name.value,start_key});
        await runDetail(a.run_id);tell('已建立准备场次，尚未开场。');
      });
    }else add(b,el('p','暂无可用获批方案。',{class:'hint'}));
  }
  const list=add(app,el('section')).lastChild;title(list,'场次列表');
  for(const a of r.items)rowLink(list,a.title,a.title+' · '+runStates[a.state],runStates[a.state],a.state==='active'?'good':'muted',()=>runDetail(a.run_id),'grid');
  if(!r.items.length)add(list,el('p','暂无场次。',{class:'hint'}));
}
async function runDetail(run_id){
  const [a,snapshot,m]=await Promise.all([api('run_detail',{run_id}),api('run_survey_lookup',{run_id}),api('run_metrics',{run_id})]);
  workbench('runs');app.replaceChildren();
  const h=add(app,el('section',null,{class:'hero'})).lastChild;
  add(h,el('span','场次执行 / 详情',{class:'eyebrow'}),el('h1',a.title),badge(runStates[a.state],a.state==='active'?'good':'muted'),el('p','项目：'+a.project+' · 批准版本：'+a.digest.slice(0,12)),msg);
  button(h,'返回场次列表',()=>runs(),'secondary');
  button(h,'查看获批方案',()=>planDetail(a.plan_id),'secondary');
  const reload=async(ok)=>{const y=window.scrollY;await runDetail(run_id);window.scrollTo(0,y);tell(ok);};
  if(mode==='editor'&&a.state==='draft'&&a.tasks.length&&a.brief)button(h,'确认开场',async()=>{
    if(window.confirm('确认按此版本和验收口径开场？')){await api('run_activate',{run_id});await reload('已确认开场。');}
  });
  if(mode==='reviewer'&&a.state==='active'&&a.tasks.length&&a.tasks.every(t=>['completed','not_done'].includes(t.status)))button(h,'确认结案',async()=>{
    if(window.confirm('确认各项任务均已核对或说明未完成原因？')){await api('run_close',{run_id});await reload('本场已结案。');}
  });
  const brief=add(app,el('section')).lastChild;title(brief,'验收口径','在开场前定好口径；开场后保留原记录。');
  const fields={goal:'活动目标',measure:'指标与计算方法',baseline:'基线或未知原因',source:'记录来源',boundary:'资源限制和护栏'};
  if(mode==='editor'&&a.state==='draft'){
    const controls=Object.fromEntries(Object.entries(fields).map(([k,label])=>[k,field(brief,label,'input',a.brief?.[k]||'')]));
    button(brief,'保存验收口径',async()=>{await api('run_brief_set',{run_id,...Object.fromEntries(Object.entries(controls).map(([k,e])=>[k,e.value]))});await reload('验收口径已保存。');});
  }else for(const [k,label] of Object.entries(fields))add(brief,el('p',label+'：'+(a.brief?.[k]||'未填写')));
  const b=add(app,el('section')).lastChild;title(b,'场次任务','负责人、截止与完成标准指向获批原文。');
  if(!a.tasks.length)add(b,el('p','尚未添加任务。',{class:'hint'}));
  for(const t of a.tasks){
    const card=add(b,el('article',null,{class:'divider'})).lastChild;
    add(card,el('h3',t.label),badge(taskStates[t.status]),el('p','任务编号：'+t.task_key+' · 负责人：'+t.owner+' · 截止：'+new Date(t.due_at).toLocaleString('zh-CN')),el('p','完成标准：'+t.acceptance),el('blockquote',t.node_quote));
    const exception=a.exceptions.find(x=>x.task_id===t.task_id);
    if(exception)add(card,el('p','审核确认未完成：'+exception.reason));
    if(mode==='editor'&&a.state==='active'&&t.status!=='not_done'){
      const status=choose(card,'任务状态',Object.entries(taskStates).filter(([k])=>k!=='not_done'),t.status);
      button(card,'保存任务状态',async()=>{if(status.value!==t.status){await api('run_task_status',{run_id,task_id:t.task_id,status:status.value});await reload('状态已保存。');}},'secondary');
      const form=add(card,add(el('details'),el('summary','录入实绩与证据'))).lastChild;
      const kind=choose(form,'证据类型',[['record','现场记录'],['report','观察或反馈']]);
      const summary=field(form,'实绩与证据摘要','textarea','','写实际结果、差异及可核对的记录编号。不填个人敏感信息。');
      button(form,'提交场次证据',async()=>{await api('run_evidence_submit',{run_id,task_id:t.task_id,kind:kind.value,summary:summary.value});await reload('证据待核对。');});
    }
    for(const e of a.evidence.filter(x=>x.task_id===t.task_id)){
      const row=add(card,el('div',null,{class:'divider'})).lastChild;
      add(row,badge(e.kind==='record'?'现场记录':'观察或反馈'),badge(proofStates[e.status]),el('p',e.summary));
      if(mode==='reviewer'&&a.state==='active'&&e.status==='pending')for(const [name,verified] of [['确认采信',true],['不予采信',false]])button(row,name,async()=>{await api('run_evidence_verify',{run_id,evidence_id:e.evidence_id,verified});await reload('证据审核已记录。');},'secondary');
    }
    if(mode==='reviewer'&&a.state==='active'&&!['completed','not_done'].includes(t.status)){
      const reason=field(card,'未完成原因','input');
      button(card,'确认本任务未完成',async()=>{await api('run_task_exception',{run_id,task_id:t.task_id,reason:reason.value});await reload('未完成原因已记录。');},'secondary');
    }
  }
  if(mode==='editor'&&a.state==='draft'){
    const e=add(app,el('section')).lastChild;title(e,'添加任务','复制获批方案中的原句；开场后不悄悄更换方案。');
    const label=field(e,'任务名称'),owner=field(e,'负责人'),due=field(e,'完成期限');due.type='datetime-local';
    const acceptance=field(e,'完成标准','textarea'),node=field(e,'方案原句','textarea');
    button(e,'在此查看批准版本原文',async()=>{const plan=await api('plan_overview',{id:a.plan_id});text.textContent=plan.source;},'secondary');
    const text=add(e,el('pre','')).lastChild;
    const task_key=crypto.randomUUID();
    button(e,'保存场次任务',async()=>{
      if(!due.value)throw Error('请填写完成期限');
      await api('run_task_create',{run_id,label:label.value,owner:owner.value,due_at:new Date(due.value).toISOString(),acceptance:acceptance.value,node_quote:node.value,task_key});
      await reload('任务已添加。');
    });
  }
  const data=add(app,el('section')).lastChild;title(data,'指标台账','未知不等于 0。导入待核对数据，不自动当作事实。');
  for(const row of m.items){
    const p=add(data,el('div',null,{class:'divider'})).lastChild;
    add(p,el('p',row.metric+'：'+(row.value===null?'未知':row.value+' '+row.unit)+' · '+proofStates[row.status]),el('p','来源：'+row.source+' · 任务 '+row.task_key,{class:'hint'}));
    if(mode==='reviewer'&&a.state==='active'&&row.status==='pending')for(const [label,verified] of [['核对这条数据',true],['驳回这条数据',false]])button(p,label,async()=>{await api('run_metric_verify',{run_id,row_key:row.row_key,verified});await reload('指标审核已记录。');},'secondary');
  }
  if(mode==='editor'&&a.state==='active'){
    const input=field(data,'导入 CSV 文本','textarea','','记录编号,任务编号,指标,数值,单位,来源');
    const sample='记录编号,任务编号,指标,数值,单位,来源\n'+(a.tasks[0]?'demo-01,'+a.tasks[0].task_key+',实际发卡数,,张,本场当班记录':'');
    button(data,'填入 CSV 格式示例',async()=>{input.value=sample;},'secondary');
    const pre=add(data,el('pre','')).lastChild;
    let preview=null;
    button(data,'预览指标 CSV',async()=>{preview=await api('run_metrics_preview',{run_id,csv:input.value});pre.textContent=preview.items.map(v=>v.metric+' · '+(v.value??'未知')+' · '+v.source).join('\n');},'secondary');
    button(data,'确认导入指标 CSV',async()=>{if(!preview)throw Error('请先预览');const r=await api('run_metrics_import',{run_id,csv:input.value,digest:preview.digest});await reload(r.duplicate?'该批次已存在。':'已登记 '+r.count+' 条，待核对。');});
  }
  const csv=add(app,el('section')).lastChild;title(csv,'任务 CSV','只导出任务与已核实凭证数，不含证据原话。');
  const pre=add(csv,el('pre','')).lastChild;
  const download=button(csv,'下载当前 CSV',async()=>{
    const url=URL.createObjectURL(new Blob(['\ufeff',pre.textContent],{type:'text/csv;charset=utf-8'}));
    const link=el('a',null,{href:url,download:'EchoRetro-run.csv'});link.click();setTimeout(()=>URL.revokeObjectURL(url),1000);
  },'secondary').lastChild;download.hidden=true;
  button(csv,'预览任务 CSV',async()=>{pre.textContent=(await api('run_csv',{run_id})).csv;download.hidden=false;},'secondary');
  const surveys=add(app,el('section')).lastChild;title(surveys,'本场问卷','只在结案后，从这版已审批问卷复制本场专属链接；其他场次的答卷不会混入。');
  if(snapshot.survey)button(surveys,'查看本场问卷与反馈',()=>activity(snapshot.survey.activity));
  else if(mode==='reviewer'&&a.state==='closed')button(surveys,'开启本场独立问卷',async()=>{await api('run_survey_open',{run_id});await reload('本场问卷已开启。');});
  if(typeof showRunKnowledge==='function')await showRunKnowledge(app,a,reload);
}
