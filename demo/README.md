# 手写核心实验

运行需要先在当前终端设置 `DASHSCOPE_API_KEY` 环境变量；密钥不写入源码。调用真实模型可能产生供应商费用。

现有 01–10 实验由用户逐步手写。所有编号实验共用 demo/.venv、demo/pyproject.toml 和 demo/uv.lock，不在每个实验目录创建虚拟环境。依赖由用户安装，助手先读实际代码再指导。

在 demo 根目录使用 `uv sync --locked` 恢复锁定环境，需要新依赖时由用户执行 `uv add 包名`。运行某实验时进入对应目录，使用 `uv run --locked python main.py`；uv向上定位共享项目。

IDE解释器使用 `G:/PracticalProject/DataPilot/demo/.venv/Scripts/python.exe`，工作目录选择当前实验目录。若终端仍激活其他环境，先退出旧激活状态。2026-12-07核对旧01/.venv已不存在；本轮没有重建环境或修改IDE。

学习结果和未覆盖项见 [项目交接](../docs/README.md)，正式开发步骤见 [详细手册](../docs/README.md)。实验通过不代表正式工程已验收；下一步按数据切片进入项目，不继续重复基础实验。
