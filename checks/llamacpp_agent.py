"""Acceptance-only trusted stdio wrapper for a local llama.cpp model (no fixed draft)."""
import json,sys,re
from urllib import request
raw=json.load(sys.stdin)
source=raw['approved_source']
lines=[line for line in source.splitlines() if line and not line.startswith('#')]
def schema(props):
    return {'type':'object','properties':props,'required':list(props),'additionalProperties':False}
def seq(p,minn,maxx):return {'type':'array','items':p,'minItems':minn,'maxItems':maxx}
def strang():return {'type':'string','minLength':2,'maxLength':150}
qquote={'type':'string','enum':lines}
node=schema(dict(id=strang(),label=strang(),quote=qquote))
question=schema(dict(id=strang(),node=strang(),type={'const':'text'},text=strang(),required={'const':True},who=strang(),evidence=strang(),quote=qquote))
out_schema=schema(dict(nodes=seq(node,1,2),surveys=schema(dict(participant=seq(question,1,2),executor=seq(question,1,2))),pending=seq(schema(dict(text=strang(),quote=qquote)),0,2)))
instruction=raw.pop('instructions')+"""
本轮简短验收：用一个节点、参与者和执行者各一道中文必答简答题（type=text，不用 options）。
节点 ID 用 'n1'；两份问卷的 node 均引用 'n1'，题目 ID 'q1'。节点和两道题的 quote 都用同一句批准方案的完整原句。
如果审批约束仅限上午，依据必须是上午原句，绝不问下午。参与者只回答自己是否领取、遇到什么；执行者填写为别人发放的数量、是否有登记或如何核对记录；不要询问执行者自己有没有领取。
pending 不一定有，若批准范围没有待确认就传 []。"""
req=request.Request('http://127.0.0.1:18991/v1/chat/completions',
 data=json.dumps({'messages':[{'role':'system','content':instruction},{'role':'user','content':json.dumps(raw,ensure_ascii=False)}],
                  'response_format':{'type':'json_schema','json_schema':{'name':'qa','strict':True,'schema':out_schema}},
                  'max_tokens':900,'temperature':0.15,'seed':29},ensure_ascii=False).encode('utf-8'),
 headers={'Content-Type':'application/json'})
opener=request.build_opener(request.ProxyHandler({}))
with opener.open(req,timeout=270) as resp:r=json.load(resp)
m=r['choices'][0]
assert m['finish_reason']=='stop' and int(r['usage']['completion_tokens'])>1, 'model output did not finish'
print(json.dumps(json.loads(m['message']['content']),ensure_ascii=True))
