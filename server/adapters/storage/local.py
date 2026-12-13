from __future__ import annotations

from pathlib import Path


class LocalStore:
    def __init__(self, root: str | Path):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)

    def _p(self, key: str) -> Path:
        p = (self.root / key).resolve()
        if not p.is_relative_to(self.root.resolve()):
            raise ValueError(f"경로 탈출 금지: {key}")
        return p

    def put(self, key: str, data: bytes) -> None:
        from core import fsatomic
        fsatomic.write_bytes(self._p(key), data)

    def get(self, key: str) -> bytes | None:
        p = self._p(key)
        if not p.is_file():
            return None
        from core import fsatomic
        return fsatomic.read_bytes(p)

    def list(self, prefix: str = "") -> list[str]:
        base = self._p(prefix) if prefix else self.root
        if not base.exists():
            return []
        root = self.root.resolve()
        return sorted(f.resolve().relative_to(root).as_posix()
                      for f in base.rglob("*") if f.is_file())

    def delete(self, key: str) -> None:
        p = self._p(key)
        if p.is_file():
            p.unlink()
