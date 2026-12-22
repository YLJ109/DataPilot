# DataPilot · 数智领航

**基于大语言模型与智能体的企业级数据分析与智能决策辅助平台**

DataPilot 面向企业管理者和业务人员，将数据接入、业务知识、Data Agent 分析与结果验证整合到同一工作台。用户上传数据和参考资料，以自然语言提出问题；系统澄清分析范围，经人工确认计划后执行计算、独立核算与报告生成，保留数据版本、计算结果、引用来源和执行记录。

[核心能力](#核心能力) · [系统架构](#系统架构) · [快速开始](#快速开始) · [部署与运维](#部署与运维) · [开发与验证](#开发与验证) · [文档索引](#文档索引)

> 产品按[完整项目方案](docs/project-overview.md)扩展数据治理、数据库接入、通用统计、异常、预测、看板与分析自动化；尚未验收的能力不列为已交付。当前提供开发与本地试点实现，已有数据库与容器集成、浏览器回归及本地恢复演练记录。早期真实模型报告证据保留；当前版本的完整真实规划到报告仍受模型请求读取超时阻塞（根因尚未定位），完整模型对照评测尚未完成，不提供生产 SLA 或总体准确率承诺。实际交付状态见 [验收记录](docs/handoff.md)，持续集成结果见 [GitHub Actions](https://github.com/YLJ109/DataPilot/actions)。

![DataPilot 知识库工作台](docs/images/knowledge-workspace.png)

*实际桌面界面，图中为隔离验收使用的合成资料；汇总来自真实接口。*

## 核心能力

| 业务模块 | 当前实现 |
| --- | --- |
| 智能体对话 | 持久对话、需求澄清、分析计划编辑与确认、关联资料选择、后续追问及历史报告查看 |
| 数据集 | CSV/XLSX 上传、版本管理、后台解析、字段画像、质量检测；清洗先预览再确认生成新版本，保留原数据 |
| 数据源 | PostgreSQL 只读连接、表白名单、字段与数据预览、受限快照导入；连接凭据加密保存 |
| 知识库 | 资料版本、审核、有效期与适用范围、切分与向量索引、带来源检索和知识问答、归档与恢复 |
| 报告 | 指标对比、区域与产品分组、趋势和变化贡献、程序核算、模型复核、来源追溯及 HTML/CSV/JSON 导出 |
| 运行记录 | 持久任务、步骤与尝试记录、实时事件、取消与重试、租约恢复、调用与费用预算 |
| 评测中心 | 销售与通用分析固定题集、私有标准、JSON 导入导出、单/双 Agent 和 RAG 开关对照、逐题评分、配对覆盖及用量统计 |
| 通用分析 | 描述统计、Pearson 相关、IQR 异常定位、按时间粒度的线性趋势预测；披露排除样本、留出误差及方法限制 |
| 业务看板 | 组合报告摘要、结果和真实趋势；默认固定报告，可显式跟随指定工作流的最新成功报告，保留实际来源与失效提示 |
| 分析工作流 | 保存成功分析，显式授权后定时或手动执行；固定版本、最新已解析版本或授权 SQL 来源刷新，销售完整日/周/月滚动比较；运行上限、幂等、暂停和历史 |
| 团队协作 | 成员角色、单次有效期邀请、只读报告共享与撤销、共享 JSON 导出及团队操作记录 |

销售分析覆盖销售额、净销售额、订单数、客单价、退款额与退款率，支持最多三个分组维度及日、周、月趋势。关联分析检查键值与数据粒度；含糊的订单去重或无有效比较期间会被拒绝，不生成看似完整的结果。

账户与资源授权贯穿各模块。个人数据仍按用户归属隔离；团队提供所有者、管理员、成员及显式只读报告共享，邀请须登录并主动接受。共享标题、结论和汇总结果，不自动授予原始数据、数据库连接、SQL及知识附件访问权限；结论正文由分享人确认。当前不包含企业单点登录或团队共同编辑数据。

### 典型工作流程

1. **准备资料**：上传业务数据或导入 PostgreSQL 快照，等待解析完成，核对字段与数据质量；必要时预览清洗效果并创建新版本。
2. **提出问题**：进入“智能体对话”，选择冻结的数据和知识版本，说明指标、比较期间与分组维度。
3. **确认口径**：补充缺失条件，核对公式、过滤规则、关联键和来源，保存并确认指定版本的分析计划。
4. **执行与复核**：任务进入持久队列，程序计算后由分析角色组织结论，双 Agent 模式增加独立验证角色。销售金额支持独立整数核算；通用统计采用有限不变量检查，不能等同于独立重算全部公式。
5. **查阅与追问**：查看报告、证据与执行记录，导出结果，或在同一对话提出新问题；新一轮计划需要重新确认。

例如，分析“第三季度净销售额比第二季度下降了多少，哪些区域贡献最大”时，报告展示期间金额、变化与区域贡献。系统不会仅凭金额下降推断营销、市场或客户行为等原因。

## 系统架构

采用模块化单体。FastAPI 处理在线业务，解析与分析由独立后台进程执行；PostgreSQL 保存业务事实、任务与检查点，pgvector 承担知识向量检索。模型生成代码交由独立执行器管理的受限 Docker 容器运行。

```mermaid
flowchart LR
    Web[Vue 工作台] --> Proxy[Nginx / 开发代理]
    Proxy --> API[FastAPI]
    API --> DB[(PostgreSQL / pgvector)]
    API --> Files[文件存储]
    Parser[数据解析 Worker] --> DB
    Parser --> Files
    Worker[分析 Worker] --> DB
    Worker --> Files
    Worker --> Models[百炼对话与向量模型]
    API --> Models
    Worker --> Executor[独立执行器]
    Executor --> Sandbox[受限 Docker 沙箱]
```

| 层级 | 技术与职责 |
| --- | --- |
| Web | Vue 3、TypeScript、Vite、Naive UI、Pinia、Axios；数据工作台、看板、工作流与实时任务交互 |
| API | Python 3.14、FastAPI、SQLAlchemy、Pydantic；认证、资源权限、契约与业务事务 |
| 智能体 | LangChain `create_agent`、LangGraph、PostgreSQL checkpoint；受限工具调用与持久执行状态 |
| 数据与检索 | PostgreSQL 18、pgvector；版本、任务、报告、事件、知识片段与向量 |
| 模型服务 | 阿里云百炼兼容接口；对话模型与 embedding 模型独立配置 |
| 后台处理 | 数据库持久队列、解析 Worker、分析 Worker、工作流调度；租约、并发限制与失败恢复 |
| 受控执行 | 独立 FastAPI 执行器、Docker；服务鉴权、资源约束、取消、幂等及孤儿回收 |
| 服务入口 | Nginx；静态资源、同源 API 与流式代理、容器地址动态解析 |

### 关键工程边界

- **数据与授权**：服务端检查资源归属，数据和知识版本随任务冻结。模型工具输出不能替代权限检查；知识失效后重新校验报告来源与导出资格。
- **计划与发布**：人工确认绑定具体计划版本，修改或追问后重新授权。报告仅在程序核算和对应模式的检查通过后事务发布，失败尝试保留记录。
- **数值与结论**：模型负责规划和表达，数值由受控程序计算。销售金额经独立整数核算；通用统计检查样本计数、结果范围和来源等不变量，并披露检查局限。相关性不代表因果，IQR 标记不代表数据错误，预测误差不保证未来准确。
- **任务恢复**：数据库租约和 fencing token 限制过期执行者写入；步骤产物与 checkpoint 支持恢复。重试保留历史尝试和累计预算，不以清空记录获得成功状态。
- **调用治理**：限制任务并发、模型与工具次数、上下文、输出和执行时限。配置价格后预留并结算任务费用；缺失供应商用量时保持未知，不将预留或估算当作实际账单。
- **执行隔离**：沙箱禁网、只读根文件系统、非特权用户及资源限制；仅独立执行器接触 Docker socket。执行器需要部署在受控主机，容器限制不等同于绝对安全边界。

模块与数据所有权见 [完整方案](docs/project-overview.md)。

## 快速开始

### Windows 本地演示

完成下方环境配置和依赖安装后，在仓库根目录执行 `.\start.cmd`。先启动 Docker Desktop。脚本会检查开发数据库、分析执行器及 Worker。手动启动的默认端口与脚本不同。
打开 [工作台](http://127.0.0.1:5174) 或 [API 文档](http://127.0.0.1:8001/docs)。上传并选择 [360 条模拟订单](docs/examples/stream-sales.csv)，提问「按主播分组，统计每位主播的销售额总和，降序排列」。确认计划后对照分组结果与原始记录，再查看报告。以销售额原值为准，未扣退款，预期第一名为主播F，销售额 12577.20 元，全部主播合计 66844.20 元。

### 环境要求

| 依赖 | 项目要求 |
| --- | --- |
| Python / uv | Python 3.14；使用 `backend/uv.lock` 恢复依赖 |
| Node.js / npm | Node.js `^22.18.0` 或 `>=24.12.0`；CI 使用 Node.js 24，依赖由 `package-lock.json` 固定 |
| 数据库 | PostgreSQL 与 pgvector；开发编排使用 PostgreSQL 18，主机端口 `15432` |
| 容器运行时 | Docker，用于本地数据库及受控计算；Docker Compose 用于整套容器部署 |
| 模型服务 | 可用的百炼对话与 embedding 配置；向量维度必须与数据库索引设置一致 |

以下命令从仓库根目录开始。已有环境先备份，不覆盖 `.env`、数据库卷或上传文件。

### 1. 安装与配置

```powershell
cd backend
uv sync --locked
if (!(Test-Path .env)) { Copy-Item .env.example .env }
cd ../frontend
npm ci
cd ..
```

在根目录创建 `.env`，设置 `POSTGRES_PASSWORD`；再按 [后端配置模板](backend/.env.example) 编辑 `backend/.env`。数据库 URL 中的密码与根目录配置保持一致。

| 配置 | 用途 |
| --- | --- |
| `DATABASE_URL` | SQLAlchemy PostgreSQL 连接地址；本地数据库使用 `127.0.0.1:15432` |
| `ENVIRONMENT`、`TRUSTED_ORIGINS` | 环境模式与可信访问来源；开发前端默认 `http://127.0.0.1:5173` |
| `WORKER_ENABLED` | 开发 API 设为 `false`，分析 Worker 单独启动 |
| `SOURCES_ALLOWED_HOSTS`、`SOURCES_ENCRYPTION_KEY` | PostgreSQL 来源主机白名单与独立凭据加密密钥；默认不开放连接 |
| `EXECUTION_URL`、`EXECUTION_TOKEN` | 独立执行器地址与至少 32 字符的随机服务密钥 |
| `DASHSCOPE_API_KEY`、`BAILIAN_BASE_URL` | 百炼凭据与兼容接口地址 |
| `BAILIAN_CHAT_MODEL`、`BAILIAN_EMBEDDING_MODEL` | 对话与向量模型；模板使用 `qwen-plus`、`text-embedding-v4` |
| `CHAT_INPUT_PRICE`、`CHAT_OUTPUT_PRICE`、`EMBEDDING_INPUT_PRICE` | 实际区域与模型档位的人民币/百万 token 价格；留空时费用显示未知 |

模板占位符不能作为生产配置。模型调用、知识索引及问答可能产生供应商费用。

### 2. 初始化数据库与沙箱

```powershell
docker compose up -d postgres
cd backend
uv run alembic upgrade head
cd ..
docker build -f backend/sandbox.Dockerfile -t datapilot-sandbox:local backend
```

迁移使用与应用相同的数据库，升级现有环境前先完成备份。不要通过删除数据卷处理迁移问题。

### 3. 启动服务

在独立终端的 `backend` 目录启动 API、解析 Worker 和执行器：

```text
uv run uvicorn app.main:create_app --factory --host 127.0.0.1 --port 8000
uv run python -m app.modules.datasets.worker
uv run uvicorn executor:app --host 127.0.0.1 --port 8090 --workers 1
```

执行器不读取后端 `.env`。在其终端设置 `EXECUTION_TOKEN`，或将相同密钥单独保存到 `backend/.execution-token`；该文件已被 Git 忽略。不要向执行器提供数据库或模型凭据。

确认模型配置及待执行队列后，在另一个 `backend` 终端启动分析 Worker：

```text
uv run python -m app.worker
```

Windows 使用此独立入口处理 PostgreSQL checkpoint 所需的事件循环，不在 API 内启用分析 Worker。执行器保持单进程，以维持启动、取消与任务锁的一致性。

最后在 `frontend` 目录启动前端：

```text
npm run dev -- --host 127.0.0.1
```

开发入口：`http://127.0.0.1:5173`；API 文档：`http://127.0.0.1:8000/docs`。注册登录后进入工作台，从“数据集”上传文件，再进入“智能体对话”选择资料并提问。未启动分析 Worker 时，分析请求保留在队列中。

## 部署与运维

[数据库编排](compose.yaml) 与 [应用编排](compose.app.yaml) 组合提供 PostgreSQL、Web、API、解析 Worker、分析 Worker 和执行器。模型服务由目标环境接入；生产 HTTPS 由外部 TLS 代理终止，生产会话 Cookie 要求 HTTPS。

容器数据库连接通过 `DEPLOY_DATABASE_URL` 设置，服务密钥通过 `EXECUTION_TOKEN` 注入。应用文件保存在持久卷；已有开发上传文件不会自动迁入新卷，需要与数据库联合迁移。具体配置、构建与启动步骤见 [运行与运维说明](docs/README.md#容器部署)。

### 健康与观测

| 入口 | 语义 |
| --- | --- |
| API `GET /health` | 进程存活，不代表外部依赖正常 |
| API `GET /ready` | 检查数据库连通性，不可用时返回 `503` |
| 执行器 `GET /health` | 需要服务鉴权，检查 Docker 与清理状态 |
| `python -m app.operations status` | 只读汇总队列、租约、失败、存储与执行器信号；有告警时退出码为 `2` |

API 返回 `X-Request-ID`；步骤日志关联任务、计划版本、步骤、尝试与执行代号。任务事件和公开结果可在运行详情查看，不展示模型私有推理。运维输出由企业现有采集和通知系统接入，仓库不自动向外发送告警。

### 数据保护与发布

- 联合备份数据库、检查点与应用文件，使用 SHA-256 清单验证；恢复只允许全新数据库和目录，避免覆盖在线数据。
- 发布固定已验证的镜像摘要，记录数据库兼容版本。`app.operations release` 同时用于发布与切回旧镜像，不自动迁移或降级数据库。
- 应用回退与数据库恢复分开处理；本地演练不替代异机恢复、生产容量和目标网络验收。
- 数据库与执行器保持受限网络访问，模型凭据、服务密钥及业务备份由目标环境单独管理。

命令、清单格式及恢复顺序见 [费用与运维](docs/README.md#费用与运维)。

## 开发与验证

### 单、双 Agent 对照进度

40 道题分别按单、双 Agent 和 RAG 开关生成 160 个任务。2026-12-11 的逐题评分快照有 160 个不同组合，汇总如下。每组分母均为 40，未执行的任务单列。

| 配置 | 已结束 | 待执行 | 通过规则评分 |
| --- | --- | --- | --- |
| 单 Agent，开 RAG | 33 | 7 | 12 |
| 双 Agent，开 RAG | 33 | 7 | 14 |
| 单 Agent，关 RAG | 33 | 7 | 14 |
| 双 Agent，关 RAG | 32 | 8 | 13 |

已结束的 131 项中，29 项状态为成功、102 项状态为失败。规则评分还检查预期拒绝等条件，不能用任务状态代替答案正确性。仅有 6 组满足同题、同 RAG、双方均成功且未重试，暂不能得出双 Agent 更优的结论。

[历史验收记录](docs/handoff.md#真实模型证据及当前中断) 另载 138 项已结束，和逐题快照有差异。以上采用可逐项复核的快照，未合并不同批次，未上传原始任务记录。

### 复核实验与业务接口测试

固定 40 个销售问题、计划和小型模拟表，Qwen-Plus 先计算两期指标，再由第二个角色独立复核首轮答案。两轮均通过 19/40，复核纠正 2 项也改错 2 项，平均多耗时 0.92 秒。仅考察给定计划后数值和拒绝判断，不等同完整 Agent 管线或历史 160 任务。运行 `python -m scripts.paired_review --run` 会产生 80 次计费请求。

同一题库中，程序计算在 31 个可算场景通过固定标准，9 个按预期拒绝。逐一将对比期合计调高 0.01 或复制分组，独立复核拦截 62/62 个变异结果。运行 `python -m pytest tests/test_sales_casebank.py -q` 可重放。

在 backend 目录运行 `python -m scripts.profile_datasets`，通过隔离 PostgreSQL schema 建立两个测试账户，验证跨账户列表隔离。在单数据集条件下，以 HTTPX ASGI 进程内请求测试登录后的 GET /api/v1/datasets，8 并发，预热 8 次后 400/400 条响应内容正确。154.85 请求/秒，P50 49.44 ms，P95 63.30 ms，未计真实网络和代理开销。

### 本地性能验证

2026-12-22，Windows 开发环境，PostgreSQL 18.7。服务启动后在 `backend` 目录运行
`python -m scripts.local_profile`（使用项目虚拟环境）。[脚本](backend/scripts/local_profile.py) 只读业务表，索引对照使用会话临时表。

| 项目 | 条件 | 结果 |
| --- | --- | --- |
| 就绪检查 `/ready` | 8 并发，预热 8 次后计 400 次 | 400 次就绪，438.62 请求/秒，P50 17.66 ms，P95 21.05 ms |
| 数据集列表 SQL | 同一连接，预热 1 次后查 50 次，每次返回 13 行 | P50 0.733 ms，P95 1.162 ms |

就绪检查执行 SELECT 1。SQL 只计单次列表查询及取回结果，不含登录、权限检查和网络接口。两项都不能代表模型回答速度或生产容量。

**索引对照实验**　按数据集列表的筛选与排序方式，在临时表生成 10 万行，分为 20 组，保留相同时间戳。
先建单列筛选索引，再增加对应 `(owner_id, created_at DESC, id ASC)` 的复合索引。仅投影 ID 和创建时间，取前 20 行。
每组预热一次，用 `EXPLAIN (ANALYZE, BUFFERS)` 采样 11 次，两次返回的行及顺序一致。
执行时间中位数从 2.013 ms 降至 0.022 ms，计划从 Sort 变为 Index Only Scan。
该结果只适用于本次合成数据和查询投影。业务表较小，未增加永久索引，实际部署前应复核完整查询及索引写入成本。

**回归验证**　后端默认测试 454 项通过、129 项跳过，前端 207 项通过。另启数据库模式运行分组、分析与协作专项测试，22 项通过。启用沙箱后单独通过 Worker 故障恢复测试（模拟模型响应）。测试集有重叠，不合并计数。新增空分组用例，计算和复核都排除空值，避免把缺失标签算进名为 None 的组。

后端在 `backend` 目录运行：

```powershell
uv run ruff check app migrations tests scripts executor.py executor_cleanup.py
uv run pytest -q
```

默认测试不启用真实数据库、Docker 或付费模型。先将 `DATABASE_URL` 指向已迁移的隔离测试数据库，再显式启用集成检查：

```powershell
$env:DATAPILOT_TEST_DATABASE = '1'
$env:DATAPILOT_TEST_SANDBOX = '1'
uv run pytest -q
uv run alembic check
```

前端在 `frontend` 目录运行：

```powershell
npm exec -- eslint .
npm run test:unit -- --run
npm run build
npm audit --registry=https://registry.npmjs.org
```

浏览器回归使用 Playwright 和真实 API。先将已迁移的独立数据库连接设置为 `E2E_DATABASE_URL`，再执行 `npx playwright install chromium` 与 `npm run test:e2e`；测试自行启动 `8010/5174`，不复用开发服务。

[CI 配置](.github/workflows/ci.yml) 包含后端检查、真实 PostgreSQL 边界、迁移差异、Docker 隔离、进程强杀恢复、依赖审计、前端行为与类型构建，以及真实 API 浏览器回归。具体版本以 [远端运行记录](https://github.com/YLJ109/DataPilot/actions) 为准。

真实模型验收通过 `backend/scripts/acceptance.py` 显式执行，使用独立数据库、合成资料和库外累计调用守卫。40 题离线计算、真实模型实验和专家语义评价分别记录；规则评分不能替代结论质量评定。完整模型对照当前仍有未执行任务，结果与恢复条件见 [验收记录](docs/handoff.md#真实模型证据及当前中断)。

## 项目结构

```text
backend/
  app/
    core/             配置、数据库、checkpoint 与公共 HTTP 设施
    modules/          账户、数据、知识、Agent、任务、验证、报告与评测
    operations.py     状态检查、联合备份、隔离恢复与镜像发布
    worker.py         独立分析 Worker 入口
  migrations/         保留历史的数据库迁移
  tests/              契约、业务、数据库、容器与恢复回归
  scripts/            显式真实模型验收入口
  executor.py         独立执行器
  executor_cleanup.py 自有超时容器回收
frontend/
  src/modules/        六业务模块及账户、设置
  src/shared/         公共请求、布局、组件与设计变量
  e2e/                真实 API 浏览器回归
demo/                 独立学习实验，共用一套 Demo 环境
docs/                 产品方案、运行、界面规范与实际验收
compose*.yaml         数据库与应用容器编排
```

## 安全与协作

- 资源权限、计划确认、计算校验和报告发布由服务端控制；不信任模型输出或前端传入的归属信息。
- `.env`、访问令牌、私钥、上传资料、数据库、备份与运行产物不进入版本库。示例和反馈仅使用合成或脱敏资料。
- 变更业务行为时同步服务契约、前端状态和必要回归；数据库升级保留迁移历史，不以重建现有数据代替迁移。
- 问题反馈请提供版本、复现步骤、预期与实际结果及脱敏日志。凭据、客户数据及安全问题通过维护者的非公开渠道处理。
- 本仓库尚未声明软件许可证；使用、修改或再分发前，应先与维护者确认授权范围。

## 文档索引

| 文档 | 用途 |
| --- | --- |
| [完整项目方案](docs/project-overview.md) | 产品范围、分析流程、模块边界与完整验收目标 |
| [运行与开发](docs/README.md) | 配置、服务启动、测试、容器部署、备份与发布 |
| [实际验收与待办](docs/handoff.md) | 已验证版本、真实模型结果、演练证据与未完成项 |
| [前端设计与交互](docs/frontend-design.md) | 桌面信息架构、组件、排版与状态规范 |
| [后端配置模板](backend/.env.example) | 环境变量与模型、执行、费用配置 |
| [持续集成](.github/workflows/ci.yml) | 自动检查入口与隔离验证流程 |
| [离线文档](docs/index.html) | 由 Markdown 生成的本地阅读入口 |
