'use strict';
const kbStates={active:'有效',paused:'已暂停',withdrawn:'已撤回'};
async function governedKnowledge(parent){
  const d=await api('kb_manage');
  const s=add(parent,el('section')).lastChild;
  title(s,'项目知识治理','只把同项目、能追溯两场独立证据且原规则已发布的经验进入治理。复检不改写旧版本。');
  if(!d.items.length)add(s,el('p','暂无已发布的跨场规则。',{class:'hint'}));
  for(const rule of d.items){
    const c=add(s,el('article',null,{class:'divider'})).lastChild;
    add(c,el('h3',rule.trigger_text),el('p',rule.action),el('p','适用范围：'+rule.scope+' · 项目：'+(rule.project||rule.candidate_project||'不能确认同项目来源')),
       badge(rule.state?(rule.state==='active'&&rule.review_due*1000<=Date.now()?'已过复检期':kbStates[rule.state]):'未纳入项目治理'));
    if(rule.version)add(c,el('p','版本 '+rule.version+' · 复检 '+new Date(rule.review_due*1000).toLocaleString('zh-CN')));
    if(!rule.evidence_current)add(c,el('p','证据锚点已变化，不能继续检索。',{class:'hint'}));
    if(mode!=='reviewer'||rule.state==='withdrawn')continue;
    if(rule.candidate_project&&rule.evidence_current){
      const due=field(c,'复检时间');due.type='datetime-local';
      button(c,rule.version?'复检并发布新版本':'发布项目规则',async()=>{
        if(!due.value)throw Error('请选择复检时间');
        await api('kb_snapshot',{rule_id:rule.id,version:rule.version||0,review_due:Math.floor(new Date(due.value).getTime()/1000)});
        await knowledge();tell('规则版本已发布。');
      });
    }
    if(rule.version)for(const [label,state] of [['暂停项目检索','paused'],['永久撤回','withdrawn']]){
      if(state==='paused'&&rule.state==='paused')continue;
      button(c,label,async()=>{
        if(state==='withdrawn'&&!window.confirm('永久撤回该项目规则？历史引用仍可查看。'))return;
        await api('kb_stop',{rule_id:rule.id,version:rule.version,state});await knowledge();tell('规则状态已更新。');
      },'secondary');
    }
  }
  if(mode==='reviewer'){
    const k=add(parent,el('section')).lastChild;
    title(k,'Agent 只读项目凭证','只能查该项目适用且仍有效的规则，不是工作台密钥。请在授权的本机 Agent 配置中使用。');
    const project=field(k,'知识凭证项目','input','local');
    const out=field(k,'新凭证（仅显示一次）');out.readOnly=true;
    button(k,'生成 24 小时只读凭证',async()=>{const r=await api('kb_key_issue',{project:project.value});out.value=r.token;await redraw();tell('请私下保管新凭证。');});
    const existing=add(k,el('div')).lastChild;
    function display(entries){existing.replaceChildren();for(const x of entries){
      const row=add(existing,el('div',null,{class:'row'})).lastChild;row.textContent=x.project+' · '+x.id.slice(0,8)+' · '+(x.revoked?'已撤回':new Date(x.expires*1000).toLocaleString('zh-CN'));
      if(!x.revoked)button(row,'撤回此凭证',async()=>{await api('kb_key_revoke',{id:x.id});await redraw();tell('凭证已撤回。');},'secondary');
    }}
    async function redraw(){display((await api('kb_manage')).keys);}
    display(d.keys);
  }
}
async function showPlanKnowledge(parent,plan){
  const v=await api('kb_plan_cards',{plan_id:plan.id});
  const s=add(parent,el('section')).lastChild;
  title(s,'经验引用卡','仅记录人工采纳或拒绝，不改动冻结原文；同场补丁不会成为可引用的知识。');
  if(v.project)add(s,el('p','已绑定项目：'+v.project));
  for(const item of v.items){
    add(s,add(el('div',null,{class:'divider'}),el('h3',item.rule.trigger_text+' · v'+item.version),
      badge(item.decision==='adopt'?'已采纳':'已拒绝'),el('p','理由：'+item.reason),
      ...(item.verification?[el('p','核验方式：'+item.verification)]:[])));
  }
  if(mode!=='reviewer')return;
  if(!v.project){
    const p=field(s,'关联知识项目','input','local');
    button(s,'绑定本方案的知识项目',async()=>{await api('kb_plan_bind',{plan_id:plan.id,digest:plan.digest,project:p.value});await planDetail(plan.id);tell('方案已绑定知识项目。');},'secondary');
    return;
  }
  const scope=field(s,'检索规则适用范围'),results=add(s,el('div')).lastChild;
  button(s,'查找本项目可用规则',async()=>{
    const asked=scope.value;
    const list=await api('kb_rules',{project:v.project,scope:asked});results.replaceChildren();
    if(!list.items.length)add(results,el('p','没有匹配且仍有效的规则。',{class:'hint'}));
    for(const rule of list.items){
      const c=add(results,el('div',null,{class:'divider'})).lastChild;
      add(c,el('h3',rule.trigger_text+' · v'+rule.version),el('p',rule.action),el('p','不适用：'+rule.counterexample));
      if(v.items.some(x=>x.rule_id===rule.rule_id))continue;
      const reason=field(c,'决定理由'),verification=field(c,'采纳核验方式（指标、负责人、复测时间）');
      for(const [text,decision] of [['记录采纳','adopt'],['记录拒绝','reject']])button(c,text,async()=>{
        await api('kb_decide',{plan_id:plan.id,digest:plan.digest,rule_id:rule.rule_id,version:rule.version,scope:asked,
          decision,reason:reason.value,verification:decision==='adopt'?verification.value:null});
        await planDetail(plan.id);tell('经验使用决定已记录。');
      },'secondary');
    }
  },'secondary');
}
async function showRunKnowledge(parent,run,reload){
  const v=await api('kb_run_cards',{run_id:run.run_id});
  if(!v.items.some(x=>x.decision==='adopt'))return;
  const s=add(parent,el('section')).lastChild;title(s,'本场改进复验','保留结果与证据，不自动晋升或修改规则。');
  for(const item of v.items.filter(x=>x.decision==='adopt')){
    const c=add(s,el('article',null,{class:'divider'})).lastChild;
    add(c,el('h3',item.rule.trigger_text+' · v'+item.version),el('p','预定核验：'+item.verification));
    if(item.result){add(c,el('p','实际结论：'+({confirmed:'符合预期',not_confirmed:'未达预期',insufficient:'证据不足'})[item.result.outcome]+' · '+item.result.reference));continue;}
    if(mode==='reviewer'&&run.state==='closed'){
      const outcome=choose(c,'复验结论',[['insufficient','证据不足'],['confirmed','符合预期'],['not_confirmed','未达预期']]);
      const reference=field(c,'结果及脱敏台账编号','textarea');
      button(c,'登记复验结果',async()=>{await api('kb_verify',{run_id:run.run_id,rule_id:item.rule_id,outcome:outcome.value,reference:reference.value});await reload('下轮复验已留档。');});
    }
  }
}
