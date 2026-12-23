"""Content-addressed storage for documents, media and artifacts (#36).

The address is the SHA-256 of the bytes, so a stored object cannot change under
its name, and the same bytes are stored once. Local files only.
"""
from __future__ import annotations

import hashlib
import os
import re
import tempfile

__all__ = ["ContentStore", "ContentCorrupted"]

_ADDRESS = re.compile(r"sha256:([0-9a-f]{64})")


class ContentCorrupted(ValueError):
    """The stored bytes no longer match their address."""


class ContentStore:
    def __init__(self, root: str):
        self.root = os.fspath(root)
        os.makedirs(self.root, exist_ok=True)

    def _path(self, address: str) -> str:
        match = _ADDRESS.fullmatch(address)
        if not match:                       # also what keeps "../" out of a path
            raise ValueError(f"not a content address: {address!r}")
        return os.path.join(self.root, match[1][:2], match[1])

    def put(self, data: bytes) -> str:
        address = "sha256:" + hashlib.sha256(data).hexdigest()
        path = self._path(address)
        if os.path.exists(path):
            self.get(address)               # refuse to vouch for a damaged copy
            return address
        os.makedirs(os.path.dirname(path), exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path))
        try:
            with os.fdopen(fd, "wb") as fh:
                fh.write(data)
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp, path)
        except BaseException:
            if os.path.exists(tmp):
                os.unlink(tmp)
            raise
        return address

    def get(self, address: str) -> bytes:
        path = self._path(address)
        if not os.path.exists(path):
            raise KeyError(address)
        with open(path, "rb") as fh:
            data = fh.read()
        if "sha256:" + hashlib.sha256(data).hexdigest() != address:
            raise ContentCorrupted(address)
        return data

    def __contains__(self, address: str) -> bool:
        return os.path.exists(self._path(address))
