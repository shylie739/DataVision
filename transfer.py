"""One private, ephemeral upload per session, streamed over the component channel."""

import base64
import hashlib
import shutil
import tempfile
from pathlib import Path

import streamlit as st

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


def discard():
    item = st.session_state.pop("transfer", None)
    if item is not None:
        item.reset()


def receive():
    item = st.session_state.transfer
    try:
        item.accept(st.session_state.dvfile.packet)
    except OSError:
        item.reset("临时存储空间不足或写入失败，上传已取消。")
    except (ValueError, KeyError, TypeError):
        item.reset("分块校验失败，请重新选择文件。")


_uploader = st.components.v2.component(
    "dv_transfer",
    html="""<section><input type="file" hidden>
    <button id="pick" type="button">选择文件</button>
    <div class="detail"><b>或将文件拖到这里</b><div id="status" aria-live="polite"></div>
    <progress hidden max="1"></progress></div>
    <button id="clear" hidden type="button">移除</button></section>""",
    css="""section{display:flex;align-items:center;flex-wrap:wrap;gap:14px;background:#f8f8ff;
    border:1px dashed #b9b1fa;padding:24px 18px;border-radius:13px;color:#394260;font:14px/1.7 system-ui}
    section.over{background:#eceaff}button{padding:10px 16px;border:0;border-radius:9px;background:#6551eb;color:white;
    font:inherit;cursor:pointer}button:disabled{opacity:.6;cursor:wait}#clear{color:#5045ab;background:#ecebfe}
    .detail{flex:1;min-width:150px;overflow-wrap:anywhere}#status{font-size:13px;color:#586485}
    progress{accent-color:#6650ee;width:100%;height:8px}""",
    js=Path(__file__).with_name("transfer.js").read_text(encoding="utf8"),
)


def uploader():
    if "transfer" not in st.session_state:
        st.session_state.transfer = Upload()
    item = st.session_state.transfer
    _uploader(key="dvfile", data=item.status(), on_packet_change=receive)
    return item
