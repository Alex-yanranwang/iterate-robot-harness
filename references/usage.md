# 在内网运行

持续运行、多子智能体和视觉实验请直接看 [DSH 夜跑入口](../START_DSH.md)。本页介绍基础回放、单轮提案和短循环。

在展开后的 iterate-robot-harness 目录执行命令。以下示例用 Python 3.12。工作目录可用绝对路径，建议每个实验指定单独的可写目录。所有轮次都从这个目录恢复。只读导入时把 --work 指向目录外的实验盘。

## 本机检查和历史回放

回放仅使用 Python 标准库。用下面两条命令检查数据，再跑一个手写的已知对照。新实验请用另一个目录。

```bash
python scripts/run.py check
python scripts/run.py step --work runs/example --proposal assets/example.json
```

预期 Sawyer 的 32 个历史初态上，示例提起 32 次、观测到触桌 0 次。该规则曾用这 32 对样本选择，分数属于开发拟合。new_ 开头的三个历史文件只用于 check。

## 路线一 · 已有支持文件和 Python 的内网 Agent

把整个目录交给 Agent，并让它读 SKILL.md。若平台只接收文本，让模型读 references/proposer.md 与命令生成的上下文，将返回的 JSON 原样保存为 proposal.json，再让执行器运行 step。

```bash
python scripts/run.py context --work runs/dev
python scripts/run.py step --work runs/dev --proposal proposal.json
```

下一轮再次执行 context，反馈包含最近三次开发记录、现行规则和历史样本。平台支持工具调用时这两步可自动重复。上例采用离线回放。执行新仿真时，按下方准备依赖，给两条命令均加上 --backend sim --samples 16，并改用全新工作目录。

可直接交给内网 Agent 的任务如下。

> 请读取 SKILL.md 和 references/proposer.md。在当前环境使用 Sawyer、Lift、sim 模式，从原版开始用 context 和 step 完成最多 3 轮，每轮 16 个初态。只提交符合约定的 JSON，仿真器负责评分。保留每次反例与父版本。只读开发记录，不读 audit。结束后列出新增回合数、每版得失和仍待验证的假设。若只有文本权限，请根据我提供的 context 输出一个 JSON 提案。

## 路线二 · 只有 OpenAI 兼容的内网推理服务

用 Python 执行器调用内网已有模型。运行前在内网环境配置以下变量。脚本直接访问给定地址，禁用代理及跳转，不提供默认外部地址。它只向该服务发送提案指令与开发摘要。

| 环境变量 | 值 |
|---|---|
| HARNESS_CHAT_URL | 内网完整 POST 地址，含服务实际使用的 /v1/chat/completions 或等价路径 |
| HARNESS_MODEL | 内网部署实际使用的模型 ID |
| HARNESS_API_KEY | 可选。由环境注入的 Bearer 密钥 |

请求采用 model、messages、stream=false，期望响应中 choices[0].message.content 为提案 JSON。协议不一致时可直接走文件提案路线。下列命令仅回放历史数据，但会实际调用配置的内网模型，最多 3 次。

```bash
python scripts/run.py auto --arm Sawyer --backend replay --rounds 3 --work runs/model-replay
```

## 新仿真与复测

在内网 Python 环境里从本地镜像或已准备好的 wheel 库安装 requirements.txt 中的依赖。压缩包不含模型权重或安装包。以兼容接口路线为例。

```bash
python -m pip install -r requirements.txt
python scripts/run.py auto --arm Sawyer --backend sim --samples 16 --rounds 3 --work runs/model-sim
python scripts/run.py audit --arm Sawyer --backend sim --samples 96 --work runs/model-sim
```

第三条在开发结束并冻结版本后单独运行，无需调用模型。每轮样本数是初态数。同一初态的相同高度由各版本共享一次执行。这里最多有原始 0 mm、全局 10 mm、父版和候选四种高度，因此三轮开发最多 192 个新增回合。复测最多 288 个新增回合。每回合共 90 个控制步。可按实际预算调低 samples 或 rounds。支持 Sawyer、Panda、IIWA、UR5e，使用各自默认夹爪。

## 如何读取和续跑

- 每轮生成 round-000001.json 等文件，记录假设、反证条件、父版与候选规则、模型标识和接口返回的用量、各版本指标、逐初态配对数据、代码摘要和实际新增仿真回合数。脚本读取已有轮次恢复当前开发版。重复执行 auto 会追加最多指定数量的轮次。需要重开实验时换 work。一个目录同时只跑一条迭代链。
- provisional_candidate 表示开发阶段暂收。相对原版或父版丢失成功、触桌增加、clean_lift 没有严格增加时保留父版。这个规则表达“先保提起能力”的研究偏好，属于经验筛选。评价口径变更后应新建独立实验。
- audit-after-*.json 使用与开发分离的种子范围，同一开发轮次只写一次。输出 report_only。它只检验冻结的当前版本，不更新开发链。同目录下隔离依靠程序的读取逻辑。正式论文应由独立评估进程保管封存数据并限制开发 Agent 的读取权限。
- 回放时重复规则、模型返回停止标志、耗尽轮数或产生无效提案时停止。若脚本异常，保留已有完整记录，先排查原因。模型不支持文件和命令且无外部执行器时，只能输出待执行的提案。
