"""Session-scoped queue for the multiple file component."""

from pathlib import Path

import streamlit as st

from transfer import Upload


def discard():
    for item in st.session_state.pop("pending", {}).values():
        item.reset()
    st.session_state.pop("ack", None)
    item = st.session_state.pop("transfer", None)
    if item is not None:
        item.reset()


def receive():
    item = st.session_state.transfer
    try:
        state = st.session_state
        packet = state.dvfile.packet
        state.pop("ack", None)
        item.accept(packet)
        if item.done:
            state.setdefault("pending", {})[item.uid] = item
            state.ack = {**item.status(), "more": packet.get("more") is True}
            state.transfer = Upload()
    except OSError:
        item.reset("临时存储空间不足或写入失败，上传已取消。")
    except (ValueError, KeyError, TypeError):
        item.reset("分块校验失败，请重新选择文件。")


_uploader = st.components.v2.component(
    "dv_batch_transfer",
    html="""<section><input type="file" multiple hidden>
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
    _uploader(
        key="dvfile",
        data=st.session_state.get("ack", item.status()),
        on_packet_change=receive,
    )
    return item
