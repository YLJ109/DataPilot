import os
import subprocess
import sys


def test_business_timezone_is_available_without_operating_system_timezone_files():
    result = subprocess.run(
        [sys.executable, "-c", (
            "from datetime import datetime, UTC; from zoneinfo import ZoneInfo; "
            "local=datetime(2026,12,31,16,tzinfo=UTC).astimezone(ZoneInfo('Asia/Shanghai')); "
            "assert local.isoformat() == '2027-01-01T00:00:00+08:00'"
        )],
        env={**os.environ, "PYTHONTZPATH": ""},
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert result.returncode == 0, result.stderr
