# 01 · 流式聊天

当前状态：用户已手写 main.py 的 GET /health。整个 demo 共用根目录 .venv、pyproject.toml 和 uv.lock。已验证共享解释器、应用导入和函数返回；HTTP响应尚未验收。

目标：页面发送问题，后端调用模型，逐段显示回答，并能取消。分四小步做：普通接口 → 非流式模型调用 → 流式响应 → 页面与取消。当前只做第一步。

## 第一步：环境与普通接口

在 demo 根目录统一管理环境；配置已迁移，以下命令用于按锁文件恢复：

```powershell
Set-Location 'G:\PracticalProject\DataPilot\demo'
uv sync --locked
```

- 所有实验共用一个环境，不再在实验子目录运行 uv init。
- 新增依赖在 demo 根目录执行 uv add；更新后检查已完成实验的兼容性。
- FastAPI 定义 HTTP 接口，Uvicorn 运行应用服务。

共享环境已按原锁文件重建：Python 3.12.0、FastAPI 0.165.2、Uvicorn 0.55.0。IDE解释器选择 demo/.venv/Scripts/python.exe。旧实验 .venv 删除被自动审批策略拒绝，暂留待清理；已验证下述 uv run 使用的是共享环境。

你已手写的 `main.py` 实现了以下普通接口：

1. 从 fastapi 导入 FastAPI 类。
2. 实例化应用，变量命名为 app。
3. 注册 GET /health 路径，函数返回字典，内容为 status 对应 ok。

写好后启动：

```powershell
Set-Location 'G:\PracticalProject\DataPilot\demo\01-streaming-chat'
uv run --locked uvicorn main:app --reload --host 127.0.0.1 --port 8000
```

`main:app` 表示 main.py 中的 app 对象；`--reload` 仅用于开发时监测修改；127.0.0.1 只监听本机；8000 是端口。端口被占用时换一个空闲端口，不停止已有服务。

浏览器访问 http://127.0.0.1:8000/health，预期收到 status 为 ok 的 JSON。不存在的路径应返回404。此步骤不接模型、不需要密钥、不建前端。

完成后先审查你实际写的 main.py 和运行结果，再进入第二步。模型调用、流式协议和取消逻辑不预先代写。
