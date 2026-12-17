"""Session-local search, evidence and chat controls."""

import re
import time
from html import escape

import pandas as pd
import streamlit as st

import data as dt
import explore as ex
from charts import plot

S = st.session_state


def recommend(df):
    nums = [x for x in dt.numeric(df) if x != "来源行号" and df[x].notna().any()]
    cats = [
        x
        for x in df
        if x not in nums
        and x not in ("来源行号", "正文", "来源位置")
        and not pd.api.types.is_datetime64_any_dtype(df[x])
        and df[x].notna().any()
    ]
    options = {}
    if cats:
        x = min(cats, key=lambda c: df[c].head(200).nunique())
        options[f"柱状图 · {x} 频次前 20 名"] = ("柱状图", x)
    if nums:
        options[f"直方图 · {nums[0]} 分布"] = ("直方图", nums[0])
        options[f"箱线图 · {nums[0]} 异常值"] = ("箱线图", nums[0])
        if len(nums) > 1:
            options["相关性热力图 · 前 10 个数值字段"] = ("相关性热力图", None)
    if not options:
        return
    spec = st.selectbox("推荐图表", options)
    kind, x = options[spec]
    if kind == "柱状图":
        counts = df[x].value_counts().head(20)
        fig = plot(
            counts.rename("频次" if x != "频次" else "数量").reset_index(),
            kind,
            x,
            preaggregated=True,
        )
    elif x is None:
        subset = df[nums[:10]]
        if not subset.corr().notna().any().any():
            st.caption("有效样本不足，暂时无法计算相关性。")
            return
        fig = plot(subset, kind)
    else:
        fig = plot(df, kind, x=x, y=x)
    st.plotly_chart(fig, theme=None, width="stretch")


def results(df, idx, apply_change, words=(), fields=(), case=False, exact=False):
    if not len(idx):
        return
    sort = st.selectbox("结果排序", ["原顺序", "升序", "降序"])
    if sort != "原顺序":
        c = st.selectbox("排序字段", list(df))
        idx = df.loc[idx, c].sort_values(ascending=sort == "升序", kind="stable").index
    page = st.number_input(
        "结果页码",
        1,
        (len(idx) + 19) // 20,
        1,
        key=f"hitpage{S.version}_{S.hub['seq']}",
    )
    page_df = df.loc[idx[(page - 1) * 20 : page * 20]].copy()
    if words:
        rx = re.compile(
            "|".join(map(re.escape, sorted(words, key=len, reverse=True))),
            0 if case else re.IGNORECASE,
        )
        snippets = []
        for row in page_df[fields or list(df)].itertuples(index=False, name=None):
            parts = []
            for c, v in zip(fields or list(df), row):
                if pd.isna(v):
                    continue
                val = str(v)
                m = rx.fullmatch(val) if exact else rx.search(val)
                if m:
                    snippet = val[max(0, m.start() - 35) : m.end() + 55]
                    frag = "".join(
                        ("<mark>" + escape(t) + "</mark>" if i % 2 else escape(t))
                        for i, t in enumerate(
                            re.split("(" + rx.pattern + ")", snippet, flags=rx.flags)
                        )
                    )
                    parts.append(f"<b>{escape(c)}</b>　{frag}")
                    if len(parts) == 2:
                        break
            if parts:
                snippets.append("　·　".join(parts))
        with st.expander("关键词命中片段", expanded=True):
            st.html(
                '<div style="line-height:1.9;max-height:180px;overflow:auto;overflow-wrap:anywhere">'
                + "<br>".join(snippets)
                + "</div>"
            )
    if "来源行号" not in df and "来源位置" not in df:
        ids = S.get("source_ids") if not S.log else None
        page_df.index = pd.Index(
            [ids[i] if ids is not None else i + 1 for i in page_df.index],
            name="源记录行" if ids is not None else "工作区行",
        )
    st.dataframe(
        page_df, width="stretch", hide_index="来源行号" in df or "来源位置" in df
    )
    a, b = st.columns(2)
    a.download_button(
        "导出全部匹配记录",
        lambda: dt.export(df.loc[idx], "CSV"),
        "matches.csv",
        "text/csv",
        on_click="ignore",
        width="stretch",
    )

    def use():
        apply_change(df.loc[idx], "应用检索或问答结果")
        S.page = 4

    b.button(
        "应用结果并绘图",
        on_click=use,
        width="stretch",
        type="primary",
        help="将结果设为工作副本，可撤销",
    )


def lookup(df, apply_change):
    h = S.hub
    st.subheader("全局检索")
    st.caption("遍历当前范围的全部记录。关键词用空格分隔，可跨列匹配。")
    if h["history"]:
        st.text("最近搜索　" + "  ·  ".join(h["history"]))
    nums = [c for c in dt.numeric(df) if df[c].notna().any()]
    ranges = st.multiselect("数值条件（可选）", nums, key=f"ranges{S.version}")
    with st.form(f"find{S.version}"):
        q = st.text_input("关键词", placeholder="例如  诺兰 科幻", max_chars=256)
        a, b = st.columns(2)
        fields = a.multiselect("检索字段", list(df), placeholder="全部字段")
        mode = b.selectbox(
            "匹配方式", ["包含全部关键词", "包含任一关键词", "整格精确匹配", "完整短语"]
        )
        case = st.checkbox("区分大小写")
        limits = {}
        for c in ranges:
            a, b = st.columns(2)
            limits[c] = (
                a.number_input(c + " · 最小值", value=float(df[c].min())),
                b.number_input(c + " · 最大值", value=float(df[c].max())),
            )
        run = st.form_submit_button("开始检索", type="primary")
    if run:
        start = time.perf_counter()
        words = (
            [q.strip()]
            if q.strip() and mode in ("整格精确匹配", "完整短语")
            else q.split()
        )
        exact = mode == "整格精确匹配"
        idx = ex.search(
            df, words, fields, exact, case, mode == "包含任一关键词", limits
        )
        h["hit"] = (
            idx,
            words,
            fields,
            case,
            exact,
            time.perf_counter() - start,
            q,
            mode,
            limits,
        )
        h["seq"] += 1
        if q:
            h["history"] = list(dict.fromkeys([q] + h["history"]))[:5]
    if "hit" in h:
        idx, words, fields, case, exact, elapsed, q, mode, limits = h["hit"]
        st.text(
            f"上次检索 · {q or '全部'} · {mode} · {', '.join(fields) or '全部字段'}"
            + "".join(f" · {c} {l:g}–{u:g}" for c, (l, u) in limits.items())
        )
        st.caption(f"匹配 {len(idx):,} 条 · 用时 {elapsed:.3f} 秒")
        results(df, idx, apply_change, words, fields, case, exact)


def chat(df, apply_change):
    h = S.hub
    if st.radio("问答模式", ["DeepSeek", "免费问答"], horizontal=True) == "DeepSeek":
        import deep_chat

        deep_chat.show(df)
        return
    a, b = st.columns([3, 1])
    a.subheader("数据问答助手")
    if b.button("清空对话"):
        h["turns"] = []
        h.pop("context", None)
        h["seq"] += 1
    st.caption(
        "本地规则问答 · 不调用外部模型。输入「查找 关键词」、字段名加「超过 9」或「平均值」。"
    )
    scope = {"当前数据": df.index}
    if "context" in h and len(h["context"]):
        scope["上一轮结果"] = h["context"]
    if "hit" in h and len(h["hit"][0]):
        scope["检索结果"] = h["hit"][0]
    label = st.radio(
        "提问范围",
        list(scope),
        index=int("上一轮结果" in scope),
        horizontal=True,
        key=f"scope{S.version}_{h['seq']}",
    )
    idx = scope[label]
    st.caption(f"本轮依据 {len(idx):,} 条记录 · 保留最近 10 轮")
    nums = [c for c in dt.numeric(df) if c != "来源行号"]
    choices = ["总结数据", "分析建议", "重复记录"]
    if nums:
        choices += [nums[0] + "最高的10条", nums[0] + "平均值"]
    quick = None
    with st.container(horizontal=True):
        for q in choices:
            if st.button(q, key="quick" + q):
                quick = q
    box = st.container()
    question = (
        st.chat_input("询问当前数据…", max_chars=500, key=f"ask{S.version}") or quick
    )
    if question:
        base = df if idx is df.index else df.loc[idx]
        msg, out = ex.respond(base, question.strip())
        if out is not None:
            h["context"] = out.index
        h["turns"] = (h["turns"] + [(question, msg, label, len(idx), out is not None)])[
            -10:
        ]
        h["seq"] += 1
        st.rerun()
    with box:
        for q, msg, scope_name, n, ok in h["turns"]:
            with st.chat_message("user"):
                st.text(q)
            with st.chat_message("assistant"):
                st.text(msg)
                st.caption(f"{scope_name} · {n:,} 条")
        if h["turns"] and h["turns"][-1][-1]:
            ids = h["context"]
            if len(ids):
                if re.search("画图|柱状图|图表|绘图", h["turns"][-1][0]):
                    recommend(df.loc[ids])
                with st.expander(f"查看依据 · {len(ids):,} 条", expanded=True):
                    results(df, ids, apply_change)


def show(df, apply_change, memo):
    if S.get("hub", {}).get("version") != S.version:
        S.hub = {"version": S.version, "seq": 0, "turns": [], "history": []}
    mode = st.segmented_control(
        "智能分析中心",
        ["智能洞察", "全局检索", "问答助手"],
        default="智能洞察",
        required=True,
        width="stretch",
        key=f"hubmode{S.version}",
    )
    if mode == "智能洞察":
        with st.container(key="panel_advice"):
            st.subheader("行动建议")
            st.text(memo("advice", None, lambda: ex.advice(df)))
            if st.toggle("查看推荐图表"):
                recommend(df)
        return True
    with st.container(key="panel_find"):
        (lookup if mode == "全局检索" else chat)(df, apply_change)
    return False
