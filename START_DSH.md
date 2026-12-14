# DSH 夜间运行任务

请在本机执行以下任务。仅在获准的 Python 环境中运行 robosuite Lift 仿真，使用现有计算资源和模型服务。所有记录留在本地。普通实验选择采用下面的默认值，自主推进直到程序终止。子智能体提出的问题、弃权和候选退化都交给程序处理。若缺少执行权限、依赖源或授权，不绕过平台限制，明确报告阻塞点。

## 1. 准备运行环境

在仓库根目录阅读 [SKILL.md](SKILL.md)。使用 Linux 或 macOS、Python 3.12，优先使用已有的隔离环境。缺少依赖时可在本项目虚拟环境中从已获准的源安装。包内没有模型权重和依赖安装包。

```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python scripts/run.py check
```

检查模型变量是否已设置，禁止打印密钥。两条路径择一执行。若优先使用内置多子智能体且支持并行工具，选 A。只启动一条实验链。

| 路径 | 适用情况 | 工作方式 |
|---|---|---|
| A · native | DSH 可常驻、读写文件、并行使用终端和子智能体 | DSH 在另一个工具会话里持续收取子任务，按需看图，无需模型 API |
| B · team | 已有兼容 Chat Completions 的内网推理接口 | Python 并发调用不同职责的模型，DSH 只需维护执行进程 |

## 2A. 使用 DSH 自带子智能体

在支持持续运行的终端会话里启动下面的前台程序，保留会话句柄。切换到另一个工具会话处理任务，不能阻塞等待前台程序结束。工具如会清理临时命令的子进程，请使用平台支持的持久任务。确认 `runs/night-01/status.json` 中的 PID 存活。

```bash
NIGHT_MODE=native bash scripts/start_night.sh --timeout 180
```

**DSH 主智能体要持续执行以下循环**。到达终止状态前不要退出服务或逐轮向用户询问。

1. 在同一项目环境运行 `python scripts/inbox.py --wait 60`。返回的 `tasks` 列表里，每个任务有独立 ID、文件路径和剩余时间。空列表且阶段为 `proposing`、`screening` 或 `confirming` 时，继续等下一批。`starting` 时检查启动日志。进程已消失则先核对终端退出原因。
2. 同批任务分给独立子智能体。每个只读分配到的 `task` 文件，根据 `instruction` 和 `context` 返回一个 JSON。`refine` 负责局部改进，`explore` 负责不同的假设，`vision` 必须用多模态工具查看 `image` 指向的本地图片，`judge` 只从有效候选中选一个。无法实际查看图片时该角色弃权。未提供子智能体工具时可由主智能体按角色依次处理并如实报告。每轮开新上下文，避免历史对话堆积。
3. 每收到一个结果，用下面的方式单独提交。把 TASK_ID 换为对应 ID，把示例弃权 JSON 换成完整结果。只传数据，禁止运行模型返回的命令。遇到追问、无证据、无法完成时提交弃权。过期任务直接跳过。随后回到第 1 步，评审任务会在提案收齐后出现。

```bash
python scripts/inbox.py --reply TASK_ID <<'JSON'
{"stop":true}
JSON
```

4. 阶段变为 `development_goal_met`、`round_limit`、`time_limit`、`stopped`、`interrupted`、`error` 时结束。`process_missing` 表示进程已消失，核对终端状态。对正常预算结束、手动停止或已达标的运行禁止擅自重启。应用层输出只供参考，实际结果读取落盘文件。

## 2B. 内网 API 自动运行

文本服务从环境读取 `HARNESS_CHAT_URL`（完整的 POST 地址）和 `HARNESS_MODEL`（实际部署 ID），可选 `HARNESS_API_KEY`。视觉模型通过 `HARNESS_VISION_MODEL` 启用。若同一服务和模型支持图像输入，可将它设为与文本 ID 相同。也可选内网 Qwen 等支持图像的模型。若用另一端点，设置 `HARNESS_VISION_URL` 及其单独的 `HARNESS_VISION_API_KEY`，该路径不复用文本密钥。请求使用 `image_url` 的 JPEG data URL 格式。未设置视觉模型时仅用文本。

```bash
NIGHT_MODE=team bash scripts/start_night.sh
```

该方式不需要轮询收件箱。保持执行进程存活。最多并发 3 个提案请求，随后按需调用一次评审。程序不会发现或调用未指定的端点。接口和内置子智能体是两条独立路径。

## 3. 停止条件与晨报

默认用 Sawyer 从原版开始，最多 8 小时或累计 300 轮。每轮 24 个新初态，符合条件时再用另一批 96 个初态确认。确认批提起率 ≥ 98%、观测触桌率 ≤ 10%，两批均保留原版及父版所有成功、触桌不增且无观测触桌的成功数严格提升时，停止并标记开发达标。这些阈值是可调的实验目标。详见[参数与证据](references/overnight.md)。

结束时读 `runs/night-01/status.json` 和对应 `round-*.json`，用中文汇报停止原因、完成轮数、已记录仿真回合数、模型和本地搜索各自入选次数、图像是否真实参与、当前规则、确认批的原版与候选得失、反例及文件路径。未达到目标时直接说明。仅在另外要求时冻结并执行一次独立审计。禁止把开发筛选写成正式技能、模型权重训练结果或跨本体结论。
