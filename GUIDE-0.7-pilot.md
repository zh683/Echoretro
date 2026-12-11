# 闭环候选版 · 0.5 → 0.7

仍是本地试点。所有示例都是虚构场景；不提供公司部署、飞书同步、SSO、豆包或 WorkBuddy 实机验收。升级前停止旧服务，备份 SQLite，并在副本上检查。Windows 用 `start-windows.cmd` 或从该目录执行 `py -3 echo.py`；Linux/macOS 用 `python3 echo.py`。Plannotator 原有联动继续适用。

## 0.5 场次执行

1. 在「方案与问卷」确认接收获批版本。若带附注，先由审核员确认允许转发的摘要。准备本场问卷模板，并正常审核模板。
2. 负责人在「场次执行」创建一个独立场次；同版本可在不同日创建不同场次。填写验收口径、角色、截止时间和逐字计划依据。确认开场后，冻结这些准备资料，不自动通知或下发外部任务。
3. 实绩可通过 CSV 预览再导入，按任务编号关联。表头为 `记录编号,任务编号,指标,数值,单位,来源`。同批重试不重复，不覆盖已有编号。未知数据留空或填「未知」，0 是已经记录的值。若需对照，按场次的同一口径另记有效分母。导出任务 CSV 供既有工具使用；不自动同步。
4. 审核员核对证据后，负责人标记完成。未完成的任务由审核员留原因，不要求编造指标。结案后，审核员可从已发布的模板复制本场独立问卷。每场有各自的活动和回收链接，不串答卷。

## 0.6 访客与项目访问（本机）

工作台监听默认 127.0.0.1:8765，仍用本机管理员角色密钥。访客入口是另一个进程／端口，只处理填表，不挂工作台 API；启动一份指向同一 SQLite 的服务：

```sh
python pilot_cli.py --db echo.sqlite3 serve --port 8767
```

管理员必须在可信的本机终端设置项目成员，不能把此终端给普通员工。项目名取自创建场次时记录的项目。

```sh
python pilot_cli.py --db echo.sqlite3 set-member local worker-01 operator
python pilot_cli.py --db echo.sqlite3 issue-staff local worker-01 --ttl 43200
python pilot_cli.py --db echo.sqlite3 issue worker-01 local RUN_ID FORM_ACTIVITY_ID participant --ttl 86400
```

最后命令仅生成访客路径，返回的 `/g/…` 只在该访客进程的本机 URL 下使用。过期、撤回、场次不是已结案或问卷关闭时，读取和写入都会被拒绝。同一个访客表单提交遇到回执丢失后重试，不会重复保存同一份答卷。项目员工 API `POST /api/pilot/...` 支持项目场次列表、详情、CSV、指标读取、状态与提交证据，以及开／撤访客链接。每次校验员工凭证和现行项目成员资格；viewer 不写。员工凭证不是 SSO，缺少企业身份管理、跨网关接入、安全和负载验收。项目员工不能调用本机管理员操作。

## 0.7 经验回流和只读 Agent 工具

在知识库按已有双轨流程人工审核与发布 KB Rule。只有两场以上仍有效、已脱敏且能追溯到同项目独立场次，审核员才能在「项目知识治理」保存版本化快照与复检日期。可暂停、复检重发新版本或撤回；不自动迁入旧库规则。一旦锚点过时或底层规则不再发布，项目检索不再返回该规则。旧引用仍保存历史。已经纳入项目治理的规则不再出现在旧兼容检索，只能通过项目范围检索。

在下一份方案详情绑定同项目，通过经验引用卡记录采纳或拒绝、理由和核验办法。开场后不补写事前决策。本场结束后另记复验证据，证据不足可明确标记；一次试验不会自动改写或晋升规则。Plan Patch 只用于本场，不能作为知识引用。

可选的 MCP stdio 适配器已用官方 Python SDK 1.29.0 做握手、列出工具和调用。要用它先安装 SDK（本地服务不依赖它）：
```sh
python -m pip install mcp==1.29.0
python mcp_readonly.py
```
在工作台生成独立项目知识令牌后，给它配置环境变量 `ECHO_KB_READ_KEY`，可选 `ECHO_PORT`。仅暴露 `search_published_rules`，不返回原始业务内容，不提供写入或审核工具。不要用项目令牌替代管理员密钥。

## 复验

```sh
python -m unittest -v
python -m pip install playwright mcp==1.29.0
python -m playwright install chromium
python checks/roadmap_acceptance.py
```

浏览器检查使用虚构双场的数据，依次验证执行台、独立访客入口及 MCP。若 Chromium 已安装，可以用 `ECHO_CHROMIUM` 指定路径。Windows 桌面上的公司账户、顾客网络、实际团队工具和商业 Agent 宿主仍需要试点验收。不可将 Python 原型直接向公网开放。
