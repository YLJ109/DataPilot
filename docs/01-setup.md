# 第一段：工程与依赖

**当前进行 1.7：Axios 前端接线与后端基线复查。1.1–1.6 原实现用户反馈通过；本轮调整已写，真实联调与前端构建待验收。** 不写 health 小实验，不提前装完整 AI 技术栈；完整业务范围见 [项目方案](project-overview.md)。

命令供你在 PowerShell 执行；助手没有替你创建 backend/frontend、下载 Python 或安装依赖。

## 1.1.1 这一步要学会什么

| 等级 | 本步内容 | 怎么判断完成 |
|---|---|---|
| **A 必须掌握** | 项目依赖、锁文件、虚拟环境和解释器版本各管什么 | 能说明换电脑如何恢复、为何不共享 Demo 环境 |
| **B 理解后可复制** | uv 初始化、添加依赖、忽略规则和检查命令 | 能在正确目录执行，并识别文件是否生成 |
| **C 了解即可** | uv 依赖求解和缓存内部实现 | 暂时不用读源码 |

依赖安装命令可以复制，不用靠手敲记住；项目核心代码到对应小节由你手写。完整等级约定见 [USERS.md](../USERS.md)。

## 1.1.2 先确定解释器，不使用预览版

2026-12-07 读取到本机：uv 0.13.8、默认 Python 3.12.0、Node v24.22.0、npm 11.19.1；另有 Python 3.16.0a2。这里只验证了版本查询，没有验证正式工程依赖。

正式后端先选择 **普通 CPython 3.14 分支**，不使用 3.16 alpha，也不切换自由线程构建。理由是 3.14 仍处于 bugfix 维护期，作为新项目的稳定基线；这不是“当前最新 Python”的声明，3.15 也已发布。完整依赖组合仍需逐步安装、锁定和实测。[Python 官方版本状态](https://devguide.python.org/versions/)

**B · 可以复制。** 在项目根目录打开新 PowerShell；若提示符还显示 Demo 环境，可先执行 `deactivate`（只有已激活时执行）。

```powershell
Set-Location G:\PracticalProject\DataPilot
uv --version
uv python list --only-installed
uv python install 3.14
```

最后一条由你下载并安装 3.14 当前补丁版；已安装可跳过。不会改 Demo 的虚拟环境。安装失败先解决网络/权限等实际报错，不把正式项目切到预览解释器来绕过。

## 1.1.3 创建最小依赖配置

**B · 可以复制，仍在项目根目录。** 如果 `backend/pyproject.toml` 已存在，不重复初始化，先查看实际内容。

```powershell
uv init --bare --no-package --vcs none --no-workspace --name datapilot-backend --python 3.14 backend
Set-Location backend
uv python pin 3.14
```

| 参数 | 含义 |
|---|---|
| --bare | 只创建最小 pyproject.toml，不生成演示源码和 README |
| --no-package | 暂时不配置发布 Python 包的构建系统 |
| --vcs none | 不在 backend 内额外初始化 Git 仓库 |
| --no-workspace | 不自动加入父目录的 uv workspace |
| --name | 设置项目名 datapilot-backend |
| --python 3.14 | 初始化时选择 3.14 解释器分支 |
| python pin 3.14 | 生成 .python-version，后续 uv 操作优先使用该分支 |

`--bare` 本身不会创建 `.python-version`，所以单独执行 pin。命令选项已对照本机 uv 帮助与 [官方 CLI](https://docs.astral.sh/uv/reference/cli/) 核对。

**A · 理解后自己改一行。** 打开生成的 `backend/pyproject.toml`，将 `requires-python` 设为：

```toml
requires-python = ">=3.14,<3.15"
```

意思是这个阶段只声明支持 3.14；测试更多分支后再扩范围。`.python-version` 决定本机选哪个解释器，`requires-python` 声明项目允许哪些版本，二者职责不同。

## 1.1.4 只安装马上用到的依赖

**B · 可以复制。在 backend 目录执行。**

```powershell
uv add fastapi "uvicorn[standard]" pydantic-settings
uv add --dev pytest httpx ruff
```

| 包 | 接下来做什么 |
|---|---|
| fastapi | 定义 HTTP API、校验请求并生成接口描述 |
| uvicorn[standard] | 启动 ASGI 服务；standard 是一组常用附加依赖 |
| pydantic-settings | 读取并校验环境配置 |
| pytest | 验证业务和接口行为 |
| httpx | HTTP 客户端，后续用于接口测试 |
| ruff | 检查代码风格和常见静态问题 |

前一行是运行依赖，后一行是开发依赖。`uv add` 会更新声明、锁文件和项目环境。暂不安装 Pandas、数据库驱动、LangChain/LangGraph 和 embedding 包，到使用的小节再添加。这样不是删功能，而是每次知道为什么增加这个依赖。

## 1.1.5 四个文件的关系必须掌握

| 文件/目录 | 作用 | 提交到 Git？ |
|---|---|---|
| pyproject.toml | 项目元信息、Python 范围和直接依赖声明 | 是 |
| uv.lock | 解析后的依赖版本及解析信息，团队和 CI 据此恢复 | 是 |
| .python-version | 本地选择的 Python 分支 | 是 |
| .venv/ | 实际解释器环境和已安装包，可重建 | 否 |

本步 `.python-version` 固定的是 3.14 分支，不是精确补丁号。验收记录实际补丁号；CI 和容器阶段再固定对应运行时/镜像身份。`uv.lock` 不会替你锁定操作系统、Python 补丁或 Docker 镜像。

日常只记住：

```powershell
uv add 包名
uv sync --locked
uv run --locked python 文件名.py
```

新增依赖用 add；按现有声明和锁文件恢复用 sync；在项目环境运行用 run。`--locked` 要求锁文件与声明一致，不允许静默更新锁文件；不代表禁止安装锁定依赖。修改了声明而锁文件不匹配时，先检查变更，再有意执行 `uv lock` 更新，不能删掉 `--locked` 掩盖问题。

不要手写 uv.lock，也不通过临时 pip 安装绕开依赖声明。以上行为依据 [uv 项目指南](https://docs.astral.sh/uv/guides/projects/)；文件关系需要掌握，解析算法暂时了解即可。

## 1.1.6 合并忽略规则

**B · 可复制到项目根目录 `.gitignore`。** 有原文件则合并，不覆盖原有有效条目。

```gitignore
# 本地环境、依赖与缓存
.venv/
__pycache__/
.pytest_cache/
.ruff_cache/
node_modules/
dist/
*.log

# 本地配置与私有运行资料
.env
.env.*
!.env.example
.idea/
backend/var/
demo/**/*.db
demo/**/*.db-*
demo/**/output/
```

后续正式上传、结果和临时执行文件统一放受控运行目录，开发默认预留 `backend/var/`，本步不用创建。不要通配忽略所有 CSV/JSON：经核实可公开的合成测试样本需要纳入版本控制，私有业务资料则放受控运行目录。其他路径的私有文件需要实际核对，不能以为一份忽略文件保护了所有数据。

这个步骤不需要真实模型密钥，不创建有值的 `.env`。添加忽略规则不会删除已被 Git 跟踪的内容；首次提交前仍需检查。助手不会替你提交或推送。

## 1.1.7 运行检查，到这里就停

**B · 在 backend 目录执行：**

```powershell
uv sync --locked
uv run --locked python -c "import sys; import fastapi, uvicorn, pydantic_settings; print(sys.version); print(sys.executable); print('依赖导入成功')"
uv run --locked ruff --version
uv run --locked pytest --version
```

预期：Python 是 3.14.x；解释器路径位于 `DataPilot\backend\.venv\Scripts\python.exe`；打印“依赖导入成功”；工具能打印版本。尚未创建业务测试，`pytest --version` 仅检查工具可用，不等于测试通过。

你执行完应看到：

```text
backend/
  .python-version
  pyproject.toml
  uv.lock
  .venv/
```

这里只列你的操作预期产物，助手没有生成这些文件。正式后端只用一个 backend/.venv；此前所有 Demo 继续共用 demo/.venv；后续前端 node_modules 属于另一套语言工具，不是又建 Python 环境。

**验收：** 四个产物存在、锁定同步成功、解释器路径正确、依赖能导入。把最后检查输出发来即可，不用发送完整环境变量或密钥。

常见问题：提示不匹配的活动环境时先退出 Demo 环境，不加 `--active` 强行共用；锁文件冲突时核对 pyproject 的变更；包没有匹配发行版时保留错误定位对应依赖，不擅自退回另一套架构。

**下一节：1.2 前端依赖与 Vue/TypeScript 初始化，见下文。**


## 1.2.1 前端初始化：B，可复制

本节一次完成创建、安装、启动和构建检查。用户执行命令，助手没有创建或改写 frontend 源码。

在项目根目录打开 PowerShell，不在 backend 或 demo 内创建前端。已存在 frontend/package.json 时先看现有内容，不覆盖重建。

```powershell
Set-Location G:\PracticalProject\DataPilot
node --version
npm --version
npm create vue@latest frontend
```

这是 Vue 官方创建器，使用 Vue + Vite。先前读取到的本机 Node v24.22.0 满足当前官方要求；以本次终端与创建器提示为准。`@latest` 是执行时创建器版本，不是 2026 年 11 月的固定快照；本次生成版本要记录到锁文件。[Vue 官方快速开始](https://vuejs.org/guide/quick-start.html)

若提示下载 create-vue，输入 y。选择功能时按下表；多选界面通常用空格勾选、Enter 确认，逐项提问则选 Yes/No，界面文案可能变化。

| 功能 | 选择 | 项目用途 |
|---|---|---|
| TypeScript | Yes | 给接口数据、状态和组件参数加类型 |
| JSX | No | 使用 Vue template，不引入第二种视图写法 |
| Vue Router | Yes | 工作台、数据集、知识库、报告等页面导航 |
| Pinia | Yes | 后续管理会话等需要跨页面共享的状态 |
| Vitest | Yes | 后续验证前端逻辑与组件行为 |
| 端到端测试 E2E | 暂不选择 | 浏览器业务流程成形后接入，完整交付仍要做 |
| ESLint | Yes | 检查前端代码常见问题 |
| Prettier | Yes | 统一代码格式 |
| 额外实验功能/DevTools | 暂不选择 | 当前先用基础工程 |

勾选工具只完成准备，不代表路由、共享状态或测试已经完成。没有出现的选项不自行安装同名未知工具，保留实际提示再对照。

## 1.2.2 安装依赖并启动：B，可复制

```powershell
Set-Location G:\PracticalProject\DataPilot\frontend
npm install
npm run dev
```

打开终端输出的 Local 地址，看到 Vue 初始页面即可。默认页是创建器生成的开发起点，不是 DataPilot 最终界面，暂时不用清理它或做装饰。

`npm run dev` 持续占用当前终端是正常现象；它在运行开发服务器。下面的检查可以另开终端执行，或用 Ctrl+C 停止自己刚启动的开发服务器后执行。

## 1.2.3 文件与命令：A，掌握关系

| 文件/目录 | 作用 | 提交 Git？ |
|---|---|---|
| package.json | 项目依赖和 scripts 命令定义 | 是 |
| package-lock.json | 锁定 npm 依赖解析结果 | 是 |
| node_modules/ | 实际安装的前端依赖，可重建 | 否 |
| src/ | 前端源码，之后由用户逐步写业务 | 是 |
| vite.config.ts | 开发服务器与构建配置 | 是 |
| dist/ | 构建产物 | 通常不提交源码仓库 |

前端不使用 Python 虚拟环境。正式后端只有 backend/.venv，前端依赖在 frontend/node_modules，原有实验继续共用 demo/.venv。

首次生成工程用 `npm install` 创建锁文件；新增依赖用 `npm install 包名`，开发依赖用 `npm install -D 包名`。恢复已有工程和 CI 使用 `npm ci`：要求 package.json 与锁文件匹配，重建 node_modules，不自动更新锁文件。知道区别即可，刚 install 完不用马上再 ci 一遍。[npm ci 官方说明](https://docs.npmjs.com/cli/v11/commands/npm-ci/)

`npm run dev` 的 dev 是 package.json 的 scripts 中定义的名称，并不是任意前端项目都天然有这条命令。Vite 负责开发/打包，Vue 负责界面，TypeScript 提供开发时类型检查；API 返回内容仍需实际处理，类型声明不自动验证服务器数据。

C 级暂时了解：Vite 内部打包过程、依赖求解算法；目前不展开源码。

## 1.2.4 构建检查与完成条件：B，可复制

在另一个 PowerShell 中执行：

```powershell
Set-Location G:\PracticalProject\DataPilot\frontend
npm run
npm run build
```

第一条 npm 命令列出项目已有 scripts；第二条执行构建。检查是否包含 type-check，以及 build 是否调用它；若有独立 type-check 且 build 未包含，可补 `npm run type-check`。以生成的 package.json 为准，不猜测不存在的命令。

验收条件：能打开初始页面、package-lock.json 已生成、构建成功产生 dist/。这只能证明前端工程可启动/构建，不表示 DataPilot 业务或前后端联通已经实现。

把功能选择和最后的构建输出反馈即可；有报错保留原文，不反复强制安装。若出现新增未知选项，先对照它实际提供的工具，不为了凑清单扩大技术栈。

下一节 1.3：后端配置管理与应用入口，开始手写正式项目代码，再接数据库与前后端联通。


## 1.3.1 本节目标与文件

本节写正式后端的配置类和应用工厂，并验证合法配置能启动、非法配置被拒绝。本节用户已授权助手创建目录、空 Python 文件和环境配置；config.py/main.py 的代码仍由用户手写，助手不运行服务。

A：配置如何读取/校验、为什么用应用工厂。B：.env 模板、忽略条目和启动命令可复制。C：ASGI 内部协议和配置库源码暂时了解用途即可。

已创建 backend/app/__init__.py、app/core/config.py、app/main.py（三个空文件）以及 .env.example、.env。只准备本节文件，不生成其余模块。

## 1.3.2 配置模板：B，可复制

backend/.env.example 与 backend/.env 已写入以下非敏感配置；后续由用户修改。

```dotenv
APP_NAME=DataPilot
ENVIRONMENT=development
```

.example 是无敏感值的模板，.env 是本机实际配置。当前不需要模型密钥或数据库密码。根目录 .gitignore 已加入以下忽略条目；没有初始化、提交或推送 Git：

```gitignore
.env
.env.*
!.env.example
.venv/
node_modules/
dist/
__pycache__/
```

## 1.3.3 配置类：A，自己写

文件：backend/app/core/config.py。

```python
from pathlib import Path
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict

# config.py 位于 backend/app，向上两层就是 backend
BACKEND_DIR = Path(__file__).resolve().parents[1]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=BACKEND_DIR / ".env",
        env_file_encoding="utf-8",
        extra="forbid",  # .env 中出现未声明的配置就报错
    )

    app_name: str = "DataPilot"
    environment: Literal["development", "test", "production"] = "development"
```

BaseSettings 负责从配置源加载值并校验类型；SettingsConfigDict 设置读取方式。Path(__file__) 从当前文件计算路径，所以 .env 定位不依赖终端在哪个目录。parents[0] 是 app，parents[1] 是 backend。

本项目不设置 env_prefix；默认不区分字段名大小写，因此 APP_NAME 对应 app_name，ENVIRONMENT 对应 environment。Literal 限制三个合法值，不能把 development 拼成 develop。extra="forbid" 拒绝 .env 中未声明字段；它并不检查操作系统里所有不相关环境变量的名字。

本例没有显式构造参数，读取优先级是系统环境变量高于 .env，高于字段默认值。修改 .env 不一定让开发服务器自动重载，验证时明确重启自己刚启动的服务。[Pydantic Settings 官方说明](https://docs.pydantic.dev/latest/concepts/pydantic_settings/)

## 1.3.4 应用工厂：A，自己写

文件：backend/app/main.py。

```python
from fastapi import FastAPI

from app.core.config import Settings


def create_app() -> FastAPI:
    # 创建应用时读取并校验配置；配置错误就不启动
    settings = Settings()
    show_docs = settings.environment != "production"

    return FastAPI(
        title=settings.app_name,
        docs_url="/docs" if show_docs else None,
        redoc_url=None,
        openapi_url="/openapi.json" if show_docs else None,
    )
```

create_app 的职责是创建一个配置明确的应用实例，称作应用工厂。以后测试可以创建独立实例，业务模块路由在这里组装；不要把数据库访问和 Agent 业务全部塞到入口中。

这里没有在模块导入时构造全局 app，所以下面使用 --factory。接口文档只在非 production 环境开放；隐藏文档不是权限控制，后续仍要实现认证和服务端授权。当前没有业务路由，/docs 显示没有操作项是正常的。

## 1.3.5 启动与配置校验

B：在 backend 目录执行，使用已锁定环境，不额外安装包。

```powershell
Set-Location G:\PracticalProject\DataPilot\backend
uv run --locked uvicorn app.main:create_app --factory --reload --host 127.0.0.1 --port 8000
```

app.main 是模块路径，冒号后是函数名；--factory 调用函数取得应用；--reload 用于开发时源码修改重载。打开 http://127.0.0.1:8000/docs，预期显示 DataPilot 标题；根路径 / 没有业务路由，返回 404 正常。

只检查一次失败分支：停止自己刚启动的服务，将 .env 的 ENVIRONMENT 临时改成 develop 后重新启动，应看到 ValidationError，应用无法完成启动。然后改回 development 并重新启动。若系统已设置同名变量，它会优先于 .env，需先核对该变量，不能据此误判校验无效。

不要为通过检查删掉 Literal 或改成随意字符串。本节只验证配置与入口，不代表数据库或业务功能完成。反馈启动结果；下一节连接 PostgreSQL 并建立迁移基础，到时再加入相应依赖。


## 1.4.1 本节：PostgreSQL 与异步连接

1.3 应用启动已获用户反馈；本次读取 main.py 确认 /openapi.json 路径已修正。但实际 config.py 仍有 env_prefix="DATAPILOT_"，用户先删除这一行，保持 APP_NAME、ENVIRONMENT、DATABASE_URL 的无前缀约定。负向配置检查未收到独立结果，不冒称已验收。

本节完成本地 PostgreSQL 启动、数据库依赖、连接引擎和生命周期管理。数据库环境与文件均由用户创建，助手不启动 Docker、不安装依赖、不写业务源码。Alembic 迁移放下一完整小节，不在应用启动时自动建业务表。

B：Compose 和环境配置可复制。A：连接池、异步等待、lifespan 启动/释放顺序需要理解并手写。C：数据库驱动协议和池内部算法暂时了解。

## 1.4.2 本地数据库：B，可复制

在项目根目录新建 compose.yaml：

```yaml
name: datapilot-dev
services:
  postgres:
    image: postgres:18
    environment:
      POSTGRES_DB: datapilot
      POSTGRES_USER: datapilot
      POSTGRES_PASSWORD: ${POSTGRES_PASSWORD:?请在根目录.env设置数据库密码}
    ports:
      - "127.0.0.1:5432:5432"
    volumes:
      - postgres_data:/var/lib/postgresql
    healthcheck:
      test: ["CMD-SHELL", "pg_isready -U datapilot -d datapilot"]
      interval: 5s
      timeout: 3s
      retries: 10
volumes:
  postgres_data:
```

根目录 .env 新增下面这项，先将占位值改成自己设置的本地密码，本节用字母数字组合便于填写连接 URL：

```dotenv
POSTGRES_PASSWORD=replace_with_your_local_password
```

根目录 .env 供 Docker Compose 替换变量，backend/.env 供后端读取，两者用途不同。不要把 POSTGRES_PASSWORD 放进 backend/.env，否则当前 extra="forbid" 会拒绝未声明字段。根目录 .env.example 只保存占位值，不保存实际密码。

此配置只用于本机开发，端口绑定 127.0.0.1。POSTGRES_USER 会建立初始化管理员；后续正式部署前须分开迁移与应用运行角色，不把这套权限当生产授权模型。

这里固定 18 主版本，不使用会跨主版本漂移的 latest；补丁和镜像 digest 在交付阶段锁定。PostgreSQL 18 官方镜像的数据卷目标为 /var/lib/postgresql，与 17 及以前的常见配置不同。[官方镜像说明](https://hub.docker.com/_/postgres)

用户先启动 Docker Desktop 的 Linux 引擎，再在根目录执行：

```powershell
Set-Location G:\PracticalProject\DataPilot
docker compose up -d postgres
docker compose ps
```

健康状态可能先是 starting，稍后查看应为 healthy。若失败查看 `docker compose logs --tail 50 postgres`。端口占用时先查占用来源，不停止不相关服务；若改宿主端口，后端 URL 同步修改。

卷保存数据库，普通容器重建不等于清空数据。已有卷的密码不会因修改初始化环境变量而自动变化；不要通过删除卷来处理认证错误。

## 1.4.3 依赖和连接配置

B：在 backend 执行：

```powershell
Set-Location G:\PracticalProject\DataPilot\backend
uv add "sqlalchemy[asyncio]>=2.1,<2.2" asyncpg pydantic
```

SQLAlchemy 管理连接与后续数据库访问，asyncpg 是异步 PostgreSQL 驱动，pydantic 现在作为直接使用 SecretStr 的依赖明确声明。asyncio extra 带入所需异步桥接依赖，准确版本由 uv.lock 记录。[SQLAlchemy 异步接口](https://docs.sqlalchemy.org/en/21/orm/extensions/asyncio.html) · [asyncpg 项目说明](https://pypi.org/project/asyncpg/)

backend/.env 保留已有两项，再添加下面一行，并把占位密码替换为根目录 .env 中相同的值：

```dotenv
DATABASE_URL=postgresql+asyncpg://datapilot:replace_with_your_local_password@127.0.0.1:5432/datapilot
```

backend/.env.example 添加同样的键但保留占位密码。若实际密码包含 @、:、/ 等 URL 特殊字符，密码部分必须 URL 编码，不能原样拼进去。

A：config.py 增加导入与 Settings 字段，同时删除旧 env_prefix 行：

```python
from pydantic import SecretStr
```

在 Settings 类内部增加字段，与 app_name 同级：

```python
    database_url: SecretStr  # 没有默认值，必须提供
```

SecretStr 在常规显示中掩码，不代表加密存储；只在传给数据库驱动时用 get_secret_value() 取值，不打印连接字符串。

## 1.4.4 数据库引擎：A，自己写

用户新建 backend/app/core/database.py：

```python
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine


def create_db_engine(database_url: str) -> AsyncEngine:
    return create_async_engine(
        database_url,
        pool_pre_ping=True,  # 从连接池取连接时检查它是否仍可用
        connect_args={"timeout": 5, "command_timeout": 10},
    )
```

引擎管理连接池，创建对象不等于已经连接数据库。pool_pre_ping 在取连接时检查失效连接，但不能保证执行中的连接永远不断。timeout 是连接超时秒数，command_timeout 是驱动默认语句超时秒数；不会靠无限等待掩盖不可用数据库。

## 1.4.5 生命周期：A，自己写

用户将 backend/app/main.py 更新为：

```python
from contextlib import asynccontextmanager

from fastapi import FastAPI
from sqlalchemy import text

from app.core.config import Settings
from app.core.database import create_db_engine


def create_app() -> FastAPI:
    settings = Settings()
    show_docs = settings.environment != "production"

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        engine = create_db_engine(settings.database_url.get_secret_value())
        try:
            # 启动时实际连接数据库；失败就不完成启动
            async with engine.connect() as connection:
                await connection.execute(text("SELECT 1"))

            app.state.db_engine = engine
            yield  # 启动完成，在这里等待应用结束
        finally:
            # 启动失败或正常退出，都释放已创建的连接池
            await engine.dispose()

    return FastAPI(
        title=settings.app_name,
        lifespan=lifespan,
        docs_url="/docs" if show_docs else None,
        redoc_url=None,
        openapi_url="/openapi.json" if show_docs else None,
    )
```

lifespan 是应用生命周期：yield 之前初始化并验证资源，yield 之后进入退出清理；finally 使启动检查失败时也能释放池。FastAPI 调用这套逻辑，不需要手工 asyncio.run。[官方 lifespan 说明](https://fastapi.tiangolo.com/advanced/events/)

await 等待数据库 I/O 时让出事件循环；async with 在退出时把连接归还池；SELECT 1 只验证连接和一条查询，不检查业务表。app.state 存放本应用实例的引擎基础设施，不存共享的用户任务或业务会话。

## 1.4.6 用户运行与验收

停止自己刚启动的旧开发服务，在 backend 执行原启动命令：

```powershell
uv run --locked uvicorn app.main:create_app --factory --reload --host 127.0.0.1 --port 8000
```

验收：Compose 显示 healthy；应用打印 Application startup complete；/docs 能打开。由于 SELECT 1 在 yield 之前，按本节代码启动完成意味着本次实际连接检查已通过，但不代表迁移、业务查询或运行期间故障恢复已验收。

连接拒绝时检查容器/端口；密码错误时核对两处配置与已初始化卷的实际凭据；配置缺失时检查 backend/.env 和 env_prefix 是否删除；不把整个 .env 或带密码的 URL 发到对话中。

下一节用 Alembic 建立数据库迁移流程和第一个业务模型。当前没有创建任何业务表，不能使用 create_all 代替迁移历史。

## 1.5.1 Alembic 与第一张用户表

1.4 用户反馈数据库连接启动通过；实际 main.py 的 SELECT 1、config.py 的无前缀字段已核对。Windows 本机端口改为 15432，容器端口仍为 5432。此前 1.4 示例使用的 5432 宿主端口在本机不可绑定，以当前实际配置为准。

本节 A：模型、迁移审查、升级/降级含义；B：初始化命令和 env.py 接线；C：迁移工具内部机制。助手仅维护本文，文件创建、依赖安装与迁移执行由用户完成。

## 1.5.2 安装与初始化：B

在 backend 目录执行：

```powershell
uv add alembic
uv run --locked alembic init -t async migrations
```

这会生成 alembic.ini 和 migrations/，只初始化一次。Alembic 是部署时需要的工具，当前放普通依赖，不只放 dev。保留生成的脚本模板和日志配置，不把真实数据库 URL 写进 alembic.ini。

官方支持 async 模板：[Alembic 异步迁移](https://alembic.sqlalchemy.org/en/latest/cookbook.html#using-asyncio-with-alembic)。

## 1.5.3 共同模型基类与账户模型：A

在现有 app/core/database.py 增加导入和基类，保留 create_db_engine：

```python
from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    pass
```

Base 是表定义的共同入口，不存业务服务。Base.metadata 收集已导入模型的表结构，供迁移比较。

用户创建 app/modules/__init__.py、app/modules/identity/__init__.py 两个空文件，并在 app/modules/identity/models.py 写：

```python
from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import DateTime, String, func
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class User(Base):
    __tablename__ = "users"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    email: Mapped[str] = mapped_column(String(320), unique=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
```

identity（身份账户）拥有用户表；其他模块以后通过公开接口获取用户身份。Mapped 是 ORM 映射属性的类型，mapped_column 定义数据库列。非 Optional 类型默认不可为空；主键唯一标识用户；unique 让数据库拒绝重复 email。邮箱规范化和大小写重复策略在注册服务实现，当前约束不能替代该逻辑。

default=uuid4 传函数，由 SQLAlchemy 插入时生成 UUID，不要写 uuid4() 导致预先固定一个值。created_at 使用数据库默认时间和带时区类型。password_hash 只保存安全密码哈希，不能填明文；具体哈希、注册、登录、会话与权限在第二段完成，当前不插入用户。

## 1.5.4 接上配置和模型：B，理解后可复制

将生成的 migrations/env.py 替换为下面内容，alembic.ini 的日志配置保持原样：

```python
import asyncio
from logging.config import fileConfig

from alembic import context
from sqlalchemy import pool
from sqlalchemy.ext.asyncio import create_async_engine

from app.core.config import Settings
from app.core.database import Base
from app.modules.identity.models import User  # 导入后才会登记表


config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata


def run_migrations_offline():
    context.configure(
        url=Settings().database_url.get_secret_value(),
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def do_run_migrations(connection):
    context.configure(connection=connection, target_metadata=target_metadata)
    with context.begin_transaction():
        context.run_migrations()


async def run_async_migrations():
    engine = create_async_engine(
        Settings().database_url.get_secret_value(),
        poolclass=pool.NullPool,
    )
    try:
        async with engine.connect() as connection:
            await connection.run_sync(do_run_migrations)
    finally:
        await engine.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    asyncio.run(run_async_migrations())
```

NullPool 表示迁移命令不保留连接池；命令执行完就释放连接。run_sync 让 Alembic 的同步迁移操作运行在异步连接适配环境中。这里是独立 CLI 脚本，因此用 asyncio.run 创建事件循环；FastAPI lifespan 的循环由服务器管理，两处启动方式不同。

offline 是生成 SQL 文本模式，不表示可以离线检查真实数据库。新增模型后必须导入登记，否则 autogenerate 看不到表，甚至可能把未登记的已有表识别为待删除。生成结果必须审查。[官方自动生成说明](https://alembic.sqlalchemy.org/en/latest/autogenerate.html)

## 1.5.5 生成、审查、执行：A

在 backend 执行：

```powershell
uv run --locked alembic revision --autogenerate -m "create users"
```

打开 migrations/versions 下新生成的文件，检查 upgrade 中只创建 users 表，列为 id/email/password_hash/created_at，包含主键与 email 唯一约束；downgrade 对应删除 users。出现其他删除操作先停下检查，不直接执行。revision 只生成文件，还没有创建业务表。

确认后执行：

```powershell
uv run --locked alembic upgrade head
uv run --locked alembic current
uv run --locked alembic check
```

upgrade head 将数据库推进到最新版本；current 显示数据库当前修订，预期带 (head)；check 比较模型与数据库，预期 No new upgrade operations detected。它不证明业务逻辑或迁移数据转换正确。

仅限本节刚建、没有用户数据的本地练习库，再做一次降级和升级：

```powershell
uv run --locked alembic downgrade -1
uv run --locked alembic upgrade head
uv run --locked alembic current
```

本次 downgrade 会删除 users 表，表内数据也会消失；已有数据时不执行这个练习。生产回滚必须另行评估兼容性与数据恢复，不能照搬降级命令。不要删除数据卷，不用 create_all 绕过迁移，不在每个 API 副本启动时自动执行 Alembic。

验收：用户审查生成文件、升级成功、current 为 head、check 无新操作；空库降级后可重新升级。助手尚未执行这些命令。下一节接数据库会话依赖及第一条真实接口，再推进前后端连接。
## 1.6.1 数据库会话与注册接口：当前后端基线

用户已反馈最初注册接口通过，随后明确授权助手审查并修改当前后端与前端。此次只调整已存在的配置、数据库、迁移接线和注册链路，不创建其他业务模块、不安装依赖、不操作 Git。模块沿用 identity，并已与完整方案的名称对齐。

A：请求与会话隔离、事务、密码边界、错误契约；B：框架接线；C：驱动协议内部原理。

数据库、Engine 连接池、会话工厂共享；每请求一个 Session。同一请求的多个服务可以传递同一 Session，不能在并发任务之间共享可变会话。当前数据库宿主端口为 15432，容器端口仍为 5432。禁止将敏感 URL 或 SQL 参数写进文档。

## 1.6.2 配置、连接和依赖

用户在 backend 安装已有声明所需依赖；不重复初始化：

```powershell
uv add "pwdlib[argon2]" email-validator
```

当前 app/core/config.py：

```python
from pathlib import Path
from typing import Literal

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parents[1]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=BACKEND_DIR / ".env",
        env_file_encoding="utf-8",
        extra="forbid",
        hide_input_in_errors=True,
    )

    app_name: str = "DataPilot"
    environment: Literal["development", "test", "production"] = "development"
    database_url: SecretStr
```

SecretStr 的常规显示会掩码；hide_input_in_errors 减少异常文字中的输入展示，不代表 errors() 字典自动安全。API 422 必须单独去掉输入值。

当前 app/core/database.py：

```python
from collections.abc import AsyncIterator

from fastapi import Request
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase


def create_db_engine(database_url: str) -> AsyncEngine:
    return create_async_engine(
        database_url,
        pool_pre_ping=True,
        hide_parameters=True,  # 数据库异常不展示绑定参数
        connect_args={
            "timeout": 5,
            "command_timeout": 10,
        },
    )


async def get_session(request: Request) -> AsyncIterator[AsyncSession]:
    factory: async_sessionmaker[AsyncSession] = request.app.state.session_factory

    async with factory() as session:
        yield session  # 每个请求独立使用，结束后关闭


class Base(DeclarativeBase):
    pass
```

get_session 仅负责提供/关闭会话，不隐式提交。hide_parameters 防止 SQLAlchemy 的异常展示绑定参数，不代替全面日志脱敏。

## 1.6.3 账户模型与输入输出契约

app/modules/identity/models.py：

```python
from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import DateTime, String, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class User(Base):
    __tablename__ = "users"
    # 沿用已建数据库的约束名，不修改已执行的历史迁移。
    __table_args__ = (UniqueConstraint("email", name="users_email_key"),)

    # 插入用户时生成唯一 ID
    id: Mapped[UUID] = mapped_column(
        primary_key=True,
        default=uuid4,
    )

    # 数据库保证邮箱不重复
    email: Mapped[str] = mapped_column(
        String(320),
    )

    # 只保存密码哈希
    password_hash: Mapped[str] = mapped_column(String(255))

    # 由数据库记录创建时间
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
    )
```

显式 users_email_key 与已有 PostgreSQL 默认约束名称保持一致。未修改已执行的 a3a37cdbf326 历史迁移、未运行新迁移；实际库一致性仍需用户执行 alembic check 确认。

app/modules/identity/schemas.py：

```python
from datetime import datetime
from unicodedata import category
from uuid import UUID

from pydantic import BaseModel, ConfigDict, EmailStr, Field, SecretStr, field_validator


class RegisterInput(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)

    email: EmailStr = Field(max_length=320)
    password: SecretStr = Field(
        min_length=8,
        max_length=20,
        repr=False,
        description="8–20 个字符，至少包含一个字母或符号",
    )

    @field_validator("password")
    @classmethod
    def validate_password(cls, value: SecretStr) -> SecretStr:
        # 字母、标点或符号至少一个；数字和空白不计入。
        if not any(category(char)[0] in "LPS" for char in value.get_secret_value()):
            raise ValueError("密码至少包含一个字母或符号")
        return value


class UserOutput(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    email: EmailStr
    created_at: datetime
```

输入不接受 is_admin 等额外字段；密码以 SecretStr 承载。密码为 8–20 个字符，至少一个字母或符号，不接受纯数字或仅数字加空白；不要求同时包含大小写、数字和符号。UserOutput 不包含密码和哈希。邮箱由服务按当前产品规则统一转小写，后续登录和改邮箱必须沿用该规则。

## 1.6.4 数据访问与业务事务

errors.py 只放账户业务错误：

```python
class EmailAlreadyExists(Exception):
    pass
```

repository.py 适配当前 asyncpg 数据库异常，只翻译邮箱唯一约束，不提交事务：

```python
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.identity.errors import EmailAlreadyExists
from app.modules.identity.models import User


async def insert_user(session: AsyncSession, user: User) -> None:
    session.add(user)

    try:
        await session.flush()  # 执行 INSERT，不提交事务
    except IntegrityError as error:
        # 适配当前 PostgreSQL + asyncpg 的异常
        original = error.orig
        driver_error = original.__cause__

        sqlstate = getattr(original, "sqlstate", None)
        constraint = getattr(driver_error, "constraint_name", None)

        if sqlstate == "23505" and constraint == "users_email_key":
            raise EmailAlreadyExists from error

        raise
```

service.py 负责哈希、邮箱规范化和整个事务：

```python
from pwdlib import PasswordHash
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

from app.modules.identity.models import User
from app.modules.identity.repository import insert_user
from app.modules.identity.schemas import RegisterInput, UserOutput

password_hasher = PasswordHash.recommended()


async def register_user(
    session: AsyncSession,
    data: RegisterInput,
) -> UserOutput:
    # 在线程中计算密码哈希
    password_hash = await run_in_threadpool(
        password_hasher.hash,
        data.password.get_secret_value(),
    )

    user = User(
        email=str(data.email).lower(),
        password_hash=password_hash,
    )

    # 成功提交；任一步异常则回滚
    async with session.begin():
        await insert_user(session, user)
        result = UserOutput.model_validate(user)

    return result
```

Argon2 自动生成随机盐，保存的哈希含算法、参数及盐；不自行拼盐，不保存明文。计算在线程中执行。配置对象可复用，后续登录用 verify 校验，不比较重新生成的哈希字符串。[FastAPI 密码哈希说明](https://fastapi.tiangolo.com/tutorial/security/oauth2-jwt/)

flush 发出 INSERT，session.begin 正常退出才提交，异常则回滚。当前 PostgreSQL 的 INSERT RETURNING 提供默认字段，无需额外 refresh。repository 错误抛到事务块外，才由路由转为 HTTP 错误。输出验证发生在提交前，但网络失败仍可能让客户端不知道事务是否已成功。

## 1.6.5 安全的公共错误契约与入口

已复现原始默认 422 会返回密码输入，现移除原始 input、ctx 和错误文字，只返回字段路径与错误类型。所有当前 HTTP 错误统一为：

```json
{"error":{"code":"email_already_exists","message":"邮箱已注册","details":[]}}
```

app/core/exception_handlers.py：

```python
"""公共 HTTP 错误契约，不承载账户等业务规则。"""

import logging

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from pydantic import BaseModel, Field
from starlette.exceptions import HTTPException
from starlette.responses import JSONResponse, Response

logger = logging.getLogger(__name__)


class ValidationIssue(BaseModel):
    field: str
    code: str


class ErrorDetail(BaseModel):
    code: str
    message: str
    details: list[ValidationIssue] = Field(default_factory=list)


class ErrorResponse(BaseModel):
    error: ErrorDetail


class ApiError(Exception):
    def __init__(self, status_code: int, code: str, message: str):
        super().__init__(code)
        self.status_code = status_code
        self.code = code
        self.message = message


def error_response(status: int, code: str, message: str, **kwargs) -> JSONResponse:
    body = ErrorResponse(error=ErrorDetail(code=code, message=message, **kwargs))
    return JSONResponse(status_code=status, content=body.model_dump())


def install_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(ApiError)
    async def api_error_handler(request: Request, exc: ApiError) -> JSONResponse:
        return error_response(exc.status_code, exc.code, exc.message)

    @app.exception_handler(RequestValidationError)
    async def validation_error_handler(
        request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        # 不返回 input、ctx 或原始错误文字，防止密码等输入被回显。
        issues = [
            ValidationIssue(
                field=".".join(str(part) for part in issue["loc"]),
                code=issue["type"],
            )
            for issue in exc.errors()
        ]
        return error_response(422, "validation_error", "请求参数不正确", details=issues)

    @app.exception_handler(HTTPException)
    async def http_error_handler(request: Request, exc: HTTPException) -> Response:
        if exc.status_code < 200 or exc.status_code in (204, 304):
            return Response(status_code=exc.status_code, headers=exc.headers)
        response = error_response(exc.status_code, "http_error", "请求无法处理")
        if exc.headers:
            response.headers.update(exc.headers)
        return response

    @app.exception_handler(Exception)
    async def unexpected_error_handler(
        request: Request, exc: Exception
    ) -> JSONResponse:
        # 不记录请求体、数据库参数或可能含敏感值的异常文本。
        logger.error("Unhandled request error: %s", type(exc).__name__)
        return error_response(500, "internal_error", "服务暂时不可用")
```

未知异常不直接返回数据库或运行时信息，不记录请求体或 Axios 配置。当前日志只记录异常类别，完整可观测性与请求关联后续补齐；不声称已完成生产日志体系。[FastAPI 异常处理](https://fastapi.tiangolo.com/tutorial/handling-errors/)

账户 router.py：

```python
from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_session
from app.core.exception_handlers import ApiError, ErrorResponse
from app.modules.identity.errors import EmailAlreadyExists
from app.modules.identity.schemas import RegisterInput, UserOutput
from app.modules.identity.service import register_user

router = APIRouter(
    prefix="/api/v1/auth",
    tags=["账户"],
)

SessionDep = Annotated[AsyncSession, Depends(get_session)]


@router.post(
    "/register",
    response_model=UserOutput,
    status_code=201,
    responses={
        409: {"model": ErrorResponse},
        422: {"model": ErrorResponse},
        500: {"model": ErrorResponse},
    },
)
async def register(data: RegisterInput, session: SessionDep) -> UserOutput:
    try:
        return await register_user(session, data)
    except EmailAlreadyExists:
        raise ApiError(409, "email_already_exists", "邮箱已注册") from None
```

app/main.py：

```python
from contextlib import asynccontextmanager

from fastapi import FastAPI
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.core.config import Settings
from app.core.database import create_db_engine
from app.core.exception_handlers import install_error_handlers
from app.modules.identity.router import router as identity_router


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings if settings is not None else Settings()
    show_docs = settings.environment != "production"

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        engine = create_db_engine(settings.database_url.get_secret_value())

        try:
            async with engine.connect() as connection:
                await connection.execute(text("SELECT 1"))

            app.state.db_engine = engine
            app.state.session_factory = async_sessionmaker(
                engine,
                expire_on_commit=False,
            )

            yield
        finally:
            await engine.dispose()

    app = FastAPI(
        title=settings.app_name,
        lifespan=lifespan,
        docs_url="/docs" if show_docs else None,
        redoc_url=None,
        openapi_url="/openapi.json" if show_docs else None,
    )

    install_error_handlers(app)
    app.include_router(identity_router)
    return app
```

应用工厂允许显式注入 Settings，便于测试隔离；正常 CLI 不传参仍读取配置。lifespan 启动检查 SELECT 1，退出释放连接池。迁移独立执行，不能由每个 API 副本启动时自动抢跑。

## 1.6.6 验证与当前边界

助手用现有 backend/.venv 执行：

```powershell
python -m pytest -q
python -m ruff check app migrations/env.py tests
```

本次结果：18 个测试通过，Ruff 通过；测试不连接数据库、不启动容器、不安装依赖。HTTP 层依赖替换、服务事务替身和约束异常构造仅验证各自边界，不冒充真实并发或数据库回滚验证。测试还出现现有 Starlette/httpx 测试客户端弃用提示，未屏蔽或擅自更换依赖。

用户实际环境待复查：alembic check；真实注册 201、重复 409、输入 422 不含密码、换新邮箱仍能成功。登录、Cookie 会话、CSRF、权限、限流、审计均未实现；当前注册不等于完整账户系统，正式对外发布前需完成这些能力。

## 1.7.1 前端：Axios 与真实注册页面

用户明确选择 Axios，并授权助手调整前端。当前已修改请求层、注册页面、路由、公共视觉变量和必要测试；没有引入新的组件库，也没有创建六个业务模块的占位页面。

当前方向：Vue + TypeScript、Vue Router、Axios；已有 Pinia 留待跨页面会话状态，当前表单不需要全局 store。公共样式只定义已使用的颜色、边框、圆角和基础控件；统一 Dialog/Select/Table 等在实际用到时实现或确定组件库，不宣称已完成设计系统。

## 1.7.2 依赖与代理：B

package.json 已声明 Axios 1.22.0，安装和锁文件更新由用户在 frontend 执行：

```powershell
npm install
```

这一步尚未执行时，package-lock.json 与新声明未同步，不应使用 npm ci 或声称可重复构建已验收。版本依据当前 [Axios 包信息](https://www.npmjs.com/package/axios)，不是 11 月历史快照；整体环境基准仍以完整方案说明为准。

vite.config.ts：

```ts
import { fileURLToPath, URL } from 'node:url'

import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'
import vueDevTools from 'vite-plugin-vue-devtools'

// https://vite.dev/config/
export default defineConfig({
  plugins: [vue(), vueDevTools()],
  resolve: {
    alias: {
      '@': fileURLToPath(new URL('./src', import.meta.url)),
    },
  },
  server: {
    host: '127.0.0.1',
    port: 5173,
    strictPort: true,
    proxy: {
      '/api': {
        target: 'http://127.0.0.1:8000',
        changeOrigin: true,
      },
    },
  },
})
```

/api 路径原样代理到 8000，不 rewrite。此代理仅用于开发；生产同源反向代理和历史路由回退在部署段落实。[Vite 说明](https://vite.dev/config/server-options#server-proxy)

## 1.7.3 Axios 实例与模块 API：A

src/shared/errors.ts：

```ts
export class ApiError extends Error {
  constructor(
    public readonly status: number | null,
    public readonly code: string,
    message: string,
  ) {
    super(message)
    this.name = 'ApiError'
  }
}
```

src/shared/http.ts：

```ts
import axios from 'axios'

import { ApiError } from './errors'

// 公共实例保留 AxiosResponse，不在拦截器中偷换返回类型。
export const http = axios.create({
  baseURL: '/api/v1',
  timeout: 10_000,
  headers: { Accept: 'application/json' },
})

export function toApiError(error: unknown): ApiError {
  if (error instanceof ApiError) return error
  if (!axios.isAxiosError(error)) {
    return new ApiError(null, 'unknown_error', '未能确认请求结果，请稍后核对')
  }
  if (error.code === 'ERR_CANCELED') {
    return new ApiError(null, 'request_cancelled', '请求已取消，服务端操作可能仍在进行')
  }
  if (!error.response) {
    const timeout = error.code === 'ECONNABORTED' || error.code === 'ETIMEDOUT'
    return new ApiError(
      null,
      timeout ? 'request_timeout' : 'network_error',
      timeout ? '等待响应超时，请先核对注册结果' : '连接异常，未能确认注册结果',
    )
  }

  const status = error.response.status
  const data: unknown = error.response.data
  if (
    status < 500 &&
    isRecord(data) &&
    isRecord(data.error) &&
    typeof data.error.code === 'string' &&
    typeof data.error.message === 'string'
  ) {
    return new ApiError(status, data.error.code, data.error.message)
  }
  return new ApiError(status, 'http_error', '服务暂时不可用，请稍后再试')
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}
```

同源请求 baseURL 固定为 /api/v1，10 秒客户端超时不表示服务端事务取消。没有注册自动重试、自动刷新令牌或宽松 validateStatus。保留 AxiosResponse 类型，不在拦截器中悄悄返回 data。只读取安全错误字段，不打印 Axios 错误对象，因为 config.data 可能包含密码。[Axios 实例](https://axios-http.com/docs/instance) · [错误处理](https://axios-http.com/docs/handling_errors)

src/modules/identity/api.ts：

```ts
import { ApiError } from '@/shared/errors'
import { http, toApiError } from '@/shared/http'

export interface RegisterInput {
  email: string
  password: string
}

export interface UserOutput {
  id: string
  email: string
  created_at: string
}

export async function registerUser(input: RegisterInput): Promise<UserOutput> {
  try {
    const response = await http.post<unknown>('/auth/register', input)
    if (!isUserOutput(response.data)) {
      throw new ApiError(response.status, 'invalid_response', '响应格式异常，请先核对注册结果')
    }
    return response.data
  } catch (error) {
    throw toApiError(error)
  }
}

function isUserOutput(value: unknown): value is UserOutput {
  if (typeof value !== 'object' || value === null) return false
  return (
    'id' in value &&
    typeof value.id === 'string' &&
    'email' in value &&
    typeof value.email === 'string' &&
    'created_at' in value &&
    typeof value.created_at === 'string'
  )
}
```

响应首先按 unknown 接收，再校验公开字段类型；这只是当前接口的基本运行时结构检查，不等于验证 UUID/邮箱/时间所有语义。后续统一 OpenAPI 类型生成与契约检查时继续收敛。

## 1.7.4 注册页面与路由：A，样式 B

src/modules/identity/RegisterView.vue：

```vue
<script setup lang="ts">
import { onBeforeUnmount, ref } from 'vue'

import { ApiError } from '@/shared/errors'
import { registerUser } from './api'

const email = ref('')
const password = ref('')
const submitting = ref(false)
const errorMessage = ref('')
const successMessage = ref('')
let active = true

onBeforeUnmount(() => {
  active = false
  password.value = ''
})

async function submit() {
  if (submitting.value) return
  errorMessage.value = ''
  successMessage.value = ''
  const length = Array.from(password.value).length
  if (length < 8 || length > 20 || !/[\p{L}\p{P}\p{S}]/u.test(password.value)) {
    errorMessage.value = '密码须为 8–20 个字符，至少包含一个字母或符号'
    return
  }
  submitting.value = true

  // 不在组件中长期保留密码，也不记录请求对象或 Axios 错误配置。
  const input = { email: email.value.trim(), password: password.value }
  password.value = ''
  try {
    const user = await registerUser(input)
    if (active) successMessage.value = `账户 ${user.email} 已创建。`
  } catch (error) {
    if (active) {
      errorMessage.value =
        error instanceof ApiError ? error.message : '未能确认注册结果，请稍后核对'
    }
  } finally {
    input.password = ''
    if (active) submitting.value = false
  }
}
</script>

<template>
  <main class="account-page">
    <form class="account-form" :aria-busy="submitting" @submit.prevent="submit">
      <h1>创建账户</h1>
      <fieldset :disabled="submitting">
        <label for="email">邮箱</label>
        <input
          id="email"
          v-model="email"
          name="email"
          type="email"
          autocomplete="email"
          maxlength="320"
          required
        />
        <label for="password">密码</label>
        <input
          id="password"
          v-model="password"
          name="password"
          type="password"
          autocomplete="new-password"
          aria-describedby="password-hint"
          required
        />
        <small id="password-hint">8–20 个字符，至少包含一个字母或符号</small>
        <button type="submit">{{ submitting ? '提交中…' : '创建账户' }}</button>
      </fieldset>
      <p v-if="errorMessage" role="alert">{{ errorMessage }}</p>
      <p v-if="successMessage" role="status">{{ successMessage }}</p>
    </form>
  </main>
</template>

<style scoped>
.account-page {
  min-height: 100dvh;
  display: grid;
  place-items: center;
  padding: 24px;
}
.account-form {
  width: min(100%, 360px);
}
h1 {
  margin: 0 0 24px;
  font-size: 24px;
}
fieldset {
  display: grid;
  gap: 10px;
  border: 0;
  padding: 0;
  margin: 0;
  min-width: 0;
}
label:not(:first-child) {
  margin-top: 8px;
}
small {
  color: var(--muted);
}
button {
  margin-top: 12px;
}
p {
  overflow-wrap: anywhere;
}
[role='alert'] {
  color: var(--danger);
}
[role='status'] {
  color: var(--success);
}
</style>
```

密码不 trim、不持久化、不写日志；提交时清空组件密码，finally 释放当前输入对象引用中的密码。JavaScript 字符串不可保证安全擦除内存，不能据此宣称内存已清零。提交中禁用输入和重复请求；页面卸载后不更新旧状态。不把请求取消当业务撤销。

src/shared/styles.css：

```css
:root {
  font-family:
    system-ui,
    -apple-system,
    'Segoe UI',
    sans-serif;
  color: #172033;
  background: #f5f7fa;
  font-synthesis: none;
  --surface: #fff;
  --border: #b8c2d1;
  --muted: #526176;
  --primary: #2459d3;
  --danger: #b42318;
  --success: #17633b;
  --radius: 6px;
}

* {
  box-sizing: border-box;
}
body {
  margin: 0;
}
input,
button {
  font: inherit;
  border-radius: var(--radius);
}
input {
  width: 100%;
  min-width: 0;
  padding: 10px 12px;
  border: 1px solid var(--border);
  background: var(--surface);
}
button {
  padding: 10px 16px;
  border: 0;
  background: var(--primary);
  color: white;
  cursor: pointer;
}
button:disabled {
  opacity: 0.65;
  cursor: wait;
}
input:focus-visible,
button:focus-visible {
  outline: 3px solid #8bb3ff;
  outline-offset: 2px;
}
```

main.ts 已引入公共样式和 router，App.vue 使用 RouterView：

```vue
<script setup lang="ts">
import { RouterView } from 'vue-router'
</script>

<template>
  <RouterView />
</template>
```

router/index.ts：

```ts
import { createRouter, createWebHistory } from 'vue-router'

const router = createRouter({
  history: createWebHistory(import.meta.env.BASE_URL),
  routes: [
    { path: '/', redirect: '/register' },
    {
      path: '/register',
      name: 'register',
      component: () => import('@/modules/identity/RegisterView.vue'),
    },
  ],
})

export default router
```

成功只提示账户已创建，不伪装为已登录。基础控件保持可访问标签、Tab 顺序与焦点，未添加营销/教学旁白。

## 1.7.5 验证状态与用户操作

已将初始化 You did it! 测试替换为真实路由出口和注册交互测试。助手运行页面 10 个模拟接口交互测试通过，包括成功、重复提交、业务错误、超时后恢复与密码清空。

Axios 适配另有 4 个测试，但在本轮 Axios 未安装时尚未运行；完整类型检查因模块缺失失败，不伪造通过。没有实际浏览器或生产构建验收。

用户安装依赖后在 frontend 执行：

```powershell
npm run test:unit -- --run
npm run build
npm run dev
```

真实浏览器打开 http://127.0.0.1:5173/register，检查 201/409、422 不含原始密码、服务故障和超时不伪装成功；Network 请求走 /api/v1/auth/register。检查 1440/1280/390、200% 缩放、键盘与焦点。浏览器原生校验拦住短密码时，422 安全性由后端接口测试单独验证。

本节账户链路尚未重新真实联调，第一段 CI 尚未建立。下一步先完成依赖/构建和真实页面验收，再推进基础 CI 与第二段登录/权限。
## 1.8.1 基础 CI：自动重复已知检查

本轮实际确认 Axios 已安装；前端全量 14 个单元/组件测试、Vue 类型检查和生产构建通过，后端 Ruff 通过。后端 18 个回归测试在上一轮通过。用户报告真实创建账户成功；这不等于登录、权限或所有失败路径已验收。

本节 B：复制工作流；A：理解锁文件、检查失败、测试库隔离以及迁移回退的破坏性。Git、依赖安装、创建工作流与推送均由用户操作。助手只维护教程，不替用户创建 Git 仓库或上传代码。

CI 是每次 push/PR 自动检查；本节没有 CD 发布。两个 job 独立执行，失败应修复代码或真实配置，不能删除检查或吞掉返回码。

## 1.8.2 创建工作流：B

用户在项目根目录创建 .github/workflows/ci.yml，填写：

```yaml
name: CI

on:
  push:
  pull_request:
  workflow_dispatch:

permissions:
  contents: read

concurrency:
  group: ci-${{ github.workflow }}-${{ github.ref }}
  cancel-in-progress: true

jobs:
  backend:
    runs-on: ubuntu-24.04
    timeout-minutes: 15
    defaults:
      run:
        working-directory: backend
    env:
      ENVIRONMENT: test
      DATABASE_URL: postgresql+asyncpg://datapilot:ci_password@127.0.0.1:5432/datapilot_test
    services:
      postgres:
        image: postgres:18
        env:
          POSTGRES_DB: datapilot_test
          POSTGRES_USER: datapilot
          POSTGRES_PASSWORD: ci_password
        ports:
          - 5432:5432
        options: >-
          --health-cmd "pg_isready -U datapilot -d datapilot_test"
          --health-interval 5s
          --health-timeout 3s
          --health-retries 10
    steps:
      - uses: actions/checkout@v6.1.0
        with:
          persist-credentials: false
      - uses: astral-sh/setup-uv@v10.4.2
        with:
          version: "0.13.8"
      - run: uv python install 3.14
      - run: uv sync --locked
      - run: uv run --locked ruff check app migrations/env.py tests
      - run: uv run --locked pytest -q
      - name: Check migrations on disposable database
        run: |
          uv run --locked alembic upgrade head
          uv run --locked alembic check
          uv run --locked alembic downgrade base
          uv run --locked alembic upgrade head
          uv run --locked alembic check

  frontend:
    runs-on: ubuntu-24.04
    timeout-minutes: 15
    defaults:
      run:
        working-directory: frontend
    steps:
      - uses: actions/checkout@v6.1.0
        with:
          persist-credentials: false
      - uses: actions/setup-node@v7.1.0
        with:
          node-version: "24.22.0"
          cache: npm
          cache-dependency-path: frontend/package-lock.json
      - run: npm ci
      - run: npm exec -- eslint .
      - run: npm run test:unit -- --run
      - run: npm run build
```

Actions 版本已核对官方发布页：[checkout](https://github.com/actions/checkout/releases)、[setup-uv](https://github.com/astral-sh/setup-uv/releases)、[setup-node](https://github.com/actions/setup-node/releases)。这里固定已核实的版本标签；标签不是不可变提交 SHA，Python 3.14 与 postgres:18 也仍为分支/主版本选择。交付阶段再按验证组合固定 SHA、补丁与镜像 digest，不把当前示例说成全部不可变供应链。

## 1.8.3 必须理解的配置：A

- permissions.contents: read：只读仓库，无部署或推送权限。
- persist-credentials: false：检出后不保留 Git 认证配置。
- uv sync --locked / npm ci：按照提交的锁文件恢复环境；声明与锁文件不匹配就失败，不由 CI 自行改锁。
- defaults.run.working-directory：run 命令进入对应项目目录；uses 的缓存路径仍从仓库根定位。
- services.postgres：每个后端 job 单独创建测试数据库。ci_password 仅为一次性测试库固定凭据，不是开发或生产密码，不需要读取真实 .env。
- downgrade base：会删除此测试库的业务表，仅在该临时空库执行。不要把此步骤复制到开发数据库或部署流水线。
- concurrency：同一分支的新检查取消旧检查，节省资源；这不能直接套用生产部署。
- npm exec -- eslint .：只检查，不修改代码。现有 npm run lint 带 --fix，暂不把自动修复命令用于 CI。

迁移检查证明空库可以升级、模型没有新增差异、可回退后重新升级；没有验证带业务数据的升级、真实注册并发、数据恢复或生产回滚。现有 pytest 服务事务测试使用替身，仍需后续真实数据库集成测试。后端完整静态类型检查、依赖安全检查、浏览器端到端和模型评测尚未接入，随相应能力补齐。

## 1.8.4 提交前与验收

用户自行管理 Git；需包含源代码、测试、工作流、backend/uv.lock 与 frontend/package-lock.json。不要提交 .env、.venv、node_modules、私有资料和数据库文件。推送到 GitHub 后在 Actions 查看 backend/frontend 两个 job，首次远端结果尚未验收。

可在本地分别运行与 CI 相同的检查；npm ci 会重新安装环境，由用户执行。不要在本机业务库重复执行 CI 的 downgrade base。

验收：远端两个 job 都通过，且首次真实迁移检查有成功日志。若失败，提供具体失败步骤和最后一段错误即可，无需贴密钥或完整环境配置。通过后进入第二段登录与会话，实现可撤销的会话和资源授权。
