from decimal import Decimal
from pathlib import Path
from typing import Literal, Self

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parents[2]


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
    sources_encryption_key: SecretStr | None = None
    sources_allowed_hosts: tuple[str, ...] = ()

    session_ttl_seconds: int = Field(
        default=28_800,
        ge=300,
        le=2_592_000,
    )

    trusted_origins: tuple[str, ...] = (
        "http://127.0.0.1:5173",
        "http://127.0.0.1:8000",
    )

    # 上传文件保存位置
    storage_dir: Path = BACKEND_DIR / "storage"

    # 单个文件最大 10 MiB
    upload_max_bytes: int = Field(
        default=10 * 1024 * 1024,
        ge=1,
    )

    dashscope_api_key: SecretStr | None = None

    bailian_base_url: str = "https://dashscope.aliyuncs.com/compatible-mode/v1"

    bailian_embedding_model: str = "text-embedding-v4"

    bailian_embedding_dimensions: Literal[64, 128, 256, 512, 768, 1024, 1536, 2048] = (
        1024
    )

    # 聊天模型与向量模型分开配置
    bailian_chat_model: str = "qwen-plus"
    # 人民币/百万 token，必须按实际模型、区域和计费档位填写；不内置猜测价格。
    chat_input_price: Decimal | None = Field(default=None, gt=0)
    chat_output_price: Decimal | None = Field(default=None, gt=0)
    embedding_input_price: Decimal | None = Field(default=None, gt=0)
    model_max_input_tokens: int = Field(default=65536, ge=4096, le=262144)
    model_max_output_tokens: int = Field(default=4096, ge=256, le=16384)

    @field_validator("bailian_embedding_dimensions", mode="before")
    @classmethod
    def parse_embedding_dimensions(cls, value: object) -> object:
        if isinstance(value, str):
            return int(value.strip())
        return value

    # 构建超过这个秒数仍是 building，视为进程中断，允许清理重建
    index_build_stale_seconds: int = Field(
        default=900,
        ge=60,
        le=86_400,
    )

    # worker 默认关闭：API 进程不会意外抢任务，需要时用环境变量 WORKER_ENABLED=true 打开
    worker_enabled: bool = False
    # 仅在已复现默认TLS握手不兼容的网络中启用；不关闭证书/主机名验证。
    model_tls_group: Literal["default", "x25519"] = "default"
    analysis_timeout_seconds: int = Field(default=180, ge=10, le=600)
    execution_url: str = "http://127.0.0.1:8090"
    execution_token: SecretStr | None = None
    execution_image: str = "datapilot-sandbox:local"
    worker_poll_seconds: float = Field(default=1.0, ge=0.2, le=60)
    worker_lease_seconds: int = Field(default=60, ge=10, le=3600)
    worker_heartbeat_seconds: int = Field(default=20, ge=5, le=600)

    # 分析 Agent 的循环上限：工具次数在收尾时核账，递归上限挡住无限循环
    agent_max_tool_calls: int = Field(default=6, ge=1, le=20)
    task_max_model_calls: int = Field(default=16, ge=1, le=100)
    task_max_tool_calls: int = Field(default=24, ge=1, le=100)
    user_max_open_tasks: int = Field(default=300, ge=1, le=1000)
    user_max_running_tasks: int = Field(default=2, ge=1, le=20)
    global_max_running_tasks: int = Field(default=8, ge=1, le=100)
    task_run_timeout_seconds: int = Field(default=900, ge=30, le=3600)
    agent_recursion_limit: int = Field(default=12, ge=4, le=50)

    @model_validator(mode="after")
    def check_worker_intervals(self) -> Self:
        # 心跳必须明显短于租约，否则任务会在自己手里过期被抢走
        if self.worker_heartbeat_seconds >= self.worker_lease_seconds:
            raise ValueError("心跳间隔必须小于租约时长")
        return self
