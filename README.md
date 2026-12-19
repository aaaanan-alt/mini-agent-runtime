# Mini Agent Runtime

用 Python 3.13、FastAPI 和 MySQL 8.4 实现多会话 Agent。核心循环、上下文组装、工具调度、重试和会话排队由项目实现。OpenAI Python SDK 只负责访问 DeepSeek 兼容接口。

[架构与数据表](docs/系统架构设计.md) · [五道架构设计题](docs/架构设计题答案.md) · [AI 使用与联调记录](docs/AI使用与问题解决记录.md) · [原题](https://ucnk0qbix8zv.feishu.cn/docx/BQkad8EA6oXK1rxuqbec9ycXnbd)

## 先看两个窗口

**第一次试用**　默认客户端按规则选择工具，适合复现排队和工具链。可通过 `/config` 查看当前模式。要观察模型根据 Schema 自主决策，可查看[真实联调示例](docs/AI使用与问题解决记录.md#真实联调示例)，或使用自己的密钥切换 DeepSeek。两种模式的天气和搜索都使用本地模拟数据。

安装 Docker Engine、Compose v2 和宿主机 Python 3。默认使用本地规则客户端，无需配置模型或密钥。

```powershell
docker compose up -d --build --wait db api
python scripts/smoke.py
```

脚本会新建两个窗口，用同一个用户依次发送七条消息。出行窗口查广州明天天气，遇雨记录带伞。工作窗口生成周报模板并记录提交周报。分别追问后应只列出各自的待办。再问“深圳呢”应沿用之前的查询日期并返回晴。最后验证计算和搜索。

打开 [Swagger](http://127.0.0.1:8000/docs) 可自行提交消息。每次运行脚本都会创建新数据。普通 `docker compose down` 保留开发卷。

## 在浏览器聊天

服务启动后打开 [聊天首页](http://127.0.0.1:8000/)，无需另起前端。旧进程需要先在原终端按 Ctrl+C 停止，再按下节命令单进程启动。容器方式需要重新构建 api。

1. 首次打开点击“注册”，输入用户名和 8 至 128 位密码。注册成功自动进入聊天。用户名区分大小写，支持中文、字母、数字、下划线、点和连字符，最长 48 个字符。下次选择“登录”。刷新、新开页面或重启服务后需要重新登录。交给他人前在左下角退出登录，手机上点 ☰ 打开菜单。
2. 演示前打开 [运行配置](http://127.0.0.1:8000/config)，确认 `llm_provider` 为 `fake`。点击“新建会话”即可输入，首次发送时才创建会话，标题取首条消息合并空白后的前 24 个字符。试着发送“广州明天天气怎么样？如果下雨提醒我带伞”。按 Enter 发送，Shift + Enter 换行。模拟模式只识别有限句式。欢迎页示例只填入输入框，确认后再发送。
3. 再新建一个会话，发送“添加待办 提交周报”。在两个会话分别发送“列出我的待办”，检查是否各自独立。
4. 展开“执行轨迹”查看步骤和工具信息。耗时按任务开始到结束计算，不含排队。模型未完整报告 Token 时显示暂无完整统计。页面读取当前会话的任务列表，有排队或执行中的任务时自动轮询。其他标签页新增的对话可刷新查看。

右侧「详情」默认跟随最新任务，可用下拉框查看历史任务。上下文占比取该任务最后一次组装的估算输入，除以扣除输出预留后的输入预算。旧轨迹缺少预算时仅显示估算值。模型返回完整用量时才显示 Token 统计。桌面端详情栏常驻，窄屏点击右上角「详情」展开或收起面板。

提交失败时保留原文，当前页面内原文重发沿用同一个请求键。刷新或修改消息后会生成新键，遇到网络超时先核对历史，避免重复添加待办。创建会话没有请求键。创建结果不明时会尝试刷新历史，请先核对再发送。若会话已创建但消息提交失败，直接在该会话重试。

## 本机开发与真实模型

使用已有 MySQL 时按[本地运行说明](docs/系统架构设计.md#本地运行)准备空库，也可仅启动 `docker compose up -d --wait db`。本地 API 和容器 API 只能选一个，同一数据库只运行一个调度器。

```powershell
uv sync --locked
if (!(Test-Path .env)) { Copy-Item .env.example .env }
uv run --locked uvicorn mini_agent.main:app --host 127.0.0.1 --port 8000 --workers 1
```

本地进程会读取已有 .env，启动前检查 LLM_PROVIDER。切换真实模型时设为 deepseek，在本地填写 DEEPSEEK_API_KEY，核对 DEEPSEEK_MODEL 后重启。容器需显式启用覆盖文件。

```powershell
docker compose -f compose.yaml -f compose.deepseek.yaml up -d --build --wait db api
```

真实模式会将相关对话、召回片段和工具数据发给模型服务并产生费用。开发时用合成数据。不要提交 .env、展示容器环境或分享展开后的 Compose 配置。切换模式前确认库里没有遗留排队任务，避免恢复时发送旧数据。

## API 操作

先向 `POST /auth/register` 或 `POST /auth/login` 发送 JSON，字段为 `username` 和 `password`。成功后取响应中的 `token`，业务请求携带 `Authorization: Bearer <token>`。Swagger 中点 Authorize 粘贴 token 即可。调用 `POST /auth/logout` 注销当前凭证。旧的 `X-User-ID` 无效。

账号存入 MySQL，密码使用随机盐和 PBKDF2-HMAC-SHA256（600000 次迭代）。登录凭证只保存在页面内存，服务端单进程保存凭证摘要，有效期 8 小时。旧版未认证的历史保留在数据库中，注册同名账号不会继承。脚本 smoke.py 每次运行会注册独立测试账号。

仅供本地评审。注册开放，未设置登录限速、费用配额和找回密码功能。不要直接暴露到公网或使用常用密码。真实模式下任何注册用户均可消耗服务端模型额度。

| 请求 | 用途 |
|---|---|
| GET /health、GET /config | 进程存活和非敏感模型配置 |
| POST /sessions | 发送 `{"title":"出行"}`，保存返回的 session_id |
| GET /sessions、GET /sessions/{sid} | 用户窗口和单个窗口的摘要进度 |
| POST /sessions/{sid}/runs | 发送 `{"message":"查广州明天天气，下雨就提醒我带伞"}`，202 表示已接收 |
| GET /runs/{rid} | 用返回的 run_id 轮询，离开 QUEUED、RUNNING 后检查 status、answer、error_code |
| GET /runs/{rid}/steps | 按序查看决策类型、工具名称、耗时、压缩和终态 |
| GET /sessions/{sid}/runs、GET /sessions/{sid}/messages | 查看任务列表和完整成功对话 |

同一会话可带 Idempotency-Key 重发同一消息，内容改变返回 409。队列满返回 429。同一任务重复新增同标题、同截止时间的待办时，复用本任务已新增且仍未完成的记录。确实需要两条相同待办时请分两次发送。重新提问请换键。示例脚本展示了完整的轮询过程。列表暂未分页，历史与工具结果可能包含隐私数据。

## 运行机制

1. [调度器](src/mini_agent/scheduler.py)先把任务写进 MySQL，再唤醒对应窗口。窗口内按序处理，窗口间默认最多并发 5 个任务。
2. [循环](src/mini_agent/agent/runtime.py)每轮将上下文与工具 Schema 一并发送。[解析器](src/mini_agent/llm/parser.py)区分最终文本和工具请求，保留模型公开返回的说明，记录可观察的决策与结果。没有返回的隐藏推理无法提取。
3. [注册表](src/mini_agent/tools/registry.py)提供受限算术、模拟天气、本地示例搜索和会话待办。待办支持添加、列出、修改、完成和删除。规则客户端只演示添加和列出，真实模型自行选择工具。提醒表示记录待办，不会定时推送。
4. 工具结果与调用 ID 配对回填，模型继续决定下一步。默认限制为 8 轮、12 次工具、90 秒。暂时性错误由运行时最多重试 2 次。达到限制会留下终态和错误码。

## Memory 在什么时候进入请求

每个任务取得执行权后，[历史加载器](src/mini_agent/agent/memory.py)只读取本窗口、更早且成功的任务。出现“之前”“还记得”、日期等线索时，检索较早的用户原文和助手最终回答。学校、口味、名字、项目等主题可扩展关键词。从最近 20 条匹配中按词项命中数、用户更正线索和时间排序，最多取 3 段按时间顺序放回，附角色、消息序号和时间。助手回答仅作参考。中文按相邻两字匹配，可能漏掉同义表达。待办以工具查询的最新记录为准。

请求顺序为系统指令 → 标注为历史参考的摘要和片段 → 完整历史轮次 → 当前问题与本轮工具交互。旧内容属于非可信数据。每次请求重新估算 UTF-8 字节及协议开销，包含工具定义，默认总预算 16000，留给生成 2000。这是保守估算，与账单 Token 有差异。

[压缩器](src/mini_agent/agent/context.py)在输入超过可用预算的 80% 时先缩短历史工具结果，仍超过 60% 时对最近 6 个任务之前的连续前缀生成摘要。真实模式每个任务至多尝试一次无工具摘要，演示模式截取原文。只推进实际覆盖的消息边界。摘要失败仍可按完整任务丢弃旧请求副本，必要时缩短本轮工具输出。必要输入仍放不下则返回 CONTEXT_LIMIT。长文本摘录保留首尾，并从用户原文中额外提取最多三条近期约束或更正。摘要仍可能遗漏细节，涉及写入时要核对最新状态。原始消息保留，近期 6 个任务也可能在硬预算下被裁减。

## 验证

```powershell
docker compose --profile test build test
docker compose --profile test run --rm test
docker compose --profile test down
```

test-db 使用临时目录，测试会清空专用库的七张表。无数据库时可运行 `uv run --locked pytest tests/unit tests/integration/test_api.py -q`。完整 CI 定义见 [ci.yml](.github/workflows/ci.yml)。[业务测试](tests/integration/test_business.py)验证两个窗口、权限及幂等，[长对话测试](tests/integration/test_memory.py)验证 200 轮历史、摘要失败和工具配对。

当前适合本地单进程演示。多进程部署前需引入消费者租约和恢复所有权，公网服务还需凭证持久化、登录限流、隐私保留策略与数据库版本迁移。
