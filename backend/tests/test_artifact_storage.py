from hashlib import sha256
from io import BytesIO

import pytest

from app.modules.artifacts.errors import UploadRejected
from app.modules.artifacts.service import store_upload


def test_store_content_with_generated_key(tmp_path):
    content = b"region,sales\nEast,100\n" * 5000
    result = store_upload(
        BytesIO(content), r"C:\private\sales.csv", tmp_path, len(content)
    )
    assert result.original_name == "sales.csv"
    assert len(result.storage_key) == 32
    assert (tmp_path / result.storage_key).read_bytes() == content
    assert result.size_bytes == len(content)
    assert result.sha256 == sha256(content).hexdigest()
    assert len(list(tmp_path.iterdir())) == 1


@pytest.mark.parametrize(
    ("content", "name", "limit", "status"),
    [
        (b"", "a.csv", 10, 422),
        (b"12345", "a.csv", 4, 413),
        (b"data", "a.exe", 10, 415),
        (b"data", "", 10, 422),
    ],
)
def test_rejected_upload_leaves_no_file(tmp_path, content, name, limit, status):
    with pytest.raises(UploadRejected) as caught:
        store_upload(BytesIO(content), name, tmp_path, limit)
    assert caught.value.status_code == status
    assert list(tmp_path.iterdir()) == []


def test_read_failure_cleans_partial_file(tmp_path):
    class BrokenSource(BytesIO):
        def read(self, size=-1):
            if self.tell():
                raise OSError("simulated read failure")
            return super().read(2)

    with pytest.raises(OSError, match="simulated read failure"):
        store_upload(BrokenSource(b"1234"), "a.csv", tmp_path, 10)
    assert list(tmp_path.iterdir()) == []
