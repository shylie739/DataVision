"""Queued ephemeral uploads, streamed over the component channel."""

import base64
import hashlib
import shutil
import tempfile

CHUNK = 3 * 1024**2
RESERVE = 256 * 1024**2


class Upload:
    def __init__(self):
        self.handle = None
        self.reset()

    def reset(self, error=""):
        if self.handle is not None:
            self.handle.close()
        self.handle = None
        self.name = self.uid = ""
        self.size = self.offset = 0
        self.digest = hashlib.sha256()
        self.error = error

    @property
    def done(self):
        return self.handle is not None and self.size == self.offset

    def accept(self, packet):
        if not isinstance(packet, dict):
            raise TypeError
        if packet.get("clear") is True:
            self.reset()
            return
        uid, start, total = packet["id"], packet["offset"], packet["size"]
        name = packet["name"]
        if not (
            isinstance(uid, str)
            and 0 < len(uid) <= 64
            and isinstance(name, str)
            and 0 < len(name) <= 512
            and type(start) is int
            and type(total) is int
            and 0 <= start <= total
        ):
            raise ValueError
        encoded = packet["content"]
        if not isinstance(encoded, str) or len(encoded) > 4 * (CHUNK // 3):
            raise ValueError
        buf = base64.b64decode(encoded, validate=True)
        if len(buf) != min(total - start, CHUNK) or (start == total and total):
            raise ValueError
        if start == 0 and uid != self.uid:
            self.reset()
            # User filenames are display metadata only, never a path or executable.
            self.handle = tempfile.TemporaryFile(mode="w+b")  # noqa: SIM115 - spans component events until reset
            self.uid, self.name, self.size = uid, name, total
        if (self.uid, self.name, self.size) != (
            uid,
            name,
            total,
        ) or self.handle is None:
            raise ValueError
        if start < self.offset and start + len(buf) == self.offset:
            return
        if start != self.offset:
            raise ValueError
        if shutil.disk_usage(tempfile.gettempdir()).free < RESERVE + len(buf):
            raise OSError
        if self.handle.write(buf) != len(buf):
            raise OSError
        self.digest.update(buf)
        self.offset += len(buf)
        if self.done:
            self.handle.flush()
            self.handle.seek(0)

    def status(self):
        return {
            "uid": self.uid,
            "name": self.name,
            "size": self.size,
            "offset": self.offset,
            "chunk": CHUNK,
            "error": self.error,
            "done": self.done,
        }
