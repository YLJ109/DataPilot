# 第二段：账户、数据与知识

## 2.1 登录会话的数据基础：A，用户手写

第一段 1.1–1.7 已有对应运行反馈/本地验证，1.8 工作流已创建，远端 CI 结果尚未明确反馈；页面全尺寸和故障分支仍有未验收项。可以并行学习第二段，不把第一段写成全部验收。

采用服务端持久会话：浏览器 Cookie 保存随机 token，数据库只保存 token 摘要、所属用户、到期时间和撤销时间。后续每次访问解析 token 后查询有效会话；退出在服务端撤销。此表与 SQLAlchemy 的 Session 是不同概念，前者代表登录状态，后者代表数据库操作上下文。[OWASP 会话说明](https://cheatsheetseries.owasp.org/cheatsheets/Session_Management_Cheat_Sheet)

本节只建表，不实现登录路由或颁发 Cookie。后续完整接入密码 verify、随机 token、HttpOnly/Secure/SameSite、CSRF、过期和撤销；这些尚未实现。用户自己修改源码和运行迁移。

### 2.1.1 模型

在 backend/app/modules/identity/models.py 的 sqlalchemy 导入增加 ForeignKey，然后在 User 后增加：

```python
class LoginSession(Base):
    __tablename__ = "login_sessions"
    __table_args__ = (
        UniqueConstraint("token_hash", name="login_sessions_token_hash_key"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    token_hash: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
```

user_id 外键保证会话关联存在的用户；CASCADE 表示用户被物理删除时数据库删除关联会话，不表示自动具备业务删号接口。expires_at 由后续登录服务计算；撤销时间为空表示未主动撤销，但仍必须检查到期时间。数据库索引方便用户会话查询和到期清理。

token_hash 预留 SHA-256 的 64 位十六进制摘要。它用于高熵随机 token 查询，不用于用户密码；密码继续使用 Argon2。浏览器持原始 token，数据库持摘要，原始 token 不写日志。当前仅定义字段，没有生成 token。

### 2.1.2 迁移与验收：B 命令，A 审查

在 backend 运行：

```powershell
uv run --locked alembic revision --autogenerate -m "create login sessions"
```

审查新文件：只新增 login_sessions、其外键/唯一约束和索引；down_revision 应接上现有 a3a37cdbf326。出现 users 删除/重建等意外操作先检查原因，不直接升级、不改历史迁移。

确认后执行：

```powershell
uv run --locked alembic upgrade head
uv run --locked alembic check
uv run --locked alembic current
```

预期 check 无新增差异，current 指向新的 head，原有用户表及用户数据保留。不要在已有用户数据的开发库执行 downgrade base。用户提交后 CI 临时库会独立检查完整迁移链。

2.1 用户反馈通过；助手已读取模型与 c7eeee947f04 迁移，迁移链和表结构相符，没有运行实际数据库迁移。下一节实现登录与会话颁发，随后读取当前用户。
## 2.2 登录验证与 Cookie 颁发：A，用户手写

2.1 用户反馈通过；实际模型和 c7eeee947f04 迁移已核对，正确接在 a3a37cdbf326 后，仅新增会话表及其索引。助手没有运行实际迁移。第一段远端 CI 尚未明确反馈，不阻止学习本节。

本节完成 POST /api/v1/auth/login：密码验证、生成随机 token、事务保存摘要、提交后颁发 Cookie。当前用户查询、退出/撤销、过期清理、登录限流和审计仍待后续小节。源码、环境与 Git 继续由用户操作。

### 2.2.1 登录输入与错误

schemas.py 已有导入足够使用，新增以下类，不继承 RegisterInput：

```python
class LoginInput(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)

    email: EmailStr = Field(max_length=320)
    password: SecretStr = Field(min_length=1, max_length=128)
```

8–20 字符及字母/符号要求是新注册规则；登录不重复施加新注册规则，以便仍能验证历史账户密码（此前注册曾允许更长密码）。这里限制最大 128 避免不受限输入，验证结果统一由密码库决定。

errors.py 新增：

```python
class InvalidCredentials(Exception):
    pass
```

### 2.2.2 模块内安全函数

用户创建 app/modules/identity/security.py：

```python
from hashlib import sha256
from secrets import token_urlsafe

from pwdlib import PasswordHash


password_hasher = PasswordHash.recommended()

# 用户不存在时也做一次验证，减少账号存在性造成的耗时差异
DUMMY_PASSWORD_HASH = password_hasher.hash(token_urlsafe(32))


def new_session_token() -> str:
    return token_urlsafe(32)


def hash_session_token(token: str) -> str:
    return sha256(token.encode()).hexdigest()
```

密码仍用 Argon2；SHA-256 仅用于 32 随机字节生成的高熵会话凭证，不能拿来替代密码哈希。DUMMY_PASSWORD_HASH 每进程初始化一次，减少不存在用户跳过哈希验证造成的明显差异，但不承诺完全消除时间侧信道，也不代替限流。

service.py 删除原来的 from pwdlib import PasswordHash 与 password_hasher = PasswordHash.recommended()；改为从 security.py 导入同一个 password_hasher。注册函数继续使用该对象，不创建第二套哈希规则。

### 2.2.3 数据访问

repository.py 保留已有代码，增加导入 select，并把模型导入改成：

```python
from sqlalchemy import select
from app.modules.identity.models import LoginSession, User
```

追加：

```python
async def find_user_by_email(session: AsyncSession, email: str) -> User | None:
    return await session.scalar(select(User).where(User.email == email))


async def insert_login_session(
    session: AsyncSession, login_session: LoginSession
) -> None:
    session.add(login_session)
    await session.flush()
```

仍由服务控制事务，数据访问函数不 commit。会话摘要唯一约束冲突等数据库异常继续传播，不能误报成邮箱重复。

### 2.2.4 登录服务

service.py 增加/合并以下导入，保留已有 register_user 与其他所需导入：

```python
from datetime import UTC, datetime, timedelta

from pydantic import SecretStr

from app.modules.identity.errors import InvalidCredentials
from app.modules.identity.models import LoginSession, User
from app.modules.identity.repository import (
    find_user_by_email,
    insert_login_session,
    insert_user,
)
from app.modules.identity.schemas import LoginInput, RegisterInput, UserOutput
from app.modules.identity.security import (
    DUMMY_PASSWORD_HASH,
    hash_session_token,
    new_session_token,
    password_hasher,
)
```

追加函数：

```python
async def login_user(
    session: AsyncSession,
    data: LoginInput,
    ttl_seconds: int,
) -> tuple[UserOutput, SecretStr]:
    async with session.begin():
        user = await find_user_by_email(session, str(data.email).lower())
        stored_hash = user.password_hash if user is not None else DUMMY_PASSWORD_HASH

        valid = await run_in_threadpool(
            password_hasher.verify,
            data.password.get_secret_value(),
            stored_hash,
        )
        if user is None or not valid:
            raise InvalidCredentials

        token = new_session_token()
        await insert_login_session(
            session,
            LoginSession(
                user_id=user.id,
                token_hash=hash_session_token(token),
                expires_at=datetime.now(UTC) + timedelta(seconds=ttl_seconds),
            ),
        )
        result = UserOutput.model_validate(user)

    # 事务提交后才允许路由发送 Cookie
    return result, SecretStr(token)
```

用户不存在与密码错误返回相同业务异常；验证函数放在线程中执行。此版保持一个简洁事务，因此密码验证期间连接仍被持有；不把它当成已做登录吞吐优化。错误凭据不写会话，提交失败不颁发 Cookie。每次成功登录创建独立会话，不复用客户端传来的 token，其他设备既有会话不会自动撤销。

### 2.2.5 配置和应用状态

config.py 的 pydantic 导入增加 Field，Settings 类增加：

```python
    session_ttl_seconds: int = Field(default=28_800, ge=300, le=2_592_000)
    trusted_origins: tuple[str, ...] = (
        "http://127.0.0.1:5173",
        "http://127.0.0.1:8000",
    )
```

28,800 秒为 8 小时。默认来源只服务本机开发；使用 localhost 而非 127.0.0.1 会被拒绝，按约定地址访问。正式部署须配置实际 HTTPS 网站来源。环境变量使用无前缀 JSON 数组，例如 TRUSTED_ORIGINS='["https://实际网站域名"]'；不是在生产保留本地来源或设置通配符。Secure Cookie 生产必须配合 HTTPS。

main.py 在 app = FastAPI(...) 创建完成后、install_error_handlers(app) 之前增加：

```python
    app.state.settings = settings
```

这里存的是当前应用实例配置，不是共享用户登录状态。

### 2.2.6 登录路由与来源检查

router.py 合并导入 Request、Response、LoginInput、InvalidCredentials 和 login_user，保留已有导入：

```python
from fastapi import APIRouter, Depends, Request, Response
from app.modules.identity.errors import EmailAlreadyExists, InvalidCredentials
from app.modules.identity.schemas import LoginInput, RegisterInput, UserOutput
from app.modules.identity.service import login_user, register_user
```

在已有 SessionDep 之后追加以下定义（原 register 保留）：

```python
def require_trusted_origin(request: Request) -> None:
    settings = request.app.state.settings
    if request.headers.get("origin") not in settings.trusted_origins:
        raise ApiError(403, "untrusted_origin", "请求来源不被允许")


@router.post(
    "/login",
    response_model=UserOutput,
    dependencies=[Depends(require_trusted_origin)],
    responses={
        401: {"model": ErrorResponse},
        403: {"model": ErrorResponse},
        422: {"model": ErrorResponse},
        500: {"model": ErrorResponse},
    },
)
async def login(
    data: LoginInput,
    request: Request,
    response: Response,
    session: SessionDep,
) -> UserOutput:
    settings = request.app.state.settings
    try:
        user, token = await login_user(session, data, settings.session_ttl_seconds)
    except InvalidCredentials:
        raise ApiError(401, "invalid_credentials", "邮箱或密码错误") from None

    response.set_cookie(
        key="datapilot_session",
        value=token.get_secret_value(),
        max_age=settings.session_ttl_seconds,
        httponly=True,
        secure=settings.environment == "production",
        samesite="lax",
        path="/",
    )
    response.headers["Cache-Control"] = "no-store"
    return user
```

Origin 做精确白名单比较；缺失、null、其他域名均拒绝，不信任任意 Host 或未校验代理头。这里给登录接入严格来源校验，后续所有 Cookie 认证的写操作也必须应用对应防护；SameSite 和 HttpOnly 不能单独代替 CSRF 防护。[OWASP CSRF 说明](https://cheatsheetseries.owasp.org/cheatsheets/Cross-Site_Request_Forgery_Prevention_Cheat_Sheet.html)

Cookie 默认只属于当前主机，无 Domain 扩大范围；HttpOnly 禁止页面 JavaScript 读取原始凭证。JSON 只返回 UserOutput，不能把 tuple 或原始 token 直接返回。Cache-Control: no-store 用于成功登录响应。[FastAPI Cookie 说明](https://fastapi.tiangolo.com/advanced/response-cookies/)

### 2.2.7 验收

用户重启自己启动的后端服务，打开 http://127.0.0.1:8000/docs。测试 POST /api/v1/auth/login：

```json
{
  "email": "你已经注册的测试邮箱",
  "password": "该测试账号的密码"
}
```

正确账号返回 200 与用户公开字段；浏览器 Network 中有 datapilot_session Set-Cookie，HttpOnly/SameSite=Lax/Path=/，生产 Secure；不要把真实 Cookie 或凭证截图发到对话。错误密码与不存在用户均为 401、相同错误文字；错误请求不应返回新的 Set-Cookie（浏览器旧 Cookie 可能仍在，不能据此误判新登录成功）。

/docs 的同源 JSON POST 通常自动带 Origin；非浏览器客户端测试需显式提供 Origin: http://127.0.0.1:8000。缺失/不可信来源预期 403。不要让前端 JavaScript 伪造 Origin；浏览器负责设置它。

数据库只保存 token_hash，原始 token 不写到响应 JSON、localStorage 或日志。当前没有前端登录页，注册页仍只注册。接下来 2.3 会实现读取当前用户、撤销会话与退出，届时再一起验证过期/撤销后访问拒绝。

本节仅教程示例做语法检查，真实登录、Cookie 属性和数据库持久化由用户运行验收；限流、真实并发、生产配置与完整 CSRF 链路未验收。
## 2.3 当前用户与退出：A，用户手写

2.2 用户反馈通过；已读取实际登录服务、Cookie 路由、安全函数和配置。本轮不代写新源码、不执行数据库/登录请求。模型不变，不需要新迁移。

本节提供 GET /api/v1/auth/me 与 POST /api/v1/auth/logout。前者每次查询数据库中的有效会话，后者撤销当前 token 对应的一条会话，重复退出仍为 204，不清除其他设备会话。

### 2.3.1 先整理已保存代码

service.py 目前重复导入，并在从 security.py 导入 password_hasher 后重新执行 password_hasher = PasswordHash.recommended()。删除 service.py 中的 from pwdlib import PasswordHash 和这条重新创建语句，避免覆盖共享的哈希配置。不要删除 security.py 中真正创建对象的语句。

本节完成后将 service.py 文件头统一为下文 2.3.4 的导入，保留业务函数；router.py 也统一为 2.3.5 的导入。repository.py 顶部仅保留一次下列导入：

```python
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.identity.errors import EmailAlreadyExists
from app.modules.identity.models import LoginSession, User
```

models.py 的 sqlalchemy import 和 config.py 的 Field 导入也按 Ruff 提示排序，不改变模型和字段。已有重复导入属于保存代码与教程合并方式造成的问题，不靠关闭静态检查处理。

### 2.3.2 凭证形状和业务异常

security.py 顶部增加 from re import fullmatch，并新增：

```python
def is_session_token(token: str) -> bool:
    return fullmatch(r"[A-Za-z0-9_-]{43}", token) is not None
```

当前 token_urlsafe(32) 生成 43 个 URL-safe 字符；格式不符直接拒绝，格式符合仍必须查询数据库，不能据此认定已登录。

errors.py 增加：

```python
class SessionNotAuthenticated(Exception):
    pass
```

### 2.3.3 会话查询与撤销

repository.py 保留已有函数，追加：

```python
async def find_user_by_session(
    session: AsyncSession,
    token_hash: str,
) -> User | None:
    statement = (
        select(User)
        .join(LoginSession, LoginSession.user_id == User.id)
        .where(
            LoginSession.token_hash == token_hash,
            LoginSession.revoked_at.is_(None),
            LoginSession.expires_at > func.now(),
        )
    )
    return await session.scalar(statement)


async def revoke_login_session(
    session: AsyncSession,
    token_hash: str,
) -> None:
    await session.execute(
        update(LoginSession)
        .where(
            LoginSession.token_hash == token_hash,
            LoginSession.revoked_at.is_(None),
        )
        .values(revoked_at=func.now())
    )
```

必须同时匹配摘要、未撤销、未过期，并关联实际用户。判断有效性使用数据库时间。退出采用条件 UPDATE，可重复执行；不先读再改，不修改其他会话，事务仍由服务提交。

### 2.3.4 服务与事务边界

service.py 的完整文件头统一为：

```python
from datetime import UTC, datetime, timedelta

from pydantic import SecretStr
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

from app.modules.identity.errors import (
    InvalidCredentials,
    SessionNotAuthenticated,
)
from app.modules.identity.models import LoginSession, User
from app.modules.identity.repository import (
    find_user_by_email,
    find_user_by_session,
    insert_login_session,
    insert_user,
    revoke_login_session,
)
from app.modules.identity.schemas import LoginInput, RegisterInput, UserOutput
from app.modules.identity.security import (
    DUMMY_PASSWORD_HASH,
    hash_session_token,
    is_session_token,
    new_session_token,
    password_hasher,
)
```

保留 register_user/login_user，追加：

```python
async def read_current_user(
    session: AsyncSession,
    token: str | None,
) -> UserOutput:
    if token is None or not is_session_token(token):
        raise SessionNotAuthenticated

    async with session.begin():
        user = await find_user_by_session(session, hash_session_token(token))
        if user is None:
            raise SessionNotAuthenticated
        result = UserOutput.model_validate(user)

    return result


async def logout_user(
    session: AsyncSession,
    token: str | None,
) -> None:
    if token is None or not is_session_token(token):
        return

    async with session.begin():
        await revoke_login_session(session, hash_session_token(token))
```

每个服务在自己的事务内完成数据库操作，返回普通输出模型。不要在路由或认证依赖先执行一次查询、留下自动开始的事务，再调用 session.begin；那会发生已有事务冲突。[SQLAlchemy 事务说明](https://docs.sqlalchemy.org/en/21/orm/session_basics.html#auto-begin)

logout 不先调用 read_current_user，避免重复查询；没有/无效/已过期会话也可以安全清除本机 Cookie。合法 token 对应的数据库更新如果失败，异常应继续抛出，不能只清 Cookie 就返回退出成功。

当前用户查询只提供身份，不替代资源授权。后续数据、任务和报告仍须按当前用户检查所有权。退出提交后新发起的请求应被拒绝，但退出不能自动取消已经开始处理的请求或分析任务。

### 2.3.5 HTTP 路由

router.py 文件头统一为：

```python
from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_session
from app.core.exception_handlers import ApiError, ErrorResponse
from app.modules.identity.errors import (
    EmailAlreadyExists,
    InvalidCredentials,
    SessionNotAuthenticated,
)
from app.modules.identity.schemas import LoginInput, RegisterInput, UserOutput
from app.modules.identity.service import (
    login_user,
    logout_user,
    read_current_user,
    register_user,
)
```

保留 router、SessionDep、register、require_trusted_origin、login，追加：

```python
@router.get(
    "/me",
    response_model=UserOutput,
    responses={401: {"model": ErrorResponse}},
)
async def me(
    request: Request,
    response: Response,
    session: SessionDep,
) -> UserOutput:
    try:
        user = await read_current_user(
            session,
            request.cookies.get("datapilot_session"),
        )
    except SessionNotAuthenticated:
        raise ApiError(401, "not_authenticated", "请重新登录") from None

    response.headers["Cache-Control"] = "no-store"
    return user


@router.post(
    "/logout",
    status_code=204,
    response_class=Response,
    dependencies=[Depends(require_trusted_origin)],
    responses={403: {"model": ErrorResponse}, 500: {"model": ErrorResponse}},
)
async def logout(request: Request, session: SessionDep) -> Response:
    await logout_user(session, request.cookies.get("datapilot_session"))

    # 服务端撤销成功后才通知浏览器清除 Cookie
    response = Response(status_code=204)
    response.delete_cookie(
        key="datapilot_session",
        path="/",
        httponly=True,
        secure=request.app.state.settings.environment == "production",
        samesite="lax",
    )
    response.headers["Cache-Control"] = "no-store"
    return response
```

GET /me 无副作用，不要求 Origin；写操作 /logout 沿用严格来源检查。204 不返回 JSON 正文。删除 Cookie 的 path/domain 应与设置时一致，目前 path=/ 且无 Domain。[Starlette Cookie 说明](https://starlette.dev/responses/#delete-cookie)

### 2.3.6 验收

重启后端，在 /docs 按顺序检查：未登录 /me 返回 401 → 登录 200 → /me 返回当前用户 → /logout 返回 204 → /me 返回 401。携带可信 Origin 重复 logout 仍返回 204；不可信/缺失 Origin 返回 403。登录失败不会自动注销浏览器已有的另一条合法会话。

只观察浏览器 Cookie 被清除不能证明服务端撤销有效。可由用户在本机临时执行以下脚本，使用测试账号并只打印状态码；原始 token 只保留在内存，不发到对话，不存文件：

```python
from getpass import getpass

import httpx


email = input("测试邮箱：")
password = getpass("测试密码：")
with httpx.Client(
    base_url="http://127.0.0.1:8000/api/v1/auth",
    headers={"Origin": "http://127.0.0.1:8000"},
    timeout=10,
) as client:
    response = client.post("/login", json={"email": email, "password": password})
    assert response.status_code == 200, response.status_code
    token = client.cookies.get("datapilot_session")
    assert token
    assert client.get("/me").status_code == 200
    assert client.post("/logout").status_code == 204
    assert client.get("/me").status_code == 401
    # 重放旧 Cookie，验证服务端已经撤销
    assert client.get(
        "/me", headers={"Cookie": f"datapilot_session={token}"}
    ).status_code == 401
    assert client.post("/logout").status_code == 204
print("当前用户与退出检查通过")
```

该脚本会登录并撤销一条测试会话，需用户自行运行。过期会话拒绝还需单独集成测试，不让用户为了验收等 8 小时，也不随意改已有真实会话到期时间。助手只检查示例语法，未运行脚本或接口。

最后在 backend 执行 uv run --locked ruff check app migrations/env.py tests，整理重复导入；uv run --locked pytest -q 检查已有回归。这些原有测试不覆盖完整登录/退出数据库链路，不能用其通过代替上述新接口验收。下一节接前端登录、会话恢复和退出页面交互，再补新链路的必要回归。
## 2.4 前端登录、恢复与退出：A，用户手写

实际后端已保存 /me、/logout 与对应服务，尚未收到旧凭证重放、到期拒绝等完整验收输出；本节不将其冒称通过。前端实际仍是注册页，本次只维护教程，由用户创建登录相关源码。

本节不新增依赖。沿用 Vue Router、Pinia 与 Axios，公共请求 baseURL=/api/v1；使用 Vite 同源代理，不读取 HttpOnly Cookie、不把密码传入 Pinia、不持久化会话 token。只提供真实账户页面，不创建业务工作台空壳。

### 2.4.1 模块 API

在 src/modules/identity/api.ts 中保留 RegisterInput、UserOutput、registerUser 和 isUserOutput，追加：

```ts
export interface LoginInput {
  email: string
  password: string
}

export async function loginUser(input: LoginInput): Promise<UserOutput> {
  try {
    const response = await http.post<unknown>('/auth/login', input)
    if (!isUserOutput(response.data)) {
      throw new ApiError(response.status, 'invalid_response', '登录响应格式异常，请核对登录状态')
    }
    return response.data
  } catch (error) {
    throw toApiError(error)
  }
}

export async function fetchCurrentUser(): Promise<UserOutput> {
  try {
    const response = await http.get<unknown>('/auth/me')
    if (!isUserOutput(response.data)) {
      throw new ApiError(response.status, 'invalid_response', '账户响应格式异常')
    }
    return response.data
  } catch (error) {
    throw toApiError(error)
  }
}

export async function logoutUser(): Promise<void> {
  try {
    const response = await http.post('/auth/logout')
    if (response.status !== 204) {
      throw new ApiError(response.status, 'invalid_response', '未能确认退出结果')
    }
  } catch (error) {
    throw toApiError(error)
  }
}
```

同源 Axios 请求会携带 Cookie，不需要前端复制 Origin 或读取 token。withCredentials 不替代跨域和 CSRF 配置，本节不改成跨域直连后端。204 没有 JSON 正文，退出不调用响应体解析。

### 2.4.2 会话 store

创建 src/modules/identity/session.ts：

```ts
import { ref } from 'vue'
import { defineStore } from 'pinia'

import { ApiError } from '@/shared/errors'
import { fetchCurrentUser, logoutUser, type UserOutput } from './api'

export const useSessionStore = defineStore('identity-session', () => {
  const user = ref<UserOutput | null>(null)
  const phase = ref<'unknown' | 'loading' | 'ready' | 'error'>('unknown')
  const message = ref('')
  const loggingOut = ref(false)
  let revision = 0

  async function restore() {
    if (loggingOut.value) return

    const current = ++revision
    phase.value = 'loading'
    message.value = ''
    try {
      const result = await fetchCurrentUser()
      if (current !== revision) return
      user.value = result
      phase.value = 'ready'
    } catch (error) {
      if (current !== revision) return
      user.value = null
      if (error instanceof ApiError && error.status === 401) {
        phase.value = 'ready' // 明确未登录，可以显示登录表单
      } else {
        phase.value = 'error'
        message.value = error instanceof ApiError ? error.message : '无法确认登录状态'
      }
    }
  }

  async function signOut() {
    if (loggingOut.value) return

    ++revision // 退出前发出的查询不能在稍后恢复旧身份
    loggingOut.value = true
    message.value = ''
    try {
      await logoutUser()
      user.value = null
      phase.value = 'ready'
    } catch (error) {
      user.value = null
      phase.value = 'error'
      message.value = error instanceof ApiError ? error.message : '未能确认退出结果'
    } finally {
      loggingOut.value = false
    }
  }

  return { user, phase, message, loggingOut, restore, signOut }
})
```

ready 表示身份已确认，user 为 null 才是明确未登录；error 表示无法确认，不把 500/断网当成 401。revision 防止先发出的查询晚返回后覆盖退出结果。退出异常时先停止展示旧身份并允许重新查询，不提示退出成功。会话变化当前以本页面操作和显式 restore 为准，多标签实时同步尚未实现。

store 不保存密码或 Cookie，也不启用持久化插件。密码只作为页面局部变量传给 Axios；不要在 Pinia action 参数里传密码，避免被动作跟踪记录。[Pinia setup store](https://pinia.vuejs.org/core-concepts.html)

### 2.4.3 登录页面

创建 src/modules/identity/LoginView.vue：

```vue
<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref } from 'vue'
import { RouterLink } from 'vue-router'

import { ApiError } from '@/shared/errors'
import { loginUser } from './api'
import { useSessionStore } from './session'

const session = useSessionStore()
const email = ref('')
const password = ref('')
const submitting = ref(false)
const errorMessage = ref('')
let active = true

onMounted(() => { void session.restore() })
onBeforeUnmount(() => {
  active = false
  password.value = ''
})

async function submit() {
  if (submitting.value || session.phase !== 'ready' || session.user) return

  submitting.value = true
  errorMessage.value = ''
  const input = { email: email.value.trim(), password: password.value }
  password.value = ''

  try {
    await loginUser(input)
    if (!active) return
    // 再查询一次，确认 Cookie 确实能建立登录状态
    await session.restore()
    if (active && session.phase === 'ready' && !session.user) {
      errorMessage.value = '未能保持登录，请检查浏览器是否允许 Cookie'
    }
  } catch (error) {
    if (active) {
      errorMessage.value = error instanceof ApiError ? error.message : '未能确认登录结果'
    }
  } finally {
    input.password = ''
    if (active) submitting.value = false
  }
}
</script>

<template>
  <main class="account-page">
    <section class="account-form">
      <template v-if="session.phase === 'unknown' || session.phase === 'loading'">
        <p role="status">正在确认登录状态…</p>
      </template>

      <template v-else-if="session.phase === 'error'">
        <h1>暂时无法访问账户</h1>
        <p role="alert">{{ session.message }}</p>
        <button type="button" @click="session.restore()">重试</button>
      </template>

      <template v-else-if="session.user">
        <h1>当前账户</h1>
        <p>{{ session.user.email }}</p>
        <button type="button" :disabled="session.loggingOut" @click="session.signOut()">
          {{ session.loggingOut ? '退出中…' : '退出登录' }}
        </button>
      </template>

      <form v-else :aria-busy="submitting" @submit.prevent="submit">
        <h1>登录</h1>
        <fieldset :disabled="submitting">
          <label for="login-email">邮箱</label>
          <input id="login-email" v-model="email" name="email" type="email"
            autocomplete="email" maxlength="320" required />

          <label for="login-password">密码</label>
          <input id="login-password" v-model="password" name="password" type="password"
            autocomplete="current-password" maxlength="128" required />

          <button type="submit">{{ submitting ? '登录中…' : '登录' }}</button>
        </fieldset>
        <p v-if="errorMessage" role="alert">{{ errorMessage }}</p>
        <p><RouterLink to="/register">创建账户</RouterLink></p>
      </form>
    </section>
  </main>
</template>
```

进入登录页面先查询 /me；401 显示表单，200 显示真实账户和退出操作，服务故障显示重试。POST 登录返回 200 后再查询 /me，确认浏览器确实建立了会话，不只相信前一条响应。密码不 trim；登录不重复执行注册的 8–20 字符规则，以兼容已有账号。

页面卸载时不更新旧页面错误；但若登录请求已经在服务器执行，跳转或断开不保证撤销登录。返回页面再查询实际状态。

### 2.4.4 公共账户样式与路由：B

在 src/shared/styles.css 保留既有基础样式，追加以下账户样式；然后删除 RegisterView.vue 原本整个 style scoped 块，避免两套相同布局。新页面不另抄一套私有控件样式：

```css
.account-page {
  min-height: 100dvh;
  display: grid;
  place-items: center;
  padding: 24px;
}
.account-form { width: min(100%, 360px); }
.account-form h1 { margin: 0 0 24px; font-size: 24px; }
.account-form fieldset {
  display: grid;
  gap: 10px;
  border: 0;
  padding: 0;
  margin: 0;
  min-width: 0;
}
.account-form label:not(:first-child) { margin-top: 8px; }
.account-form small { color: var(--muted); }
.account-form button { margin-top: 12px; }
.account-form p { overflow-wrap: anywhere; }
.account-form [role='alert'] { color: var(--danger); }
.account-form [role='status'] { color: var(--success); }
```

router/index.ts 改为：

```ts
import { createRouter, createWebHistory } from 'vue-router'

const router = createRouter({
  history: createWebHistory(import.meta.env.BASE_URL),
  routes: [
    { path: '/', redirect: '/login' },
    {
      path: '/login',
      name: 'login',
      component: () => import('@/modules/identity/LoginView.vue'),
    },
    {
      path: '/register',
      name: 'register',
      component: () => import('@/modules/identity/RegisterView.vue'),
    },
  ],
})

export default router
```

main.ts 已先安装 Pinia 再安装 Router，无需重复 createPinia；App.vue 保留 RouterView。当前只有公开账户页面，不创建无业务内容的 requiresAuth 路由。后续受保护页面再接会话守卫，后端仍独立做权限检查。[Vue Router 守卫](https://router.vuejs.org/guide/advanced/navigation-guards.html)

RegisterView.vue 的 script 增加 import { RouterLink } from 'vue-router'，在成功/错误提示后、form 内增加：

```vue
<p><RouterLink to="/login">已有账户？登录</RouterLink></p>
```

### 2.4.5 验收与测试状态

用户运行前后端，打开 http://127.0.0.1:5173/login，统一使用 127.0.0.1，避免 localhost 不在来源白名单。输入已注册测试账号：

1. 未登录页面显示表单；正确登录后 /me 返回真实账户。
2. 刷新仍显示当前账户，不读取 localStorage token。
3. 错误密码显示后端 401，不能假装成功；密码框清空后可重新填写。
4. 退出后显示登录表单，刷新仍未登录；旧 token 重放仍须完成 2.3 后端验收。
5. 服务故障时显示状态无法确认和重试，不伪装为未登录；恢复后点击重试重新查询。
6. 退出期间快速重复点击不多次发请求，较早的 /me 响应不能恢复已退出身份。
7. 1440/1280/390、200% 缩放和键盘操作按统一规范检查。

在 frontend 执行 npm run test:unit -- --run 和 npm run build。用户随后明确授权助手完成账户链路：现有源码已增加 AccountLayout.vue 与 PasswordInput.vue，共用布局、密码显示切换及状态样式；上面代码是学习过程中的最小版本，重新修改时应保留当前组件，不整段覆盖回旧界面。

实际验证与未完成范围以 handoff.md 为准。新增 LoginView.spec.ts 覆盖登录错误、Cookie 未保持、服务故障、登录退出及旧请求竞争；test_auth.py 覆盖来源校验、Cookie 与 PostgreSQL 会话链路。

### 2.4.6 本机排错与真实数据库回归

- 登录 401 / invalid_credentials：邮箱或密码不匹配，不是 Cookie 或 Axios 请求地址错误。注册 409 不会覆盖原密码；注册和登录必须使用同一组信息。
- 未登录时 /me 返回 401 是正常状态，页面应显示登录表单。
- 已复现 HTTPX 默认读取代理时，本机接口返回空正文 502；同一接口设置 trust_env=False 后正常。仅本机诊断使用此参数，不修改全局代理设置。
- PowerShell 中不要把含 input()/getpass() 的脚本通过管道传给 python -，因为标准输入已用来读取脚本。需要交互时保存为文件或正确传递 python -c；真实密码不要粘贴到聊天或命令历史。

已有本地数据库和迁移时，在 backend 运行：

```powershell
$env:DATAPILOT_TEST_DATABASE = '1'
uv run --locked pytest -q
Remove-Item Env:DATAPILOT_TEST_DATABASE
```

PostgreSQL 集成测试使用真实路由、服务和表结构，但所有数据位于外层回滚事务；不执行迁移、不清空现有表。默认不设置开关时跳过该测试。CI 在临时数据库迁移完成后单独启用。生产环境不可用作测试库。

注册密码规则仍为 8–20 个字符，至少一个字母或符号。没有新增依赖或更换技术栈；Cookie 参数参照 [Starlette 官方响应文档](https://starlette.dev/responses/)，表单绑定参照 [Vue 官方表单文档](https://vuejs.org/guide/essentials/forms)。登录限流、账户审计、密码找回和业务资源权限不属于已验收能力。

## 2.5 登录限流：A，用户手写

2.4 的注册、登录、恢复、退出已完成，用户也已反馈真实登录成功。本节新增登录尝试配额，不修改原账户密码，不新增 Redis。以下是待手写的教程，不代表源码已经实现。

### 2.5.1 先明确规则

每个来源 IP：60 秒最多 10 次；每个规范化邮箱：60 秒最多 5 次。两项同时满足才能验证密码，超出返回 429 和 Retry-After（还需等待的秒数）。成功和失败都消耗次数；不在成功时清零，不透露邮箱是否存在。窗口从该键第一次请求开始，期间被拒绝不会延长窗口。

这是学习阶段的固定窗口默认值，不是通用生产阈值：公司多人共用出口会共享 IP 配额；固定窗口边界可以出现短时突发；攻击者也可能耗尽某邮箱的短时配额。上线还需入口限流、监控和恢复策略。仅限制 IP 无法防止换 IP 猜同一账户，所以同时限制邮箱。[OWASP 登录节流](https://cheatsheetseries.owasp.org/cheatsheets/Authentication_Cheat_Sheet.html)

必须掌握两点：数据库原子更新防止并发漏计；计数事务先提交，错误密码不能把计数一起回滚。参数绑定、迁移命令属于 B；窗口策略的生产调优属于 C。

### 2.5.2 增加计数表

backend/app/modules/identity/models.py 的 sqlalchemy 导入补 Integer，文件末尾增加：

```python
class LoginRateBucket(Base):
    __tablename__ = "login_rate_buckets"

    # ip:摘要 或 email:摘要；不保存明文邮箱/IP，但摘要不等于匿名化。
    key: Mapped[str] = mapped_column(String(80), primary_key=True)
    attempts: Mapped[int] = mapped_column(Integer)
    resets_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), index=True
    )
```

迁移入口已经导入 identity.models，不需要再加一份导入。在 backend 执行：

```powershell
uv run --locked alembic revision --autogenerate -m "add login rate buckets"
```

先打开新迁移，确认 upgrade 只新增 login_rate_buckets 及 resets_at 索引，down_revision 指向当前会话表迁移；不能出现删除 users/login_sessions。确认后执行：

```powershell
uv run --locked alembic upgrade head
uv run --locked alembic check
```

### 2.5.3 原子扣配额

backend/app/modules/identity/repository.py 的 sqlalchemy 导入补 text，在末尾增加：

```python
async def consume_login_bucket(
    session: AsyncSession,
    key: str,
    limit: int,
) -> int:
    statement = text("""
        INSERT INTO login_rate_buckets AS bucket
            (key, attempts, resets_at)
        VALUES (:key, 1, now() + interval '60 seconds')
        ON CONFLICT (key) DO UPDATE SET
            attempts = CASE
                WHEN bucket.resets_at <= now() THEN 1
                ELSE least(bucket.attempts + 1, :limit + 1)
            END,
            resets_at = CASE
                WHEN bucket.resets_at <= now()
                    THEN now() + interval '60 seconds'
                ELSE bucket.resets_at
            END
        RETURNING CASE
            WHEN attempts > :limit THEN
                greatest(1, ceil(extract(epoch FROM (resets_at - now())))::integer
            ELSE 0
        END
    """)
    # 0 表示放行；正整数表示还需等待多少秒。
    return int(await session.scalar(statement, {"key": key, "limit": limit}))
```

这里写一条参数化 SQL，便于看清关键操作；不是拼接用户输入。ON CONFLICT 表示键已存在就更新该行；数据库处理同键并发，不使用“先查询次数、再加一”的两步写法。least 将被拒绝时的次数封顶，不让长时间攻击持续累加。now() 使用数据库事务时间，多个后端进程共享同一计数。[PostgreSQL 18 INSERT](https://www.postgresql.org/docs/18/sql-insert.html)

backend/app/modules/identity/service.py 增加 `from hashlib import sha256`，现有 repository 导入列表补 consume_login_bucket，末尾增加：

```python
async def check_login_rate(
    session: AsyncSession,
    source_ip: str,
    email: str,
) -> int:
    buckets = (
        ("ip", source_ip, 10),
        ("email", email.lower(), 5),
    )
    retry_after = 0

    # 必须先提交计数，再由路由决定返回 429 或验证密码。
    async with session.begin():
        for scope, value, limit in buckets:
            digest = sha256(value.encode()).hexdigest()
            retry_after = await consume_login_bucket(
                session, f"{scope}:{digest}", limit
            )
            if retry_after:
                break

    return retry_after
```

同一请求先查 IP，再查邮箱，保持锁获取顺序一致。IP 已耗尽就不再写邮箱键。此函数返回时计数事务已经提交，之后 login_user 可以正常开启自己的事务；不要把整个过程包在 login_user 的同一个事务中。

### 2.5.4 接入登录路由和响应头

backend/app/core/exception_handlers.py 将 ApiError 类替换为：

```python
class ApiError(Exception):
    def __init__(
        self,
        status_code: int,
        code: str,
        message: str,
        *,
        headers: dict[str, str] | None = None,
    ):
        super().__init__(code)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.headers = headers or {}
```

同文件 install_error_handlers 内的 api_error_handler 替换为以下内容，保留其他处理器：

```python
    @app.exception_handler(ApiError)
    async def api_error_handler(request: Request, exc: ApiError) -> JSONResponse:
        response = error_response(exc.status_code, exc.code, exc.message)
        response.headers.update(exc.headers)
        return response
```

headers 是后端代码指定的响应头，不从用户输入直接复制。原来的 ApiError 调用仍兼容。

backend/app/modules/identity/router.py 的 service 导入列表补 check_login_rate；login 函数内在 `settings = request.app.state.settings` 之后、原来的 try 之前插入：

```python
    source_ip = request.client.host if request.client else "unknown"
    retry_after = await check_login_rate(session, source_ip, str(data.email))
    if retry_after:
        raise ApiError(
            429,
            "login_rate_limited",
            f"登录尝试过于频繁，请在 {retry_after} 秒后重试",
            headers={
                "Retry-After": str(retry_after),
                "Cache-Control": "no-store",
            },
        )
```

只修改 login 函数，不要误插到 register 或 me。登录装饰器 responses 补 `429: {"model": ErrorResponse}`。已有 Axios 错误适配会展示后端 message，不需要新增前端依赖或自动重试；当前不做倒计时按钮。

本地使用下面的启动命令；如果服务正在运行，由你停止旧进程后再启动，避免端口冲突：

```powershell
uv run --locked uvicorn app.main:create_app --factory --reload --host 127.0.0.1 --port 8000 --no-proxy-headers
```

--no-proxy-headers 表示不把客户端带来的 X-Forwarded-For 当真实 IP。本机 Vite 请求统一视作回环来源，这是当前本地测试预期。生产需单独配置可信反向代理、覆盖转发头并限制后端直连，不能照搬成本机方案或信任任意来源。[Uvicorn 代理头设置](https://uvicorn.dev/settings/)

### 2.5.5 同步测试并验收

现有 tests/test_auth.py 的 client fixture 是无数据库 HTTP 契约测试：它的 session 为 None，新增数据库限流后需要隔离这一层。把 `def client():` 改成 `def client(monkeypatch):`，并在创建 app 前加入：

```python
    async def allow_login(*args):
        return 0

    monkeypatch.setattr(router, "check_login_rate", allow_login)
```

这只让原先的 Cookie/来源校验单元测试继续独立运行，不代表限流通过。在同一测试文件追加真正的 429 HTTP 契约测试：

```python
def test_rate_limit_blocks_password_verification(client, monkeypatch):
    from unittest.mock import AsyncMock

    verify_login = AsyncMock()
    monkeypatch.setattr(router, "check_login_rate", AsyncMock(return_value=30))
    monkeypatch.setattr(router, "login_user", verify_login)

    response = client.post(
        "/api/v1/auth/login",
        headers=ORIGIN,
        json={"email": "test@example.com", "password": "Wrong-123!"},
    )
    assert response.status_code == 429
    assert response.headers["Retry-After"] == "30"
    assert response.json()["error"]["code"] == "login_rate_limited"
    verify_login.assert_not_awaited()
```

同文件的 PostgreSQL 集成测试直接调用 ASGI 应用。将它的 `httpx.ASGITransport(app=app)` 改为下面的写法，给每次测试独立的模拟来源标识，避免与开发浏览器共享 IP 配额；这只修改测试 transport，不修改真实服务的 IP 获取方式：

```python
httpx.ASGITransport(app=app, client=(f"auth-test-{uuid4().hex}", 12345))
```

在 backend 终端执行真实 HTTP 验收。这个脚本无交互输入，可以用管道；不会注册账户，不使用你的真实密码。测试邮箱加随机后缀，避免占用你自己的邮箱配额。IP 配额仍与浏览器共享，如果先前已测试过，需等窗口结束再试。

```powershell
@'
from uuid import uuid4
import httpx

email = f"limit-check-{uuid4().hex}@example.com"
with httpx.Client(
    base_url="http://127.0.0.1:8000",
    headers={"Origin": "http://127.0.0.1:8000"},
    trust_env=False,
    timeout=10,
) as client:
    for attempt in range(1, 7):
        response = client.post(
            "/api/v1/auth/login",
            json={"email": email, "password": "WrongOnly-123!"},
        )
        print(attempt, response.status_code, response.headers.get("Retry-After"))
'@ | uv run --locked python -
```

新窗口的预期：前 5 次 401，第 6 次 429 且 Retry-After 为正数。401 表示执行了凭据校验，429 表示在密码校验前被拦截。稍后用页面尝试时，已有 Axios 会显示等待提示。

再执行 `uv run --locked ruff check app migrations/env.py tests` 和 `uv run --locked pytest -q`。通过后发最后输出。后续还要验证真实数据库并发、窗口到期与多进程共享，当前单次顺序脚本不能冒充这些已验收。

计数表不是永久日志。后续维护任务按 resets_at 索引分批删除超过保留期的旧行；本节不把全表清理塞到每次登录请求。注册接口限流、审计和资源权限仍是后续范围，尚不能据此称账户防护已全部完成。

## 2.6 登录审计：A，用户手写

2.5 已通过真实 PostgreSQL 的顺序配额、邮箱大小写、换来源与设为过期后的恢复测试；后端全量 29 passed。并发、多进程与实际等待窗口边界没有专门验收。本节只新增登录成功与凭据失败记录，测试文件由助手在用户保存源码后维护，不提前代写业务代码。

### 2.6.1 事件与事务

审计记录回答“发生了什么、什么时候发生、关联哪个账户”。当前只记录 login_succeeded / login_failed。成功表示服务端会话创建并提交，不表示浏览器一定收到响应；失败表示凭据验证未通过，不区分邮箱不存在或密码错误。429、403、422、注册、退出及系统故障暂不纳入本节。

不保存密码、密码哈希、Cookie、会话 token 或整个请求体。用邮箱的 SHA256 摘要关联同一登录目标；摘要可被字典猜测，不是匿名化，仍应限制访问。失败记录 user_id 留空，不把未经验证的输入当作已认证身份。[OWASP 日志指南](https://cheatsheetseries.owasp.org/cheatsheets/Logging_Cheat_Sheet.html)

成功事件和会话同事务提交。凭据失败时先写失败事件、正常结束事务，再抛 InvalidCredentials。不能在事务内写完失败事件马上抛异常，否则事件也会回滚。审计写入失败时本节选择不返回登录成功，现有错误处理返回通用 500；可用性与审计完整性之间的选择应明确。

### 2.6.2 模型与迁移

在 backend/app/modules/identity/models.py 的 sqlalchemy 导入中补 CheckConstraint，末尾增加：

```python
class LoginAudit(Base):
    __tablename__ = "login_audits"
    __table_args__ = (
        CheckConstraint(
            "event IN ('login_succeeded', 'login_failed')",
            name="login_audits_event_check",
        ),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    event: Mapped[str] = mapped_column(String(32))
    account_key: Mapped[str] = mapped_column(String(64), index=True)

    # 删除账户后保留事件，但解除账户外键关联。
    user_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True
    )
```

在 backend 执行：

```powershell
uv run --locked alembic revision --autogenerate -m "add login audits"
```

检查 upgrade 只新增 login_audits、外键、检查约束与两个索引，down_revision 接当前限流迁移。没有其他表删除操作后，执行：

```powershell
uv run --locked alembic upgrade head
uv run --locked alembic check
```

### 2.6.3 写入函数

backend/app/modules/identity/repository.py 的 models 导入补 LoginAudit，末尾增加：

```python
async def insert_login_audit(session: AsyncSession, audit: LoginAudit) -> None:
    session.add(audit)
    await session.flush()  # 发出 INSERT，提交由 service 决定
```

backend/app/modules/identity/service.py 的 models 导入补 LoginAudit，repository 导入补 insert_login_audit。sha256 已由上一节导入，无需再建重复导入。

只替换现有 login_user 函数，保留其他服务函数：

```python
async def login_user(
    session: AsyncSession,
    data: LoginInput,
    ttl_seconds: int,
) -> tuple[UserOutput, SecretStr]:
    email = str(data.email).lower()
    account_key = sha256(email.encode()).hexdigest()
    outcome: tuple[UserOutput, SecretStr] | None = None

    async with session.begin():
        user = await find_user_by_email(session, email)
        stored_hash = user.password_hash if user else DUMMY_PASSWORD_HASH
        valid = await run_in_threadpool(
            password_hasher.verify,
            data.password.get_secret_value(),
            stored_hash,
        )

        if user is None or not valid:
            await insert_login_audit(
                session,
                LoginAudit(event="login_failed", account_key=account_key),
            )
        else:
            token = new_session_token()
            await insert_login_session(
                session,
                LoginSession(
                    user_id=user.id,
                    token_hash=hash_session_token(token),
                    expires_at=datetime.now(UTC) + timedelta(seconds=ttl_seconds),
                ),
            )
            await insert_login_audit(
                session,
                LoginAudit(
                    event="login_succeeded",
                    account_key=account_key,
                    user_id=user.id,
                ),
            )
            outcome = (UserOutput.model_validate(user), SecretStr(token))

    # 先提交失败事件，再通知路由返回 401。
    if outcome is None:
        raise InvalidCredentials

    return outcome
```

outcome 是“成功结果”，初始 None。只有密码正确且会话和审计都成功写入，才准备返回结果；离开 begin 时提交失败也不会返回它。路由仍按原来的 InvalidCredentials 返回 401，不需改前端。

### 2.6.4 验收与边界

保存并迁移后，由助手更新并执行测试：错误密码留下失败事件且没有会话；正确密码让事件与会话一起提交；审计写入异常时会话回滚且不发 Cookie。既有独立 HTTP 契约测试继续只验证路由，不冒充真实数据库行为。

2026-12-08 用户已保存业务源码及审计迁移，助手扩展原数据库集成场景并验证通过，全量仍为 29 个测试：失败事件保存、成功事件关联用户、模拟审计写入异常时真实会话回滚且不发 Cookie。助手没有代写业务源码或执行迁移。没有新审计查询接口或前端列表；不要临时把全量审计开放给所有用户。来源/请求关联、管理员查询权限、保留期限与清理、注册/退出等其他事件，以及防篡改归档仍是后续能力。现在数据库普通写权限并不等于不可篡改审计系统。


## 2.7 当前用户依赖：A，用户手写

本节把 /me 的身份校验提取为 identity 模块的公开 HTTP 依赖；行为保持原样。后续数据集路由通过它获取真实用户，再在数据集自己的服务/查询中校验 owner_id。身份认证不等于资源授权，本节不能称两用户数据隔离已完成。

### 2.7.1 新建身份依赖

用户创建 backend/app/modules/identity/dependencies.py：

```python
from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_session
from app.core.exception_handlers import ApiError
from app.modules.identity.errors import SessionNotAuthenticated
from app.modules.identity.schemas import UserOutput
from app.modules.identity.service import read_current_user


async def get_current_user(
    request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> UserOutput:
    try:
        return await read_current_user(
            session,
            request.cookies.get("datapilot_session"),
        )
    except SessionNotAuthenticated:
        raise ApiError(401, "not_authenticated", "请重新登录") from None


CurrentUserDep = Annotated[UserOutput, Depends(get_current_user)]
```

Depends 告诉 FastAPI 先执行函数，把返回值传给接口；Annotated 同时保留 UserOutput 类型和依赖声明。不要添加括号变成 Depends(get_current_user())。只捕获 SessionNotAuthenticated，数据库故障继续按 500 处理，不伪装成未登录。[FastAPI 当前用户依赖](https://fastapi.tiangolo.com/tutorial/security/get-current-user/)

这里直接引用 get_session，不从 router 导入 SessionDep，避免 router → dependencies → router 的循环依赖。read_current_user 已拥有并结束自己的查询事务，后续业务服务可再开启事务；不要将整个业务操作意外放进身份校验事务。返回公开 DTO，不把可变 ORM 用户对象跨模块传递。

### 2.7.2 修改 /me

backend/app/modules/identity/router.py 增加：

```python
from app.modules.identity.dependencies import CurrentUserDep
```

删除此文件里不再使用的 SessionNotAuthenticated 和 read_current_user 导入。保留其他错误与服务导入。

仅将 /me 装饰器和函数替换为：

```python
@router.get(
    "/me",
    response_model=UserOutput,
    responses={401: {"model": ErrorResponse}},
)
async def me(response: Response, user: CurrentUserDep) -> UserOutput:
    response.headers["Cache-Control"] = "no-store"
    return user
```

注册、登录不添加 CurrentUserDep，因为它们允许未登录用户访问。退出接口保留现有实现，不能为了复用而要求有效会话，否则匿名/过期状态的幂等退出会被改成 401。依赖不能在模块级缓存为全局当前用户，也不能替代 Cookie 写接口的 Origin 校验。

### 2.7.3 如何接资源权限

本节不提前创建 datasets 源码。后续创建数据集时，owner_id 由服务端使用 user.id 赋值，不接受前端指定归属；读取/修改/删除均在数据库查询中同时约束资源 ID 和 owner_id，不能只隐藏前端按钮。数据集列表也必须按 owner_id 过滤。

例如用户 A 登录后改请求中的数据集 ID，也不能读取用户 B 的数据；届时通过真实两个用户/两个资源测试验证。当前尚无数据集表，所以暂不展示虚假的权限通过结果，也不先创建 RBAC 或组织共享骨架。

### 2.7.4 验收

本次不新增表、不执行迁移、不安装依赖、不修改前端。保存后验证：未登录访问 /me 仍为 401；登录后读取本人身份；退出后恢复 401；数据库不可用不能假装成 401。新依赖不是新的登录流程，不应改变已完成的限流、审计和 Cookie 行为。

测试文件按用户授权由助手维护，等实际源码保存后补身份依赖行为测试并运行既有回归。2026-12-08 用户已保存依赖及 /me 接线，助手新增 5 个测试用例并运行全量 34 passed（含真实 PostgreSQL 集成），测试文件 Ruff 通过。新增验证缺失/非法 Cookie、有效用户注入、无效会话 401、模拟数据库故障 500 且不暴露异常；真实过期/撤销及注册登录回归继续通过。没有代改业务代码。之后进入数据集元数据及资源归属，上传解析按下一小节推进。


## 2.8 数据集元数据与归属：A，用户手写

先建可归属的数据集记录，不上传文件、不解析 CSV/Excel、不冒称数据已就绪。两个接口：POST /api/v1/datasets 创建；GET /api/v1/datasets/{id} 读取。未登录 401；他人资源与不存在资源统一 404，避免泄露存在性；无效参数 422。归属由后端从登录身份赋值，前端不能提交 owner_id。

### 2.8.1 当前要创建的文件

用户创建 backend/app/modules/datasets/ 以及 __init__.py（空文件）、models.py、schemas.py、service.py、router.py。仅创建这一步需要的文件。小模块的两条数据库操作先放自己的 service，不提前增加空 repository 层；复杂查询增长时再按需要提取。模块只能操作自己的 Dataset，不修改 identity 的用户表。

models.py：

```python
from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import DateTime, ForeignKey, String, func
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class Dataset(Base):
    __tablename__ = "datasets"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    owner_id: Mapped[UUID] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), index=True
    )
    name: Mapped[str] = mapped_column(String(120))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
```

RESTRICT 表示有数据集时不能直接物理删除用户。后续文件、历史任务与报告引用要经过明确清理流程，不能靠用户表级联删除来假装所有产物都清理了。当前没有删号接口。

schemas.py：

```python
from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class DatasetCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    name: str = Field(min_length=1, max_length=120)


class DatasetOutput(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    name: str
    created_at: datetime
```

去掉名称首尾空白后再检查长度；纯空白名称不能通过。请求没有 owner_id 字段，额外提交会返回 422。名称暂不设唯一约束，同一用户允许重名，资源用 UUID 区分。

### 2.8.2 服务与权限查询

service.py：

```python
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.datasets.models import Dataset
from app.modules.datasets.schemas import DatasetCreate, DatasetOutput


class DatasetNotFound(Exception):
    pass


async def create_dataset(
    session: AsyncSession,
    owner_id: UUID,
    data: DatasetCreate,
) -> DatasetOutput:
    async with session.begin():
        dataset = Dataset(owner_id=owner_id, name=data.name)
        session.add(dataset)
        await session.flush()
        result = DatasetOutput.model_validate(dataset)
    return result


async def read_dataset(
    session: AsyncSession,
    owner_id: UUID,
    dataset_id: UUID,
) -> DatasetOutput:
    async with session.begin():
        dataset = await session.scalar(
            select(Dataset).where(
                Dataset.id == dataset_id,
                Dataset.owner_id == owner_id,
            )
        )
        if dataset is None:
            raise DatasetNotFound
        return DatasetOutput.model_validate(dataset)
```

这里 owner_id 来自可信调用方传入的当前用户 ID，不能用请求 body 里的归属。查询把资源 ID 与 owner_id 放在同一个 WHERE 中；以后列表、修改、删除、版本、下载也必须检查，不能只保护详情接口。服务抛业务异常，不依赖 FastAPI；HTTP 404 由路由适配。

### 2.8.3 复用来源校验

当前 require_trusted_origin 定义在 identity/router.py。将整个函数剪切到 identity/dependencies.py，函数内容不改；该文件已有 Request、ApiError 导入。

```python
def require_trusted_origin(request: Request) -> None:
    settings = request.app.state.settings
    if request.headers.get("origin") not in settings.trusted_origins:
        raise ApiError(403, "untrusted_origin", "请求来源不被允许")
```

identity/router.py 从 dependencies 同时导入 CurrentUserDep、require_trusted_origin，删除原地函数定义。这是身份模块公开的 HTTP 依赖，其他模块不导入 identity/router.py，避免跨路由依赖。创建数据集是 Cookie 认证的写操作，仍需来源校验；登录身份依赖不替代 CSRF 防护。

### 2.8.4 路由

router.py：

```python
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_session
from app.core.exception_handlers import ApiError, ErrorResponse
from app.modules.identity.dependencies import CurrentUserDep, require_trusted_origin
from app.modules.datasets.schemas import DatasetCreate, DatasetOutput
from app.modules.datasets.service import DatasetNotFound, create_dataset, read_dataset

router = APIRouter(prefix="/api/v1/datasets", tags=["数据集"])
SessionDep = Annotated[AsyncSession, Depends(get_session)]


@router.post(
    "",
    status_code=201,
    response_model=DatasetOutput,
    dependencies=[Depends(require_trusted_origin)],
    responses={401: {"model": ErrorResponse}, 403: {"model": ErrorResponse},
               422: {"model": ErrorResponse}},
)
async def create(
    data: DatasetCreate,
    response: Response,
    user: CurrentUserDep,
    session: SessionDep,
) -> DatasetOutput:
    result = await create_dataset(session, user.id, data)
    response.headers["Cache-Control"] = "no-store"
    return result


@router.get(
    "/{dataset_id}",
    response_model=DatasetOutput,
    responses={401: {"model": ErrorResponse}, 404: {"model": ErrorResponse},
               422: {"model": ErrorResponse}},
)
async def read(
    dataset_id: UUID,
    response: Response,
    user: CurrentUserDep,
    session: SessionDep,
) -> DatasetOutput:
    try:
        result = await read_dataset(session, user.id, dataset_id)
    except DatasetNotFound:
        raise ApiError(404, "dataset_not_found", "数据集不存在") from None
    response.headers["Cache-Control"] = "no-store"
    return result
```

FastAPI 默认在一次请求内复用相同 get_session 依赖；身份查询函数已结束自己的事务，再由数据集服务开启业务事务，不共享全局 Session。缺少/非法 Origin 的写请求优先 403；有效 Origin 但未登录返回 401。

### 2.8.5 接线与迁移

backend/app/main.py 导入：

```python
from app.modules.datasets.router import router as datasets_router
```

在已有 include_router(identity_router) 后增加：

```python
    app.include_router(datasets_router)
```

backend/migrations/env.py 保留 identity 模型导入，另加：

```python
from app.modules.datasets import models as dataset_models  # noqa: F401
```

Alembic 只有导入模型后，才会把数据集表纳入 Base.metadata。不要删 identity 导入，否则自动生成可能建议删除原表。

在 backend 执行：

```powershell
uv run --locked alembic revision --autogenerate -m "add datasets"
```

检查 upgrade 只创建 datasets 表及 owner_id 索引，外键指向 users.id，down_revision 接当前审计迁移；确认无原表删除后执行：

```powershell
uv run --locked alembic upgrade head
uv run --locked alembic check
```

### 2.8.6 验收与下一步

保存源码与迁移后，助手按已有授权创建数据集测试：A 创建/读取成功；B 猜到 A 的 ID 仍为 404；不存在 ID 同样 404；未登录 401；伪造 owner_id 与空白名称 422；非可信 Origin 403。测试使用真实两个账户与会话，数据外层回滚，不要求用户提交真实凭据。

2026-12-08 用户已保存源码和迁移，助手新增 6 个测试，全量 40 passed（包含真实 PostgreSQL 两账户隔离场景），新测试文件 Ruff 通过。身份路由内重复来源校验仍待用户按 2.8.3 删除并改为导入。助手没有代写数据集业务代码或执行迁移。GET 列表、分页、上传、文件版本、解析及页面尚未实现；不能把只有名称的数据集称为已上传或可分析数据。下一节再接文件上传与版本记录。


## 2.9.1 上传准备：文件记录与数据集版本（A，用户手写）

已核对 identity/router.py 的重复 require_trusted_origin 已删除，改为导入公共依赖。本节只建立上传所需的数据结构，不接收文件、不生成假上传结果。

例如“销售数据”是 Dataset；今天上传 sales.csv 得到版本 1，明天再次上传得到版本 2。每个版本引用 Artifact 文件记录，实际 CSV 字节放文件存储，不塞进数据库字段。artifacts 模块负责文件存储生命周期，datasets 负责业务版本，遵循完整方案的模块边界。

### 文件模型

用户创建 backend/app/modules/artifacts/，新建空 __init__.py 和 models.py。models.py 内容：

```python
from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import BigInteger, CheckConstraint, DateTime, ForeignKey, String, func
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class Artifact(Base):
    __tablename__ = "artifacts"
    __table_args__ = (
        CheckConstraint("size_bytes >= 0", name="artifacts_size_check"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    owner_id: Mapped[UUID] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), index=True
    )
    original_name: Mapped[str] = mapped_column(String(255))
    storage_key: Mapped[str] = mapped_column(String(255), unique=True)
    size_bytes: Mapped[int] = mapped_column(BigInteger)
    sha256: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
```

original_name 只用作展示，不用它拼接磁盘路径；storage_key 后续由服务端随机生成，不能由用户指定。size_bytes 单位是字节，BigInteger 是 64 位整数；sha256 是实际接收到的文件内容摘要，用于完整性核对，不是登录密码哈希。不把摘要设为全局唯一，避免误将不同用户的同内容文件自动共享。

当前 Artifact 仅代表上传原文件的最小文件记录；产物分类、后端存储选择与清理流程按实际需求扩展。后续文件管理通过 artifacts 公开服务，不让 datasets 随意写 Artifact 表或拼接路径。

### 数据集版本模型

backend/app/modules/datasets/models.py 的 sqlalchemy 导入补 Integer、UniqueConstraint、CheckConstraint，文件末尾添加：

```python
class DatasetVersion(Base):
    __tablename__ = "dataset_versions"
    __table_args__ = (
        UniqueConstraint("dataset_id", "version_no", name="dataset_versions_number_key"),
        CheckConstraint("version_no >= 1", name="dataset_versions_number_check"),
        CheckConstraint(
            "status IN ('uploaded', 'processing', 'ready', 'failed')",
            name="dataset_versions_status_check",
        ),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    dataset_id: Mapped[UUID] = mapped_column(
        ForeignKey("datasets.id", ondelete="RESTRICT")
    )
    artifact_id: Mapped[UUID] = mapped_column(
        ForeignKey("artifacts.id", ondelete="RESTRICT"), index=True
    )
    version_no: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(20), default="uploaded")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
```

同一数据集版本号不能重复，不同数据集都可以从 1 开始。后续分配版本号要锁定该数据集行，再算下一个版本；单靠不加锁的 max+1 会产生并发竞争。唯一约束是最后防线，不代表已实现自动重试。

uploaded 只表示文件已接收，processing 表示解析中，ready 才可用于分析，failed 表示解析失败；这些只是状态定义，目前还没有上传/解析代码。原文件引用和版本号后续不允许覆写，解析状态可以受控更新。版本通过父数据集授权；仅有 artifact 外键并不能保证所有者一致，上传服务仍须检查父数据集和文件归属，不能接收任意用户提供的 artifact_id。

RESTRICT 防止直接删除仍有版本的父数据集或被版本引用的文件记录；具体归档、清除及磁盘文件删除策略以后通过公开服务实现。

### 注册模型并迁移

backend/migrations/env.py 保留现有模型导入，增加：

```python
from app.modules.artifacts import models as artifact_models  # noqa: F401
```

后台进程也要登记这份模型：在 backend/app/main.py 导入区增加同一行。这是应用装配入口登记元数据，不要求其他业务模块导入 artifacts 私有模型；否则后续首次使用 DatasetVersion 外键时，进程的 Base.metadata 可能尚无 artifacts 表定义。

在 backend 执行：

```powershell
uv run --locked alembic revision --autogenerate -m "add artifacts and dataset versions"
```

检查只新增 artifacts、dataset_versions 和它们的约束/索引，依赖顺序为先 artifacts 后 dataset_versions，不删除已有表；down_revision 接现有 datasets 迁移。确认后执行：

```powershell
uv run --locked alembic upgrade head
uv run --locked alembic check
```

当前没有新接口，没有前端变化，也没有真正上传文件。无需安装上传依赖、启动 Worker 或 Redis。本节只写教程并检查语法，源码/迁移由用户完成；测试由助手随后检查模型和迁移再补。下一小节实现 artifacts 的受控接收与存储，再绑定版本；文件大小、生成存储键、路径边界、失败清理和数据库提交失败后的残留处理必须一起考虑。

## 2.9.2 上传原文件并创建版本

本节一次完成配置、文件存储、版本事务和上传接口。A：归属校验、分块大小限制、失败清理、版本号加锁分配；B：接口声明与返回模型。你创建文件并手写代码，依赖、迁移和运行由你操作。助手只维护本教程。

### 先准备配置与依赖

在 backend 执行：

```powershell
uv add python-multipart
uv run --locked alembic upgrade head
uv run --locked alembic check
```

python-multipart 用于解析 multipart/form-data 文件表单。UploadFile 提供类文件对象，适合分块读取；它不是上传入口的总请求体限制。[FastAPI 文件上传文档](https://fastapi.tiangolo.com/tutorial/request-files/)

backend/app/core/config.py 的 Settings 中增加：

```python
    storage_dir: Path = BACKEND_DIR / "storage"
    upload_max_bytes: int = Field(
        default=10 * 1024 * 1024,  # 10 MiB
        ge=1,
        le=100 * 1024 * 1024,
    )
```

根目录 .gitignore 增加 `/backend/storage/`。不用现在创建 storage 目录，也不用添加环境变量；代码会在首次上传时创建目录。自定义 STORAGE_DIR 时使用绝对路径，不能放进前端静态资源目录或通过 StaticFiles 公开整个目录。

backend/app/main.py 导入区补上上一节要求的登记导入：

```python
from app.modules.artifacts import models as artifact_models  # noqa: F401
```

### 文件模块：保存字节并登记元数据

创建 backend/app/modules/artifacts/service.py：

```python
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import BinaryIO
from uuid import UUID, uuid4

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.artifacts.models import Artifact


class UploadRejected(Exception):
    def __init__(self, status_code: int, code: str, message: str):
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message


@dataclass(frozen=True)
class StoredFile:
    original_name: str
    storage_key: str
    size_bytes: int
    sha256: str


def store_upload(
    source: BinaryIO,
    filename: str | None,
    storage_dir: Path,
    max_bytes: int,
) -> StoredFile:
    # 原文件名仅作展示；同时处理 Windows 和 Unix 路径分隔符
    name = (filename or "").replace("\\", "/").rsplit("/", 1)[-1]
    if not name or len(name) > 255 or any(ord(c) < 32 for c in name):
        raise UploadRejected(422, "invalid_filename", "文件名不合法")
    if Path(name).suffix.lower() not in {".csv", ".xlsx"}:
        raise UploadRejected(415, "unsupported_file_type", "仅支持 CSV 和 XLSX 文件")

    root = storage_dir.resolve()
    root.mkdir(parents=True, exist_ok=True)
    storage_key = uuid4().hex  # 磁盘路径不用用户文件名
    destination = root / storage_key
    digest = sha256()
    size = 0
    temporary: Path | None = None

    try:
        with NamedTemporaryFile(dir=root, prefix=".upload-", delete=False) as target:
            temporary = Path(target.name)
            source.seek(0)
            while chunk := source.read(64 * 1024):
                size += len(chunk)
                if size > max_bytes:
                    raise UploadRejected(413, "file_too_large", "文件超过上传大小限制")
                target.write(chunk)
                digest.update(chunk)

            if size == 0:
                raise UploadRejected(422, "empty_file", "不能上传空文件")

        # 关闭后在同一目录重命名，兼容 Windows
        temporary.rename(destination)
        temporary = None
    finally:
        # 超限、空文件或读写失败时，清理本次未完成文件
        if temporary is not None:
            temporary.unlink(missing_ok=True)

    return StoredFile(name, storage_key, size, digest.hexdigest())


async def register_file(
    session: AsyncSession,
    owner_id: UUID,
    stored: StoredFile,
) -> UUID:
    # 参加调用方的事务，不在这里自行提交
    artifact = Artifact(
        owner_id=owner_id,
        original_name=stored.original_name,
        storage_key=stored.storage_key,
        size_bytes=stored.size_bytes,
        sha256=stored.sha256,
    )
    session.add(artifact)
    await session.flush()
    return artifact.id
```

BinaryIO 表示按字节读的文件对象；StoredFile 是不可修改的数据结果，不是 ORM 表。64 KiB 是每次读取大小，10 MiB 是总文件限制。哈希累计实际收到的字节。扩展名检查只筛选入口，不能证明文件内容有效；改后缀的假 Excel 必须在下一节解析时拒绝。当前不支持旧的 .xls。

完成后的文件没有公开 URL。此阶段若随后数据库登记失败，保留完整文件用于对账，不在不确定提交结果时立即删除。数据库和磁盘不是同一个事务；进程被强杀也可能留下临时文件。后续必须补安全的残留对账清理、存储配额和持久恢复，当前不能称为生产上传闭环。

### 数据集模块：在一个事务中登记文件和版本

backend/app/modules/datasets/schemas.py 末尾增加：

```python
class DatasetVersionOutput(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    dataset_id: UUID
    version_no: int
    status: str
    created_at: datetime
```

backend/app/modules/datasets/service.py 增加导入；把原有 sqlalchemy 的 select 导入改成 func, select，保留已有函数：

```python
from sqlalchemy import func, select

from app.modules.artifacts.service import StoredFile, register_file
from app.modules.datasets.models import DatasetVersion
from app.modules.datasets.schemas import DatasetVersionOutput
```

文件末尾增加：

```python
async def create_uploaded_version(
    session: AsyncSession,
    owner_id: UUID,
    dataset_id: UUID,
    stored: StoredFile,
) -> DatasetVersionOutput:
    async with session.begin():
        # 同一个数据集的上传串行分配版本号；同时重新确认归属
        dataset = await session.scalar(
            select(Dataset)
            .where(Dataset.id == dataset_id, Dataset.owner_id == owner_id)
            .with_for_update()
        )
        if dataset is None:
            raise DatasetNotFound

        latest = await session.scalar(
            select(func.max(DatasetVersion.version_no)).where(
                DatasetVersion.dataset_id == dataset_id
            )
        )
        artifact_id = await register_file(session, owner_id, stored)
        version = DatasetVersion(
            dataset_id=dataset_id,
            artifact_id=artifact_id,
            version_no=(latest or 0) + 1,
            status="uploaded",
        )
        session.add(version)
        await session.flush()
        result = DatasetVersionOutput.model_validate(version)

    return result
```

with_for_update 是 PostgreSQL 行锁；只有该数据集的版本分配互相等待，其他数据集可继续。所有创建版本的入口都必须遵守这条锁规则。文件写入在事务外完成，避免持有数据库锁等待整个文件复制。文件记录和版本记录共用事务，任何一个写入失败都会回滚；跨模块只调用 artifacts 的公开服务，不直接写它的表。[SQLAlchemy 事务说明](https://docs.sqlalchemy.org/en/21/orm/session_transaction.html)

### 接上传接口

backend/app/modules/datasets/router.py 增加这些导入，已有同名导入合并：

```python
from fastapi import File, Request, UploadFile
from starlette.concurrency import run_in_threadpool

from app.modules.artifacts.service import UploadRejected, store_upload
from app.modules.datasets.schemas import DatasetVersionOutput
from app.modules.datasets.service import create_uploaded_version
```

末尾增加路由：

```python
@router.post(
    "/{dataset_id}/versions",
    status_code=201,
    response_model=DatasetVersionOutput,
    dependencies=[Depends(require_trusted_origin)],
    responses={
        code: {"model": ErrorResponse}
        for code in (401, 403, 404, 413, 415, 422)
    },
)
async def upload_version(
    dataset_id: UUID,
    request: Request,
    response: Response,
    user: CurrentUserDep,
    session: SessionDep,
    file: Annotated[UploadFile, File()],
) -> DatasetVersionOutput:
    settings = request.app.state.settings
    try:
        # 先查归属，避免为其他账户的数据集写入持久存储
        await read_dataset(session, user.id, dataset_id)
        stored = await run_in_threadpool(
            store_upload,
            file.file,
            file.filename,
            settings.storage_dir,
            settings.upload_max_bytes,
        )
        result = await create_uploaded_version(
            session, user.id, dataset_id, stored
        )
    except DatasetNotFound:
        raise ApiError(404, "dataset_not_found", "数据集不存在") from None
    except UploadRejected as error:
        raise ApiError(error.status_code, error.code, error.message) from None
    finally:
        await file.close()

    response.headers["Cache-Control"] = "no-store"
    return result
```

run_in_threadpool 把同步磁盘读写放到线程池，避免在异步接口里直接阻塞事件循环。线程函数只处理文件，不访问 AsyncSession。接口无需传 owner_id、artifact_id 或 version_no；这些由服务器确定。

注意：UploadFile 在进入函数前已经由框架接收并暂存，函数里的 10 MiB 检查仅限制本次持久保存。入口总请求体上限、上传超时、并发/用户存储配额仍须在后续入口治理中实现，不能将本节代码描述为抗大请求攻击已完成。文件名不会进入存储路径，也不挂静态目录，但部署用户仍须独占并保护 storage 目录。

### 一次验收这条链路

在 backend 执行启动命令，保留现有参数：

```powershell
uv run --locked uvicorn app.main:create_app --factory --reload --host 127.0.0.1 --port 8000 --no-proxy-headers
```

用浏览器打开 http://127.0.0.1:8000/docs。先在 POST /api/v1/auth/login 登录，浏览器保存 Cookie；已有前端会话可先试 GET /api/v1/auth/me。POST /api/v1/datasets 创建一个数据集，复制响应 id。新建一个本地 CSV，内容如下：

```csv
year,quarter,region,sales
2025,2,华东,100
2025,2,华西,200
2025,3,华东,80
```

在 POST /api/v1/datasets/{dataset_id}/versions 填入 id 并选择文件，执行两次。Swagger 同源请求带 Origin 时可直接使用；如果写接口报 untrusted_origin，先看 Network 的 Origin，不要删掉来源校验。使用现有前端同源代理调用可保留正常的 Origin。

预期两次均 201，version_no 分别 1 和 2，status 都为 uploaded，id 不同；storage 中出现两个随机文件名。响应不包含服务器绝对路径。空文件 422，非 csv/xlsx 扩展名 415，超过 10 MiB 的文件 413；这些失败不创建版本。此时尚未解析数字，也没有质量报告或前端上传页面。

反馈两次成功响应与 alembic check 结果即可；助手随后查看实际保存代码并补测试，验证越权、版本分配和失败回滚。真实并发、请求中断、提交结果不确定和残留清理尚未验收，不要求你现在反复手动造同类案例。
