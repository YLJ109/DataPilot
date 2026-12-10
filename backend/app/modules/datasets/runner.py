"""可信解析器的独立子进程；不执行用户代码，不继承数据库或模型凭据。"""

import ctypes
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path


def limit_resources():
    memory = 384 * 1024 * 1024
    if os.name != "nt":
        import resource

        resource.setrlimit(resource.RLIMIT_AS, (memory, memory))
        resource.setrlimit(resource.RLIMIT_CPU, (20, 20))
        return
    from ctypes import wintypes as w

    class Basic(ctypes.Structure):
        _fields_ = [
            ("process_time", ctypes.c_longlong),
            ("job_time", ctypes.c_longlong),
            ("flags", w.DWORD),
            ("min_working", ctypes.c_size_t),
            ("max_working", ctypes.c_size_t),
            ("active", w.DWORD),
            ("affinity", ctypes.c_size_t),
            ("priority", w.DWORD),
            ("scheduling", w.DWORD),
        ]

    class Counters(ctypes.Structure):
        _fields_ = [
            (name, ctypes.c_ulonglong)
            for name in (
                "read_ops",
                "write_ops",
                "other_ops",
                "read_bytes",
                "write_bytes",
                "other_bytes",
            )
        ]

    class Limits(ctypes.Structure):
        _fields_ = [
            ("basic", Basic),
            ("io", Counters),
            ("process_memory", ctypes.c_size_t),
            ("job_memory", ctypes.c_size_t),
            ("peak_process", ctypes.c_size_t),
            ("peak_job", ctypes.c_size_t),
        ]

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateJobObjectW.argtypes = [ctypes.c_void_p, w.LPCWSTR]
    kernel.CreateJobObjectW.restype = w.HANDLE
    kernel.SetInformationJobObject.argtypes = [
        w.HANDLE,
        ctypes.c_int,
        ctypes.c_void_p,
        w.DWORD,
    ]
    kernel.AssignProcessToJobObject.argtypes = [w.HANDLE, w.HANDLE]
    kernel.GetCurrentProcess.restype = w.HANDLE
    job = kernel.CreateJobObjectW(None, None)
    limits = Limits()
    limits.basic.flags = 0x100 | 0x2  # 单进程内存和 CPU 时间
    limits.basic.process_time = 20 * 10_000_000
    limits.process_memory = memory
    if (
        not job
        or not kernel.SetInformationJobObject(
            job, 9, ctypes.byref(limits), ctypes.sizeof(limits)
        )
        or not kernel.AssignProcessToJobObject(job, kernel.GetCurrentProcess())
    ):
        raise OSError("无法设置解析进程资源限制")
    # 句柄由进程持有，进程退出时由系统释放。


def run_parser(source) -> tuple[dict | None, str | None]:
    env = {
        key: os.environ[key]
        for key in ("SYSTEMROOT", "WINDIR", "PATH", "TEMP", "TMP")
        if key in os.environ
    }
    try:
        result = subprocess.run(
            [
                sys.executable,
                "-I",
                "-B",
                str(Path(__file__).resolve()),
                str(source.path),
                Path(source.original_name).suffix.lower(),
                source.sha256,
                str(source.size_bytes),
            ],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=30,
            env=env,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
        )
        if result.returncode != 0 or len(result.stdout) > 2 * 1024 * 1024:
            return None, "解析进程异常或超过资源限制"
        payload = json.loads(result.stdout)
        return payload.get("profile"), payload.get("error")
    except subprocess.TimeoutExpired:
        return None, "解析超过 30 秒，请缩小文件后重试"
    except OSError, ValueError:
        return None, "无法启动解析进程"


def child_main():
    try:
        limit_resources()
        # -I 隔离模式下，仅加入可信解析器所在目录，不加载应用或 .env。
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        from parser import inspect_csv, inspect_xlsx

        path, extension, expected_hash, expected_size = sys.argv[1:]
        path = Path(path)
        if path.stat().st_size != int(expected_size):
            raise ValueError("原文件大小校验失败")
        with path.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        if digest != expected_hash:
            raise ValueError("原文件完整性校验失败")
        parser = {".csv": inspect_csv, ".xlsx": inspect_xlsx}.get(extension)
        if parser is None:
            raise ValueError("不支持的文件格式")
        payload = {"profile": parser(path), "error": None}
    except ImportError:
        payload = {
            "profile": None,
            "error": "Excel 解析服务缺少依赖，请联系管理员后重试",
        }
    except UnicodeError:
        payload = {"profile": None, "error": "请使用 UTF-8 编码的 CSV 文件"}
    except ValueError as error:
        payload = {"profile": None, "error": str(error)[:255]}
    except Exception:
        payload = {"profile": None, "error": "文件无法解析，请检查格式或文件存储"}
    print(json.dumps(payload, ensure_ascii=True))


if __name__ == "__main__":
    child_main()
