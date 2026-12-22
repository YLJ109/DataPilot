"""Windows local launcher for the original DataPilot checkout."""

import _winapi
import json
import msvcrt
import os
import shutil
import socket
import subprocess as sp
import sys
import time
from contextlib import ExitStack
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import ProxyHandler, Request, build_opener

ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "backend"
FRONTEND = ROOT / "frontend"
LOGS = BACKEND / "storage" / "launcher"
HOST = "127.0.0.1"
API = f"http://{HOST}:8001"
WEB = f"http://{HOST}:5174"
EXECUTOR = f"http://{HOST}:8090"
HTTP = build_opener(ProxyHandler({}))


def docker(*args):
    return sp.check_output(["docker", *args], cwd=ROOT, text=True).strip()


def stop_tree(process):
    if process.poll() is None:
        sp.run(["taskkill", "/PID", str(process.pid), "/T", "/F"], check=False, stdout=sp.DEVNULL)
        process.wait(timeout=10)


def supervise(owner):
    sys.path.insert(0, str(BACKEND))
    from app.core.config import Settings

    settings = Settings()
    db = urlsplit(settings.database_url.get_secret_value())
    if (
        settings.environment != "development"
        or db.hostname not in (HOST, "localhost")
        or db.port != 15432
        or db.path != "/datapilot"
    ):
        raise RuntimeError("仅支持本机 15432 端口的 DataPilot 开发库。")
    token = (
        settings.execution_token.get_secret_value() if settings.execution_token else ""
    )
    token_file = BACKEND / ".execution-token"
    if (
        len(token) < 32
        or not token_file.exists()
        or token_file.read_text(encoding="utf8").strip() != token
    ):
        raise RuntimeError(
            "请检查 backend/.execution-token 与 backend/.env 的执行密钥配置。"
        )
    vite = FRONTEND / "node_modules/vite/bin/vite.js"
    node = shutil.which("node")
    if not node or not vite.exists():
        raise RuntimeError("请安装 Node.js 并在 frontend 下运行 npm ci。")
    processes = {}
    env = dict(
        os.environ,
        WORKER_ENABLED="false",
        EXECUTION_URL=EXECUTOR,
        TRUSTED_ORIGINS=json.dumps([WEB, API]),
    )
    since = datetime.now(UTC).isoformat()

    def check():
        if _winapi.WaitForSingleObject(owner, 0) == _winapi.WAIT_OBJECT_0:
            raise SystemExit(0)
        for name, child in processes.items():
            if child.poll() is not None:
                raise RuntimeError(f"{name} 已退出，请查看 {LOGS / (name + '.log')}")

    def wait(label, request):
        deadline = time.monotonic() + 45
        while time.monotonic() < deadline:
            check()
            try:
                with HTTP.open(request, timeout=2) as response:
                    if label == "web" or json.load(response).get("status") == "ready":
                        return
            except OSError:
                pass
            time.sleep(0.3)
        raise RuntimeError(f"{label} 未就绪，日志目录 {LOGS}")

    with ExitStack() as stack:
        lock = stack.enter_context((LOGS / "instance.lock").open("a+b"))
        try:
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            raise RuntimeError("DataPilot 已启动，请使用原窗口。") from None
        for port in (5174, 8001, 8090):
            with socket.socket() as sock:
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
                try:
                    sock.bind((HOST, port))
                except OSError:
                    raise RuntimeError(
                        f"端口 {port} 被占用，请检查已有服务。"
                    ) from None

        def launch(name, command, cwd=BACKEND, environment=env):
            check()
            with (LOGS / (name + ".log")).open("ab") as log:
                child = sp.Popen(
                    command,
                    cwd=cwd,
                    env=environment,
                    stdin=sp.DEVNULL,
                    stdout=log,
                    stderr=sp.STDOUT,
                    creationflags=sp.CREATE_NO_WINDOW,
                )
            processes[name] = child
            stack.callback(stop_tree, child)

        print("正在检查 Docker 和独立开发数据库…")
        docker("info", "--format", "{{.ServerVersion}}")
        if not docker("image", "ls", "-q", settings.execution_image):
            print("首次构建分析沙箱…")
            sp.run(
                [
                    "docker",
                    "build",
                    "-f",
                    "backend/sandbox.Dockerfile",
                    "-t",
                    settings.execution_image,
                    "backend",
                ],
                cwd=ROOT,
                check=True,
            )
        check()
        if not docker("compose", "ps", "--status", "running", "-q", "postgres"):
            with socket.socket() as sock:
                if sock.connect_ex((HOST, 15432)) == 0:
                    raise RuntimeError("15432 已被其他数据库占用。")
            docker("compose", "up", "-d", "--no-recreate", "postgres")
            container = docker("compose", "ps", "-q", "postgres")
            if not container:
                raise RuntimeError("开发数据库启动失败。")
            stack.callback(docker, "stop", container)
        docker(
            "compose",
            "up",
            "-d",
            "--no-recreate",
            "--wait",
            "--wait-timeout",
            "60",
            "postgres",
        )
        python = [sys.executable, "-X", "utf8", "-u", "-m"]
        uvicorn = [*python, "uvicorn", "--host", HOST]
        executor_env = dict(os.environ, EXECUTION_TOKEN_FILE=str(token_file))
        executor_env.pop("EXECUTION_TOKEN", None)
        launch(
            "executor",
            [*uvicorn, "--port", "8090", "executor:app"],
            environment=executor_env,
        )
        launch("api", [*uvicorn, "--port", "8001", "--factory", "app.main:create_app"])
        wait(
            "executor",
            Request(EXECUTOR + "/health", headers={"Authorization": "Bearer " + token}),
        )
        wait("api", API + "/ready")
        launch("datasets", [*python, "app.modules.datasets.worker"])
        launch("worker", [*python, "app.worker", "--created-after", since])
        launch(
            "web",
            [node, vite, "--host", HOST, "--port", "5174", "--strictPort"],
            FRONTEND,
            dict(os.environ, API_PROXY_URL=API),
        )
        wait("web", WEB + "/login")
        print(f"DataPilot 已启动  {WEB}/login  接口 {API}/docs")
        print("分析服务只领取本次启动后的新任务。关闭窗口或按 Ctrl+C 停止。")
        while True:
            check()
            time.sleep(0.4)


def main():
    LOGS.mkdir(parents=True, exist_ok=True)
    if len(sys.argv) == 2:
        handle = _winapi.OpenProcess(0x00100000, False, int(sys.argv[1]))
        try:
            supervise(handle)
        finally:
            _winapi.CloseHandle(handle)
        return 0
    # Windows closes the whole console on X. An independent supervisor handles cleanup.
    path = LOGS / f"start-{os.getpid()}.log"
    with path.open("wb") as log, path.open("rb") as reader:
        supervisor = sp.Popen(
            [sys.executable, "-X", "utf8", "-u", __file__, str(os.getpid())],
            stdin=sp.DEVNULL,
            stdout=log,
            stderr=sp.STDOUT,
            creationflags=sp.CREATE_NO_WINDOW,
            env=dict(os.environ, PYTHONIOENCODING="utf-8"),
        )
        try:
            while supervisor.poll() is None:
                if output := reader.read():
                    print(output.decode("utf8", "replace"), end="", flush=True)
                time.sleep(0.25)
            print(reader.read().decode("utf8", "replace"), end="")
            return supervisor.returncode
        except KeyboardInterrupt:
            return 0


if __name__ == "__main__":
    sys.exit(main())
