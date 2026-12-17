"""Session-only file library and explicit multi-table operations."""

from contextlib import closing
from pathlib import Path

import pandas as pd
import streamlit as st

import batch_transfer as transfer
import data as dt
import explore as ex

S = st.session_state
FIELDS = ("original", "frame", "source_ids", "log", "history")


def sync():
    files = S.setdefault("library", {})
    if not S.sample:
        files[S.name] = {k: S[k] for k in FIELDS}
    return files


def frames():
    return {name: item["frame"] for name, item in S.get("library", {}).items()}


def activate(name, page=0):
    transfer.discard()
    S.update(S.library[name])
    S.name, S.sample, S.period = name, False, 0
    S.page = page
    S.version += 1
    S.computed = {}
    S.pop("hub", None)


def add(items):
    files = sync()
    first = None
    for title, df in items:
        name = title
        i = 1
        while name in files:
            i += 1
            name = f"{title} ({i})"
        ids = df.attrs.pop("source_rows", None)
        files[name] = {
            "original": df,
            "frame": df.copy(deep=False),
            "source_ids": ids,
            "history": [],
            "log": [],
        }
        if first is None:
            first = name
    if first is not None:
        activate(first, 7 if len(files) > 1 else 0)


def remove(name, example):
    if name is None:
        S.library.clear()
        example(dt.SOURCES[0])
    else:
        del S.library[name]
        if not S.sample and S.name == name:
            if S.library:
                activate(next(iter(S.library)), 7)
            else:
                example(dt.SOURCES[0])
        else:
            S.version += 1
            S.pop("hub", None)


def parse(item):
    ext = Path(item.name).suffix.lower()
    if ext not in (".csv", ".xlsx") + ex.DOCS:
        st.caption("仅接收和校验，此格式暂不可分析。")
        return None
    raw = item.handle
    raw.seek(0)
    sheet = sep = None
    everything = False
    if ext == ".xlsx":
        if not hasattr(item, "sheets"):
            with closing(dt.workbook(raw)) as book:
                item.sheets = [ws.title for ws in book.worksheets]
        if not item.sheets:
            raise dt.InputError("没有可读取的工作表。")
        everything = len(item.sheets) > 1 and st.checkbox(
            "合并所有工作表用于跨表检索", key="all_" + item.uid
        )
        if not everything:
            sheet = st.selectbox("选择工作表", item.sheets, key="sheet_" + item.uid)
    if ext == ".csv":
        opts = {"自动识别": None, "逗号": ",", "分号": ";", "制表符": "\t", "竖线": "|"}
        sep = opts[st.selectbox("分隔符", list(opts), key="sep_" + item.uid)]
    spec = (sheet, sep, everything)
    if getattr(item, "spec", None) != spec:
        dt.memory_check()
        raw.seek(0)
        if ext in ex.DOCS:
            df = ex.document(raw, ext)
        elif everything:
            with closing(dt.workbook(raw)) as book:
                df = ex.sheets(book)
        else:
            df = dt.load(raw, item.name, sheet, sep)
        item.parsed = df
        item.spec = spec
    return item.parsed


def drop_pending(uid):
    S.pending.pop(uid).reset()


def batch(table):
    current = transfer.uploader()
    pending = S.get("pending", {})
    if current.uid or S.get("ack", {}).get("more"):
        st.caption(f"已接收 {len(pending)} 份，队列完成后统一预览。")
        return
    if not pending:
        return
    selected = []
    with st.container(horizontal=True):
        st.button(
            "全部选择",
            on_click=lambda: S.update({"pick_" + uid: True for uid in pending}),
        )
        st.button("清空待导入列表", on_click=transfer.discard)
    for uid, item in pending.items():
        with st.container(border=True):
            a, b = st.columns([5, 1])
            a.text(f"{item.name}  ·  {item.size:,} B")
            b.button("移除", key="drop_" + uid, on_click=drop_pending, args=(uid,))
            with st.expander("SHA-256 校验"):
                st.code(item.digest.hexdigest(), language=None)
            try:
                new = parse(item)
            except dt.InputError as e:
                st.warning(str(e))
                continue
            except Exception:  # noqa: BLE001
                st.warning(
                    "无法解析该文件，请检查格式、编码、加密或扫描件。其余文件可继续导入。"
                )
                continue
            if new is None:
                continue
            if st.checkbox(
                f"已就绪 · {len(new):,} 行 × {len(new.columns)} 列",
                value=True,
                key="pick_" + uid,
            ):
                selected.append((item.name, new))
            with st.expander("数据预览", expanded=len(pending) == 1):
                table(new.head(6))
    st.caption(
        f"已选 {len(selected)} / {len(pending)} 份。确认后追加到文件管理，未选文件将释放。"
    )
    st.button(
        "确认导入",
        type="primary",
        disabled=not selected,
        on_click=add,
        args=(selected,),
    )


def stack(group):
    origin = "来源文件"
    while any(origin in df for df in group.values()):
        origin += "（导入）"
    parts = []
    for name, frame in group.items():
        part = frame.copy(deep=False)
        part.attrs = {}
        part.insert(0, origin, name)
        parts.append(part)
    merged = pd.concat(parts, ignore_index=True)
    for c in merged.select_dtypes(include=["str", "object"]):
        merged[c] = merged[c].astype("string")
    return merged


def combine(group, mode, key=None):
    if mode == "纵向合并":
        return stack(group)
    left, right = group.values()
    if left[key].isna().any() or right[key].isna().any():
        raise ValueError("关联字段存在空值，请先清洗。")
    if not pd.api.types.is_numeric_dtype(left[key]) == pd.api.types.is_numeric_dtype(
        right[key]
    ):
        raise dt.InputError("两表关联字段的数值类型不一致，请先在数据清洗中统一类型。")
    if left[key].duplicated().any() and right[key].duplicated().any():
        raise ValueError("两侧关联字段都存在重复值，请先去重，避免多对多展开。")
    if "匹配状态" in left or "匹配状态" in right:
        raise ValueError("请先重命名原有的匹配状态列。")
    joined = left.merge(
        right, how="outer", on=key, indicator="匹配状态", suffixes=("（左）", "（右）")
    )
    if not joined.columns.is_unique:
        raise ValueError("合并后的列名冲突，请先重命名。")
    for c in joined:
        dt.validate_header(c)
    state = (
        joined["匹配状态"]
        .astype("string")
        .replace({"left_only": "仅左表", "right_only": "仅右表", "both": "双方都有"})
    )
    if mode == "文件对比":
        changed = pd.Series(False, index=joined.index)
        for c in left.columns.intersection(right.columns).drop(key):
            a, b = joined[c + "（左）"], joined[c + "（右）"]
            changed |= ~(a.eq(b).fillna(False) | (a.isna() & b.isna()))
        common = state.eq("双方都有")
        state.loc[common & changed] = "共有字段不同"
        state.loc[common & ~changed] = (
            "共有字段相同"
            if len(left.columns.intersection(right.columns)) > 1
            else "键值相同"
        )
    joined["匹配状态"] = state
    return joined


def manager(example, go):
    source = frames()
    with st.container(key="panel_files"):
        a, b = st.columns([3, 1])
        a.subheader(f"文件管理 · {len(source)} 份")
        b.button("追加上传", type="primary", on_click=go, args=(1,))
        if not source:
            st.info("还没有已导入的文件。可以一次选择多份文件或拖入上传区。")
            return
        st.caption("切换文件保留各自的筛选和清洗记录。所有文件仅保留在当前会话中。")
        for i, (name, frame) in enumerate(source.items()):
            a, b, c = st.columns([4, 1, 1])
            a.text(name)
            a.caption(
                f"{len(frame):,} 行 · {len(frame.columns)} 列 · {len(S.library[name]['log'])} 次修改"
            )
            b.button(
                "当前" if not S.sample and name == S.name else "打开",
                key=f"open{i}",
                on_click=activate,
                args=(name,),
            )
            c.button("移除", key=f"delete{i}", on_click=remove, args=(name, example))
        with st.expander("清空文件库"):
            st.button(
                "确认清空所有已导入文件并返回示例",
                on_click=remove,
                args=(None, example),
            )
    with st.container(key="panel_joint"):
        st.subheader("跨文件分析")
        names = st.multiselect(
            "参与分析的文件（按选择顺序）",
            list(source),
            default=list(source),
            key=f"joint{S.version}",
        )
        mode = st.radio(
            "操作", ["联合检索", "纵向合并", "横向关联", "文件对比"], horizontal=True
        )
        if not names:
            return
        group = {n: source[n] for n in names}
        key = None
        q = ""
        if mode == "联合检索":
            with st.form("joint_query"):
                q = st.text_input(
                    "跨文件关键词",
                    max_chars=256,
                    placeholder="多个关键词用空格隔开，同时匹配同一行",
                )
                run = st.form_submit_button("开始联合检索", type="primary")
            if run and not q.strip():
                st.info("请输入关键词。")
                return
        elif mode == "纵向合并":
            st.caption("按同名字段对齐，缺少的列补为空值，并添加来源文件列。")
        else:
            if len(names) != 2:
                st.info("请按左表、右表的顺序选择两份文件。")
                return
            common = group[names[0]].columns.intersection(group[names[1]].columns)
            if common.empty:
                st.info("没有同名字段，可先在数据清洗中重命名。")
                return
            key = st.selectbox("共同字段", common.tolist())
            st.caption("保留两表全部键值。对比只检查同名字段，按所选键逐行比较。")
        signature = (S.version, tuple(names), mode, q, key)
        if S.get("joint_signature") != signature:
            S.pop("joint_output", None)
        if mode != "联合检索":
            run = st.button("开始" + mode, type="primary")
        if run:
            try:
                dt.memory_check()
                if mode == "联合检索":
                    parts = {
                        n: f.loc[ex.search(f, q.split())] for n, f in group.items()
                    }
                    result = (
                        stack({n: f for n, f in parts.items() if len(f)})
                        if any(len(f) for f in parts.values())
                        else pd.DataFrame()
                    )
                else:
                    result = combine(group, mode, key)
                S.joint_signature = signature
                S.joint_output = result
            except (ValueError, TypeError, MemoryError) as err:
                st.warning(
                    str(err)
                    if type(err) in (dt.InputError, ValueError)
                    else "请检查字段类型、重复列名和可用内存。"
                )
        if "joint_output" in S:
            result = S.joint_output
            st.caption(
                f"共 {len(result):,} 条 · 预览前 100 条。另存为独立副本后可继续分析和绘图。"
            )
            if result.empty:
                return
            if mode == "文件对比":
                st.text(
                    " · ".join(
                        f"{k} {v:,} 条"
                        for k, v in result["匹配状态"].value_counts().items()
                    )
                )
            st.dataframe(result.head(100), hide_index=True, width="stretch")
            a, b = st.columns(2)
            a.download_button(
                "导出全部结果",
                lambda: dt.export(result, "CSV"),
                "combined.csv",
                "text/csv",
                on_click="ignore",
            )
            b.button("另存为独立副本", on_click=add, args=([(mode + "结果", result)],))
