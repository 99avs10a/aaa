"""测试公共设施：临时目录放在仓库 build/ 下，适配 Windows 受限临时目录 ACL。"""

from __future__ import annotations

import shutil
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TEMP_ROOT = ROOT / "build" / "test-tmp"
TEMP_ROOT.mkdir(parents=True, exist_ok=True)


class LocalTempDir:
    """工作区内的临时目录；清理失败时不掩盖测试结果（目录位于被忽略的 build/）。"""

    def __init__(self, prefix: str) -> None:
        # 不使用 tempfile.mkdtemp：Windows 沙箱下其 0o700 语义会导致后续子进程无法写入；
        # 直接在项目 build/ 下创建继承工作区 ACL 的唯一目录。
        self.path = TEMP_ROOT / f"{prefix}{uuid.uuid4().hex[:12]}"
        self.path.mkdir(parents=True, exist_ok=False)

    @property
    def name(self) -> str:
        return str(self.path)

    def cleanup(self) -> None:
        shutil.rmtree(self.path, ignore_errors=True)

    def __enter__(self) -> str:
        return str(self.path)

    def __exit__(self, exc_type, exc, tb) -> bool:
        self.cleanup()
        return False


def local_tempdir(prefix: str) -> LocalTempDir:
    return LocalTempDir(prefix)
