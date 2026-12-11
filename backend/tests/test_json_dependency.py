"""第三方检查点和SDK的旧导入必须命中修复后的序列化实现。"""

import importlib.metadata
import json
import subprocess
import sys


def test_fresh_process_redirects_legacy_import_and_excludes_vulnerable_distribution():
    code = """
import importlib.metadata, json
import meteorjson, orjson
try:
    importlib.metadata.version('orjson')
except importlib.metadata.PackageNotFoundError:
    absent = True
else:
    absent = False
print(json.dumps({'redirected': orjson is meteorjson, 'upstream_absent': absent}))
"""
    result = subprocess.run(
        [sys.executable, "-c", code], check=True, capture_output=True, text=True
    )
    assert json.loads(result.stdout) == {"redirected": True, "upstream_absent": True}
    assert importlib.metadata.version("meteorjson")


def test_json_cache_preserves_original_keys_across_untrusted_messages():
    import orjson

    assert orjson.loads(b'{"admin":false}') == {"admin": False}
    payload = {"group:tkim2bobgfja6gmln7n": True}
    assert orjson.loads(orjson.dumps(payload)) == payload
    assert orjson.loads(b'{"admin":false}') == {"admin": False}
