import subprocess
import uuid
from pathlib import Path
import json

# 定位输入文件
input_path = Path(__file__).with_name("input.csv").resolve()
# 固定定位到当前实验目录
task_path = Path(__file__).with_name("task.py").resolve()

container_name = f"datapilot-demo-{uuid.uuid4().hex[:12]}"

command = [
    "docker","run",
    # "--rm",
    "--name",container_name,
    "--network", "none",
    # 宿主代码文件只读挂载到容器
    # 输入数据只读，容器不能修改原始CSV

    "--read-only",
    "--user","65534:65534",
    "--cap-drop","ALL",
    "--security-opt","no-new-privileges",
    "--memory","128m",
    "--cpus","0.5",
    "--pids-limit", "32",
    # 代码文件只读挂载
    "--mount", f"type=bind,source={task_path},target=/task.py,readonly",

    # 数据文件只读挂载
    "--mount", f"type=bind,source={input_path},target=/input.csv,readonly",

    "python:3.12-slim",
    "python", "-I", "-B", "/task.py",

]

try:
    result = subprocess.run(
        command,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=10
    )

    print("退出码:",result.returncode)
    print("输出:",result.stdout.strip())
    print("错误:",result.stderr.strip())
    print("本次容器：", container_name)

except subprocess.TimeoutExpired:
    print("执行超市,正在清理容器")

finally:
    inspection = subprocess.run(
        [
            "docker", "inspect",
            "--format", "{{.State.OOMKilled}}",
            container_name,
        ],
        capture_output=True,
        text=True,
        timeout=10,
    )

    print("OOMKilled：", inspection.stdout.strip())

# 只有执行成功，才把输出当作结果解析
if result.returncode == 0:
    data = json.loads(result.stdout)
    print("收集结果：", data)