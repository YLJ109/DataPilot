# DataPilot 运行与开发

本文为当前配置、启动、验证和运维入口。实际结果与未验收项见 [handoff.md](handoff.md)，产品范围以 [project-overview.md](project-overview.md) 为准；原编号教程保留作学习参考。

## 本地启动

Windows 本机已有开发环境时，打开 Docker Desktop，双击仓库根目录的 `start.cmd`。浏览器访问 [DataPilot](http://127.0.0.1:5174/login)。启动器使用 5174 前端、8001 API、8090 执行器和 15432 开发库，并运行文件解析及分析 Worker。默认领取启动后的新任务。旧描述统计误用于明确分组求和时，用户主动重试会创建新的待确认计划。关闭窗口或按 Ctrl+C 停止本次启动的服务。启动前已运行的数据库会保留。日志保存在 `backend/storage/launcher/`。

Codex 项目操作“启动接口”调用 `scripts/start-api.ps1`，固定进入当前仓库 backend，使用现有虚拟环境并监听 `http://127.0.0.1:8001`；Swagger 地址为 `/docs`。端口被占用时直接报错，不停止其他项目。先确保 PostgreSQL 已运行；该操作仅启动 API，不启动分析队列。手动启动可在项目根目录执行 `powershell.exe -NoProfile -ExecutionPolicy Bypass -File ./scripts/start-api.ps1`。下方手动命令中的 8000 为默认示例端口，使用项目按钮时以 8001 为准；前端代理须设置 `API_PROXY_URL=http://127.0.0.1:8001`。

使用现有 `backend/.venv` 和前端环境，不另建一套。以下命令在项目根目录执行；每个长期服务独立终端。根目录 `.env` 保存 PostgreSQL 密码，后端 `backend/.env` 参照 `.env.example` 配置，真实密钥不得提交。

```powershell
docker compose up -d postgres
cd backend
uv sync --locked
uv run alembic upgrade head
uv run uvicorn app.main:create_app --factory --host 127.0.0.1 --port 8000
```

当前开发数据库端口为 `15432`。不要覆盖已有数据库 URL 或重建数据卷。API 的 `WORKER_ENABLED=false`，API 启动本身不会调用模型。

文件上传后由解析 worker 保存画像，独立终端：

```powershell
cd backend
uv run python -m app.modules.datasets.worker
```

前端：

```powershell
cd frontend
npm ci
npm run dev -- --host 127.0.0.1
```

访问 `http://127.0.0.1:5173`。账户、上传和页面浏览不要求运行分析 worker。

侧栏“智能体对话”或 `/chat` 打开分析聊天入口；选择数据版本后发送问题，在同一对话补充和追问。消息与各轮报告持久保存，追问仍须重新确认计划；仅启动API时请求会排队，实际模型回复需要下面的分析worker。

对话历史每行可确认删除。删除仅移除历史入口，运行记录、已发布报告和看板仍保留，执行中的任务需要单独取消。

单表分组求和支持按合计升序或降序排列，最多 200 组。对空分组与无效数值计数排除，金额用 Decimal 汇总并用有理数独立复算。用户需确认分组、数值列和排序。

## 分析执行

模型平台使用阿里云百炼，分别配置聊天模型和 embedding。真实模型、索引及问答请求可能产生供应商费用；启动分析 Worker 前先检查目标数据库的待执行队列。真实模型验收的调用授权、结果和当前中断条件只维护在 handoff，不将历史次数作为当前可用额度。

先构建沙箱镜像：

```powershell
docker build -f backend/sandbox.Dockerfile -t datapilot-sandbox:local backend
```

为后端与执行器配置相同的随机 `EXECUTION_TOKEN`，至少 32 字符。后端通过 `backend/.env` 读取；执行器通过自身进程环境变量或被忽略的 `backend/.execution-token` 读取，不读取包含数据库或模型凭据的后端 `.env`。从 backend 目录启动：

```powershell
uv run uvicorn executor:app --host 127.0.0.1 --port 8090 --workers 1
```

确认模型配置和费用授权后，再启动分析 worker：

```powershell
uv run python -m app.worker
```

Windows 必须使用这个独立入口：PostgreSQL checkpoint 需要 Selector 事件循环；执行器继续使用默认事件循环以支持子进程。不要在 Windows API 内开启内嵌分析 worker。一个执行器进程管理启动/取消锁；需要扩容时先设计持久执行队列，不直接增加 Uvicorn worker 数。

分析 Worker 会定期登记心跳，聊天页面通过 `/api/v1/tasks/service-status` 显示执行服务是否可用。离线时保留请求与输入，不把排队显示为已开始分析。针对隔离验收，可使用 `python -m app.worker --created-after <带时区的ISO时间>` 限定新建任务和截止时间后主动重试产生的分组重规划版本；该过滤不改变全局并发与任务预算。

## 数据源、清洗与自动化

PostgreSQL 数据源默认拒绝连接。管理员在后端配置 `SOURCES_ALLOWED_HOSTS` 主机白名单及独立的 `SOURCES_ENCRYPTION_KEY`（Fernet 密钥），再通过数据源页面配置只读账户、数据库与允许的表。密码加密保存，不返回给浏览器或模型。默认要求 TLS；本地无 TLS 的独立合成测试库可显式选择关闭，不能照搬为生产配置。只读事务、查询时限、行数和大小上限同时生效，超限拒绝导入，不把截断数据标作完整快照。

数据清洗入口位于数据集详情：选择去除首尾空格、填充空值、日期标准化或去重规则，预览真实变化后确认。确认生成新版本并记录源版本与规则；旧版本不被覆盖。零值与缺失值分别处理。

业务看板组件默认绑定固定报告，也可显式跟随由该报告建立的工作流。跟随仅显示该工作流最新成功且当前有效的双重复核报告；新运行失败或排队时保留上次成功，尚无成功则显示不可用，不把初始模板报告当作新结果。最新成功报告失效或缺少趋势时明确提示，不静默回退。刷新只读取结果，不触发分析。分析工作流保存成功且已确认的模板，默认固定数据版本；无关联表的通用分析或启用滚动期间的销售分析，可显式选择每次使用同数据集最新ready版本。每次派发先冻结实际版本，恢复不改选；字段变化不匹配时拒绝执行，不自动猜测替换。启用定时或手动运行都需要明确授权。修改配置后重新授权，暂停不撤销已经接受的运行。调度器独立启动：

```powershell
cd backend
uv run python -m app.modules.workflows.worker
```

无关联表的销售与通用分析还可选择“刷新外部来源”：沿用原报告已确认的 PostgreSQL 只读 SQL、表白名单和权限，每次运行生成新快照；同次运行重试复用快照，不覆盖原版本。SQL（包括 WHERE 中的日期）保持原样，不自动改写，查询范围须覆盖后续分析期间。来源撤权、字段变化或刷新失败时停止，不创建分析任务。

无关联表的销售分析可按最近 N 个完整日、周或月与之前 N 个完整单位比较，N 为 1–24，时区支持 Asia/Shanghai 与 UTC，周从周一开始。日期在接受运行时冻结，延迟派发与重试不漂移；运行历史显示实际版本与期间。改变配置后默认暂停并撤销授权，须重新启用。通用分析与关联分析暂不支持该滚动比较。

调度器建立并批准授权范围内的任务，实际执行仍依赖分析 Worker；真实模型验收状态见 handoff。

### 团队与共享报告

侧栏“团队”可创建或选择已加入的团队。所有者管理管理员，管理员管理普通成员；所有者不能直接退出、移除或降级。邀请链接7天有效、单次使用，仅生成时显示，请手动复制给受邀人。链接使用fragment，前端立即清除地址并只在内存保留，登录后仍须预览并主动接受；刷新丢失时重新打开原链接。不发送邮件，也不把注册邮箱视为已验证的企业身份。

成员可把本人当前有效、成功且已通过双重复核的报告分享到团队。共享包含标题、结论正文及汇总数据，分享人须确认正文范围；不附原始SQL、知识证据附件或异常明细行，也不开放数据、任务、聊天或复跑权限。读取和JSON导出均实时核对成员与报告有效性，撤销或移除立即阻断后续访问；已下载副本无法远程收回。团队管理人员可查看最近100条团队操作记录；这不代表全系统业务审计或SSO已实现。

### JSON依赖兼容修复

当前LangGraph等传递依赖仍引用orjson。2026-12-11审计发现其上游未修复漏洞，项目按[维护方迁移说明](https://github.com/trailofbits/meteorjson)使用`meteorjson[orjson]`官方兼容包，并通过uv排除原orjson发行包；不通过忽略漏洞编号放行。新鲜进程导入、历史checkpoint读取、跨进程读写和worker中断恢复均需回归。该临时兼容包维护截至2027-05-31，须在此前评估上游依赖迁移或其他长期序列化方案；uv排除配置不可单独删除后仍称已修复。

工作流：选择已解析数据版本、可选关联表与已审核知识 → 提问 → 补充澄清 → 保存并确认指定计划版本 → 计算和复核 → 报告。计划修改未保存时不能确认。报告包含金额、变化分解、引用和验证结果；知识失效后禁止继续导出旧报告。

## 费用与运维

`backend/.env.example` 增加 `CHAT_INPUT_PRICE`、`CHAT_OUTPUT_PRICE`、`EMBEDDING_INPUT_PRICE`，单位人民币/百万token，须按真实模型、区域与档位填写；不内置供应商价格。对话资料弹窗可设置累计金额上限，包含追问与重试。调用前按输入上界及输出上限预留，收到供应商用量后按价格快照结算；缺失用量或模型不匹配时保留预留并显示未知。缓存命中量保留但暂按完整输入价格计算，不冒称供应商发票金额。知识库独立问答与索引不属于某个分析任务的金额预算。

执行器每30秒检查自有容器，绝对寿命超过180秒回收，包括可识别的旧版任务容器；正常执行仍为60秒硬超时。`/health` 需要服务身份，检查 Docker 与清理循环。任务使用量、费用和公开事件在运行详情查看；API 响应包含 `X-Request-ID`，请求日志仅记录路由模板、状态和耗时。

在 backend 目录运行只读检查：

```powershell
uv run python -m app.operations status
```

输出队列、超时租约、最近失败、解析/索引状态、文件容量及执行器健康。正常退出0，发现告警退出2；可由企业现有定时任务采集 JSON 与退出码接入告警。已有排队任务可能触发 delayed，不应仅为清除告警而执行未经确认的付费任务。

联合快照必须先停止 API、分析和解析 worker，确认没有资料索引请求，再执行；完成后恢复所需服务：

```powershell
uv run python -m app.operations snapshot --container datapilot-dev-postgres-1 --output G:/Backups/datapilot-20261210 --quiesced
uv run python -m app.operations restore --container datapilot-dev-postgres-1 --source G:/Backups/datapilot-20261210 --database datapilot_restore_check --storage G:/Restore/datapilot-check
```

快照包含整个数据库（含 checkpoint）及应用文件，使用 SHA-256 清单验证；失败不会写完整清单。恢复仅允许全新的 `datapilot_restore_` 数据库与文件目录，拒绝覆盖现有数据库或目录。快照含私人数据，应放在企业加密存储，单独控制访问与保留期；不把模型密钥及环境文件混进备份。不要仅凭备份命令成功宣称异机容灾完成。

发布与回退使用同一个运维入口：

```powershell
uv run python -m app.operations release --manifest G:/Releases/current.json --compose ../compose.yaml --compose ../compose.app.yaml
```

发布清单包含 `version`、`database_heads`（镜像经验证兼容的 Alembic head 数组）和 `images`，后者必须列出 api/worker/dataset_worker/executor/web 的 `仓库@sha256:摘要`，API 与两个 worker 必须相同。镜像需提前拉取并完成联合备份；命令校验当前数据库版本后仅切换镜像并等待健康，不自动迁移或降级数据库。回退传旧版兼容清单。健康失败返回错误，保留实际状态供排查，不自动猜测旧版本。远端发布、告警渠道与异机恢复仍需在实际环境演练。

## 测试

默认测试不连接真实数据库或 Docker：

```powershell
cd backend
uv run ruff check app tests migrations scripts executor.py executor_cleanup.py
uv run pytest -q
```

本地集成测试使用事务回滚和临时目录；显式启用数据库与实际 Docker：

```powershell
$env:DATAPILOT_TEST_DATABASE='1'
$env:DATAPILOT_TEST_SANDBOX='1'
uv run pytest -q
uv run alembic check
```

前端：`npm run test:unit -- --run`、`npm run build`、`npm exec -- eslint .`。框架测试使用可控模型替身，不计入真实模型质量验证。

浏览器回归使用 Playwright 与真实 API，必须先迁移独立验收数据库，将其连接地址设置为 `E2E_DATABASE_URL`，在前端执行 `npx playwright install chromium`、`npm run test:e2e`。测试自行启动8010/5174，不复用开发服务；覆盖登录、资料创建与持久化、桌面对齐、退出和跨账户隔离。不要把开发数据库用于浏览器回归。

显式付费验收入口为后端 `python -m scripts.acceptance --state <库外结果目录> --guard <库外累计授权文件>`，仅接受名称含 acceptance 的独立数据库，按已保存的任务ID恢复，不领取开发队列。默认跳过已结束任务；`--retry-infrastructure` 仅重试连接或服务故障，`--retry-failed` 才重试其他失败。每次供应商发送（包括失败）先记次数，达到累计授权上限停止；计数文件只允许一个验收进程使用。正确拒绝和模型/网络失败分开评分，不更改旧结果来获得通过率。

依赖安全检查：后端 `uv export --locked --no-dev --no-hashes --no-emit-project --output-file <临时文件>` 后执行 `uvx pip-audit==2.10.1 --disable-pip --no-deps -r <临时文件>`；前端 `npm audit --registry=https://registry.npmjs.org`。前端仅对开发工具 js-beautify 的 editorconfig/glob 设置安全版本覆盖，上游更新后再移除，不能使用 `audit fix --force` 盲目改动产品依赖。

## 容器部署

`compose.app.yaml` 与原 `compose.yaml` 叠加，包含 API、分析 worker、文件解析 worker、独立执行器与 Web。先设置 `DEPLOY_DATABASE_URL`（主机名 postgres、端口 5432）、`EXECUTION_TOKEN`，并核对 `backend/.env` 中生产环境和可信域名。TLS 在外部代理终止；生产 Cookie 仅通过 HTTPS 使用。只有 executor 挂载 Docker socket，其主机权限很高，必须部署在专用受控环境。

**已有本地上传文件不会自动进入新的 application_storage 卷。** 使用现有项目数据时，先备份数据库和完整 backend/storage，再将 API、两个 worker 的存储卷统一改为 `./backend/storage:/app/storage`，设置 `STORAGE_DIR=/app/storage`，验证文件归属、数量及哈希；不能只迁数据库。不要执行 `docker compose down -v`。

```powershell
docker compose -f compose.yaml -f compose.app.yaml build
docker compose -f compose.yaml -f compose.app.yaml run --rm api alembic upgrade head
docker compose -f compose.yaml -f compose.app.yaml up -d
```

新环境在空卷启动前仍需单独构建上述沙箱镜像。Web 默认只绑定 `127.0.0.1:8080`，不自动对公网发布。本轮未执行生产部署。

新增迁移保留原历史，禁止通过 downgrade 删除分析/报告数据。回退应先停止接收新任务并排空运行任务，使用兼容旧字段的应用版本；数据库回退通过隔离恢复备份验证后切换，不能直接覆盖在线数据库。本轮备份位置及是否演练以 handoff 为准。

## 文档维护

- 产品目标：project-overview.md；前端标准：frontend-design.md。
- 真实进度、测试和限制：handoff.md；授权和偏好：../AGENTS.md、../USERS.md。
- 01-setup.md、02-identity-data.md 保留学习过程，发生冲突以本页当前运行说明为准。
- 修改 Markdown 后在 backend 执行 `uv run python ../docs/render_docs.py`，不手改 index.html。


## 企业级运行约束

现有模块化单体继续使用 PostgreSQL、LangChain create_agent 与已定前端栈，不额外引入 Redis 队列或微服务。任务表负责持久队列，执行器独立管理 Docker。

默认 `USER_MAX_OPEN_TASKS=300`、`USER_MAX_RUNNING_TASKS=2`、`GLOBAL_MAX_RUNNING_TASKS=8`、`TASK_RUN_TIMEOUT_SECONDS=900`；未完成任务包含等待确认的任务，取消和幂等重试不绕过服务器状态校验。执行租约接管会清理旧代容器，旧执行代号不能重新启动。

销售计算支持销售额、净销售额、订单数、客单价、退款额与退款率，最多三个维度及日/周/月趋势。订单跨日期或分组时拒绝产生含糊的去重订单口径，需要先调整数据粒度。退款按订单日期归属，未实现退款发生期分析。

知识库支持搜索、重命名、上传新版本、归档及恢复；归档停用索引，恢复后需重新构建。新迁移 `f9e50c62d38f` 只增加归档时间。旧数据画像保留，新的唯一值、重复行及日期范围仅在重新解析后生成；唯一值统计达到内存上限时显示下界而不冒充精确计数。

评测页面支持累计多题、JSON 导入导出和逐项规则评分；标准答案不传给模型。最低引用数、预期数值和禁止结论属于可复查规则，不代表专家语义质量评分已完成。模型用量在供应商返回 token 信息时累计，缺失用量标记不完整，未配置价格时费用保持未知。

销售与通用分析共用评测流程。通用题目使用`AnalyticsPlan`，不要求销售基期金额，但必须冻结非空`expected_results`或明确预期拒绝；目前仅统计主表，不接受关联表绑定。结果路径支持旧点路径和JSON Pointer：如`forecast.0.value`、`/columns/净额.CNY/mean`；字段名中的`/`写为`~1`，`~`写为`~0`。标准允许数值字符串、整数、布尔及null，布尔不会与0/1混同，缺失字段也不会当作null通过。标准仅匹配标量；数组路径须使用非负、无前导零的下标。

同题同RAG的配对统计同时展示单独通过、双独通过、同过与同未过，包含正确拒绝；明确基础设施失败和用户取消单列，不归为质量胜负。分母来自冻结题集的预期组合，未完成、缺一方和两方均未创建的配对仍保留。耗时只统计无重试且两方成功、均有时长记录的配对，单独展示其覆盖率，不把局部成功样本当总体提速结论。

画像和分析现共用 CSV/XLSX 读取规则。新画像为 `tabular-v3`：Excel 午夜日期输出纯日期，非午夜保留时间；历史画像不会自动改写。


## 本轮验收与健康检查

`GET /health`只表示API进程可响应，`GET /ready`检查数据库且在不可用时返回503，不暴露连接信息。它们不代表模型、沙箱和整条业务链已通过。

程序销售验收资料：`backend/tests/fixtures/evaluations/sales.csv`、`sales_cases.json`，配套执行 `uv run pytest -q tests/test_sales_casebank.py`。40例包含成功和应拒绝的标准，不是绑定实际资源UUID的可直接导入模型题集；模型实验需要先上传数据、冻结实际版本并另行核对题目。不能据此生成假的模型正确率或费用结论。

付费验收前可先准备独立实验身份，不连接数据库、不读取授权计数、不发送模型请求。在backend中运行`uv run python -m scripts.acceptance --database datapilot_acceptance_new --state G:/AIMem-Recovery/datapilot-acceptance-new --prepare-only`；请替换为自己的库外新目录和实验库名，库名只使用字母、数字和下划线；验收连接需显式指定主机、端口和用户，DSN query仅接受白名单ssl模式，目标覆盖和未知参数会被拒绝。随后正式运行仍需提供`--guard`，先核对冻结身份再获取守卫。身份包括Git提交与工作树摘要、资料和锁文件哈希、模型非密配置、协议和目标库。代码、资料或配置变化后必须用新目录；旧结果缺少身份时直接拒绝，不补写或混入新实验。准备成功只表示身份已冻结，数据库和真实业务尚未验收。

真实成功报告在测试账户中，报告ID与授权调用记录见handoff。任务worker会处理所有可领取任务并可能产生模型费用；本轮未替用户启动通用分析worker。已有排队任务保留，不能为通过测试清空队列。

本轮数据库快照已经恢复到独立本地恢复库，但上传文件未做异机恢复；生产迁移/回退仍须在目标环境单独验证。当前状态不等于已经上线。
