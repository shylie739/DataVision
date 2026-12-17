"""DataVision interactive Streamlit application."""

import csv
import re
from base64 import b64encode
from contextlib import closing
from functools import partial
from html import escape
from pathlib import Path

import pandas as pd
import streamlit as st

import center
import data as dt
import explore as ex
from charts import (
    AGGS,
    CATEGORY_TYPES,
    COLORS,
    TYPES,
    finish,
    plot,
    rank_categories,
    ring,
    sales_trend,
)
from transfer import discard, uploader

ROOT = Path(__file__).parent
st.set_page_config(
    page_title="DataVision · 数据分析平台", page_icon="📊", layout="wide"
)
st.html(ROOT / "style.css")
S = st.session_state
PAGES = [
    "数据概览",
    "数据导入",
    "数据预览",
    "数据清洗",
    "可视化分析",
    "智能分析",
    "数据导出",
]
ICONS = [
    "grid_view",
    "upload",
    "table_chart",
    "cleaning_services",
    "bar_chart",
    "auto_awesome",
    "download",
]
PERIODS = ["全部日期", "最近 7 天", "最近 30 天", "最近 90 天"]


@st.cache_data
def demo(name):
    return dt.example(name)


def open_example(name):
    install(demo(name), name, True)


def memo(slot, params, compute):
    """One value per operation, scoped to this browser session and data revision."""
    if S.get("cache_version") != S.version:
        S.computed = {}
        S.cache_version = S.version
    store = S.computed
    if slot not in store or store[slot][0] != params:
        store[slot] = (params, compute())
    return store[slot][1]


def cardinality(df):
    # For choosing chart dimensions only the thresholds up to 20 matter.
    def count(series):
        if len(series) > 256 and series.iloc[:256].nunique() > 20:
            return 21
        return min(21, series.nunique())

    return memo("cardinality", None, lambda: {c: count(df[c]) for c in df})


def go(i):
    if i != 1:
        discard()
    S.page = i


def install(df, name, sample=False):
    discard()
    S.computed = {}
    S.version = S.get("version", 0) + 1
    S.name, S.sample = name, sample
    S.source_ids = (
        df.attrs.pop("source_rows", None)
        if df is not S.get("original")
        else S.get("source_ids")
    )
    S.pop("hub", None)
    S.original = df
    S.frame = df.copy(deep=False)
    S.period = 2 if sample and name == dt.SOURCES[0] else 0
    S.history, S.log = [], []
    S.page = 0


def apply_change(df, label):
    S.history = (S.history + [(S.frame, S.period)])[-3:]
    S.log = S.log + [label]
    S.frame = df.reset_index(drop=True)
    S.period = 0
    S.version += 1


def undo():
    S.frame, S.period = S.history.pop()
    S.log = S.log[:-1]
    S.version += 1


def reset():
    page = S.page
    install(S.original, S.name, S.sample)
    S.page = page


def choose_period():
    S.period = PERIODS.index(S.period_widget)
    S.version += 1


def sales_mode():
    return S.sample and S.name == dt.SOURCES[0] and not S.log


def selection():
    if not S.period:
        return S.frame
    dates = S.frame["订单日期"]
    return memo(
        "selection",
        S.period,
        lambda: S.frame[
            dates > dates.max() - pd.Timedelta(days=[0, 7, 30, 90][S.period])
        ],
    )


def jump(label, page, icon, primary=False):
    st.button(
        label,
        icon=f":material/{icon}:",
        on_click=go,
        args=(page,),
        type="primary" if primary else "secondary",
        width="stretch",
        key="jump" + label,
    )


def panel(name):
    return st.container(key="panel_" + name)


def note(msg):
    st.html('<div class="note">' + escape(str(msg)) + "</div>")


def chart(fig, key):
    st.plotly_chart(
        fig,
        theme=None,
        width="stretch",
        key=key,
        config={
            "displaylogo": False,
            "scrollZoom": False,
            "toImageButtonOptions": {"scale": 2},
        },
    )


def table(df, height="auto"):
    config = {
        c: st.column_config.DatetimeColumn(format="YYYY-MM-DD")
        for c in df.select_dtypes(include="datetime")
        if df[c].dropna().dt.normalize().equals(df[c].dropna())
    }
    if sales_mode():
        for c in ("销售额", "利润"):
            if c in df:
                config[c] = st.column_config.NumberColumn(format="¥%.2f")
    st.dataframe(
        df, hide_index=True, width="stretch", height=height, column_config=config
    )


@st.dialog("DataVision · 使用指南")
def guide():
    st.markdown("""
1. 在 **数据导入** 打开示例或上传任意类型文件。CSV、XLSX 可继续做表格分析。工作区仅保存在本次会话中，刷新可能重置数据。
2. 在 **数据预览** 搜索和筛选。点击「应用筛选」后，其余页面会使用筛选结果。
3. 在 **数据清洗** 查看影响范围后应用操作。可撤销最近三次修改，也可恢复原始数据。
4. 在 **可视化分析** 配置图表，悬停查看细节，用图表相机按钮下载 PNG。
5. 在 **智能分析** 检索关键词、查看建议，或在问答助手中输入「销售额最高的10条」。
6. 在 **数据导出** 下载当前范围的数据及可打印的 HTML 统计报告。

电商示例的时间范围以最后一笔订单为截止日，上期指之前等长的天数。首次清洗或筛选会将当前范围作为工作副本。
""")
    st.caption("DataVision · Streamlit + Pandas + Plotly · 统计结果由规则计算。")


def artwork(html):
    """Render the bundled icons as images, since Streamlit filters inline SVG."""

    def encode(match):
        svg = match[0].replace("<svg ", '<svg xmlns="http://www.w3.org/2000/svg" ', 1)
        css = ' class="spark"' if 'class="spark"' in svg else ""
        encoded = b64encode(svg.encode()).decode()
        return f'<img{css} alt="" src="data:image/svg+xml;base64,{encoded}">'

    st.html(re.sub(r"<svg .*?</svg>", encode, html, flags=re.DOTALL))


def sidebar():
    with st.sidebar:
        artwork(
            """<div class="brand"><svg viewBox="0 0 36 36"><defs><linearGradient id="logo" x2=".8" y2="1"><stop stop-color="#9885ff"/><stop offset="1" stop-color="#503bed"/></linearGradient></defs><path fill="url(#logo)" d="M2 4Q2 1 5 1H17a17 17 0 0 1 0 34H5q-3 0-3-3V18l7-5v15h7a10 10 0 0 0 0-20H9v1l-7 5Z"/><path fill="#7c67fc" d="M12 17l6-5v13h-6z"/></svg>DataVision</div>"""
        )
        for i, name in enumerate(PAGES):
            if i in (0, 4):
                st.html(
                    '<div class="group">'
                    + ("工作空间" if not i else "分析与输出")
                    + "</div>"
                )
            st.button(
                name,
                icon=f":material/{ICONS[i]}:",
                type="primary" if S.page == i else "tertiary",
                width="stretch",
                on_click=go,
                args=(i,),
                key=f"nav{i}",
            )
        artwork(f"""<div class="source"><b>{escape(S.name)}</b><small>{len(S.frame):,} 行 · {len(S.frame.columns)} 列</small>
        <svg viewBox="0 0 200 66" preserveAspectRatio="none"><defs><linearGradient id="hill" x2="1" y2="1"><stop stop-color="#b7acff"/><stop offset="1" stop-color="#7966f6"/></linearGradient></defs><circle cx="160" cy="17" r="13" fill="white" opacity=".85"/><path fill="#d7d2ff" d="M0 23Q34 10 85 34T200 9V66H0"/><path fill="#beb6ff" d="M0 42C80 69 112 3 200 29V66H0"/><path fill="url(#hill)" d="M0 36C65 17 96 84 200 27V66H0"/><path fill="#7868ee" opacity=".47" d="M0 67Q36 31 123 51T200 39V67"/></svg></div>""")
        if st.button(
            "使用指南", icon=":material/help_outline:", width="stretch", type="tertiary"
        ):
            guide()


def heading():
    tag = "工作副本" if S.log else ("示例数据" if S.sample else "已导入")
    with st.container(horizontal=True, vertical_alignment="center"):
        with st.container(width="stretch"):
            st.html(
                f'<div class="headline">{PAGES[S.page]}<span class="tag">{tag}</span></div>'
            )
        if sales_mode() and S.page != 1:
            st.selectbox(
                "时间范围",
                PERIODS,
                index=S.period,
                key="period_widget",
                label_visibility="collapsed",
                width=148,
                on_change=choose_period,
            )
        if S.page != 1:
            with st.container(width=135):
                if S.page in (0, 6):
                    jump("导入数据", 1, "upload", True)
                else:
                    jump("导出数据", 6, "download", True)
    if S.log and S.page != 1:
        with st.container(horizontal=True, vertical_alignment="center"):
            st.caption(
                f"当前工作副本 · {len(S.frame):,} 行 · 已应用 {len(S.log)} 次修改"
            )
            if S.history:
                st.button("撤销上一步", on_click=undo, icon=":material/undo:")
            st.button("恢复原始数据", on_click=reset, icon=":material/restart_alt:")


def stats(df):
    return [df["销售额"].sum(), len(df), df["利润"].sum(), df["销售额"].mean()]


def cards(df, previous=None):
    shapes = [
        "M20 8H5a2 2 0 0 1 0-4h13v4M3 6v12q0 2 2 2h15V8M21 12h-5a2 2 0 0 0 0 4h5z",
        "M2 3h3l3 13h11l3-9H6M10 20a1 1 0 1 1-2 0 1 1 0 0 1 2 0m10 0a1 1 0 1 1-2 0 1 1 0 0 1 2 0",
        "M3 18l7-7 4 4 7-9m-7 0h7v7",
        "M22 12a10 10 0 1 1-20 0 10 10 0 0 1 20 0ZM8 7l4 5 4-5m-4 5v6m-4-6h8m-8 3h8",
    ]
    if previous is not None:
        labels = ["总销售额", "订单总量", "总利润", "平均客单价"]
        v = stats(df)
        vals = [f"¥{v[0]:,}", f"{v[1]:,}", f"¥{v[2]:,}", f"¥{v[3]:,.2f}"]
        before = stats(previous)
        days = memo(
            "daily",
            S.period,
            lambda: [stats(day) for _, day in df.groupby("订单日期")][-14:],
        )
    else:
        missing, dup, affected = memo(
            "quality",
            None,
            lambda: (
                int(df.isna().sum().sum()),
                int(df.duplicated().sum()),
                int(df.isna().any().sum()),
            ),
        )
        labels = ["数据行数", "字段数量", "缺失值", "完整率"]
        vals = [
            f"{len(df):,}",
            len(df.columns),
            f"{missing:,}",
            f"{1 - missing / df.size:.2%}",
        ]
        hints = [
            f"重复行 {dup:,}",
            f"数值列 {len(dt.numeric(df))}",
            f"涉及 {affected} 列",
            f"共 {df.size:,} 个单元格",
        ]
        shapes[:2] = [
            "M3 3h18v18H3zM3 9h18M3 15h18M10 9v12",
            "M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 14h7v7h-7z",
        ]
        shapes[2:] = [
            "M12 3 2 21h20L12 3ZM12 10v4m0 3v.2",
            "M22 12a10 10 0 1 1-20 0 10 10 0 0 1 20 0ZM7 12l4 4 6-8",
        ]
    tiles = []
    for i, label in enumerate(labels):
        color = COLORS[i]
        spark = ""
        if previous is not None:
            delta = v[i] / before[i] - 1
            hint = f"""<b style="color:{"#099974" if delta >= 0 else "#ea596d"}">{"↗" if delta >= 0 else "↘"} {abs(delta):.1%}</b>较上期"""
            values = [day[i] for day in days]
            points = " ".join(
                f"{100 * j / (len(days) - 1):.1f},{35 - 30 * (val - min(values)) / (max(values) - min(values) or 1):.1f}"
                for j, val in enumerate(values)
            )
            spark = f'<svg class="spark" viewBox="0 0 100 42" preserveAspectRatio="none"><polygon points="0,42 {points} 100,42" fill="{color}" opacity=".09"/><polyline points="{points}" stroke="{color}" stroke-linejoin="round" stroke-width="2.2" fill="none"/></svg>'
        else:
            hint = hints[i]
        tiles.append(
            f"""<div class="stat" style="--c:{color}"><label><i><svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="{color}" stroke-width="1.8" stroke-linejoin="round" stroke-linecap="round"><path d="{shapes[i]}"/></svg></i>{label}</label><strong>{vals[i]}</strong><small>{hint}</small>{spark}</div>"""
        )
    artwork('<div class="cards">' + "".join(tiles) + "</div>")


def sales_dashboard(df):
    start, end = df["订单日期"].min(), df["订单日期"].max()
    prior = S.frame[
        S.frame["订单日期"].between(
            start - (end - start) - pd.Timedelta(days=1), start, inclusive="left"
        )
    ]
    cards(df, prior)
    left, right = st.columns([1.6, 1])
    with left, panel("trend"):
        with st.container(horizontal=True, vertical_alignment="center"):
            st.subheader("销售趋势", anchor=False)
            m = st.selectbox(
                "趋势指标",
                ["销售额", "订单量", "利润", "客单价"],
                label_visibility="collapsed",
                width=110,
            )
        chart(memo("trend", m, lambda: sales_trend(df, prior, m)), "trend")
    with right, panel("share"):
        with st.container(horizontal=True, vertical_alignment="center"):
            st.subheader("商品类别占比", anchor=False)
            m = st.selectbox(
                "占比指标",
                ["销售额", "订单量", "利润"],
                label_visibility="collapsed",
                width=110,
            )
        chart(memo("ring", m, lambda: ring(df, m)), "ring")


def overview(df):
    sales = sales_mode() and S.period
    if sales:
        sales_dashboard(df)
    else:
        cards(df)
        cols = dt.numeric(df)
        counts = cardinality(df)
        dims = [c for c in df if c not in cols and 1 < counts[c] <= 18]
        left, right = st.columns([1.45, 1])
        with left, panel("auto"):
            st.subheader("数值分布" if cols else "各字段非空记录数")
            if cols:
                x = st.selectbox("数值字段", cols)
                if df[x].notna().any():
                    chart(finish(plot(df, "直方图", x), 255), "dist")
                else:
                    st.info("该列没有有效数值。")
            else:
                table(dt.profile(df))
        with right, panel("quality"):
            if dims:
                st.subheader("分类占比")
                x = st.selectbox("分类字段", dims)
                chart(finish(plot(df, "饼图", x), 255), "cats")
            else:
                st.subheader("字段概况")
                table(dt.profile(df), 300)
    with panel("recent"):
        with st.container(horizontal=True, vertical_alignment="center"):
            st.subheader("最近订单" if sales else "数据预览")
            with st.container(width=118):
                jump("查看全部", 2, "arrow_forward")
        table((df.iloc[::-1] if sales else df).head(8))


@st.fragment
def importer(df):
    # Upload acknowledgements only rerender the import area. Navigation callbacks
    # that replace the dataset must also refresh the outer page.
    if S.page != 1:
        st.rerun()

    with panel("import"):
        st.subheader("上传文件")
        note(
            "支持 CSV、XLSX、DOCX、PPTX、PDF、TXT 和 JSON 分析。其他格式仅校验。一次一份，替换、移除或离开本页会释放临时文件。请勿上传敏感资料。"
        )
        f = uploader()
        if not S.sample or S.log:
            st.button(
                "清空当前工作数据并返回示例",
                on_click=open_example,
                args=(dt.SOURCES[0],),
                help="同时重置筛选和撤销历史，请先下载需要的结果。",
            )
        if f.done:
            st.caption(f"已接收 {f.size:,} 字节 · SHA-256")
            st.code(f.digest.hexdigest(), language=None)
            if not f.name.lower().endswith((".xlsx", ".csv") + ex.DOCS):
                st.success(
                    "文件上传完成。此格式仅提供临时接收与校验，表格分析支持 CSV 和 XLSX。"
                )
        if f.done and f.name.lower().endswith((".xlsx", ".csv") + ex.DOCS):
            raw = f.handle
            raw.seek(0)
            sheet = sep = None
            try:
                if f.name.lower().endswith(ex.DOCS):
                    st.caption("提取可读取文字。图像、扫描件及嵌入对象不做识别。")
                    new = ex.document(raw, Path(f.name).suffix.lower())
                elif f.name.lower().endswith(".xlsx"):
                    with closing(dt.workbook(raw)) as book:
                        sheets = [ws.title for ws in book.worksheets]
                        if not sheets:
                            raise dt.InputError("工作簿没有数据工作表。")
                        all_sheets = len(sheets) > 1 and st.checkbox(
                            "合并所有工作表用于跨表检索", key=f"all_{f.uid}"
                        )
                        if not all_sheets:
                            sheet = st.selectbox(
                                "选择工作表", sheets, key=f"sheet_{f.uid}"
                            )
                        with st.spinner("正在分批读取工作表，请稍候…"):
                            new = (
                                ex.sheets(book)
                                if all_sheets
                                else dt.read_sheet(book, sheet)
                            )
                else:
                    options = {
                        "自动识别": None,
                        "逗号": ",",
                        "分号": ";",
                        "制表符": "\t",
                        "竖线": "|",
                    }
                    sep = options[st.selectbox("分隔符", options.keys())]
                    with st.spinner("正在分批读取数据，请稍候…"):
                        new = dt.load(raw, f.name, sheet, sep)
            except (UnicodeError, csv.Error):
                st.warning(
                    "请检查文件内容、编码或分隔符，文本请使用 UTF-8 或 GB18030。"
                )
            except dt.InputError as e:
                note(str(e))
            except Exception:  # noqa: BLE001 - malformed workbooks raise parser-specific exceptions
                st.warning(
                    "文件已接收，但无法提取内容，请确认格式正确、文件未加密且有可读取的内容。"
                )
            else:
                st.caption(
                    f"识别到 {len(new):,} 行 × {len(new.columns)} 列。确认导入会替换当前工作区。"
                )
                table(new.head(6))
                st.button(
                    "确认导入",
                    type="primary",
                    on_click=install,
                    args=(new, f.name, False),
                )
    with panel("demos"):
        st.subheader("示例数据集")
        for container, name, desc in zip(
            st.columns(3),
            dt.SOURCES,
            [
                "按日期、品类和地区分析销售表现",
                "比较各班级和不同科目的成绩分布",
                "含缺失和重复记录，适合练习清洗",
            ],
        ):
            with container:
                st.markdown(f"**{name}**")
                note(desc)
                st.button(
                    "打开" + name,
                    on_click=open_example,
                    args=(name,),
                    width="stretch",
                )
        st.caption("打开示例将替换当前工作区，切换前请先导出需要保留的修改。")


def preview(df):
    with panel("filter"):
        st.subheader("搜索与筛选")
        a, b = st.columns([1.2, 1])
        text = a.text_input(
            "全文搜索", placeholder="输入关键词，按回车搜索", key=f"search{S.version}"
        )
        field = b.selectbox(
            "筛选字段",
            df.columns,
            index=None,
            placeholder="可选",
            key=f"filter{S.version}",
        )
        mask = pd.Series(True, index=df.index)
        if text:
            mask = df.apply(
                lambda s: s.astype("string").str.contains(
                    text, regex=False, case=False, na=False
                )
            ).any(axis=1)
        if field:
            s = df[field]
            if s.notna().any() and field in dt.numeric(df):
                low, high = st.columns(2)
                lo = low.number_input(
                    "最小值", value=float(s.min()), key=f"low{S.version}_{field}"
                )
                hi = high.number_input(
                    "最大值", value=float(s.max()), key=f"high{S.version}_{field}"
                )
                mask &= s.between(lo, hi)
            elif s.nunique() <= 250:
                selected = st.multiselect(
                    "保留指定值", s.dropna().astype(str).unique().tolist()
                )
                if selected:
                    mask &= s.astype(str).isin(selected)
            else:
                q = st.text_input("字段包含", key=f"contains_{S.version}_{field}")
                if q:
                    mask &= s.astype("string").str.contains(
                        q, regex=False, case=False, na=False
                    )
        cols = st.multiselect(
            "仅保留指定列（留空则全部保留）",
            df.columns.tolist(),
            key=f"keep{S.version}",
        )
        subset = (
            df
            if not cols and mask.fillna(False).all()
            else df.loc[mask.fillna(False), cols or list(df.columns)]
        )
        st.caption(
            f"匹配 {len(subset):,} 行 · {len(subset.columns)} 列。应用后其他页面也会使用这个范围。"
        )
        st.button(
            "应用筛选",
            on_click=apply_change,
            args=(subset, "筛选数据"),
            disabled=subset.empty or subset is df or subset.equals(df),
            type="primary",
        )
    with panel("records"):
        st.subheader("数据明细")
        size = 50
        pages = max(1, (len(subset) + size - 1) // size)
        pos = st.number_input(f"页码 · 共 {pages} 页", 1, pages, 1)
        table(subset.iloc[(pos - 1) * size : pos * size], 416)
    statistics(subset, reuse=subset is df)


def statistics(df, reuse=True):
    with panel("stats"):
        st.subheader("字段概况")
        table(
            memo("profile", None, lambda: dt.profile(df)) if reuse else dt.profile(df)
        )
        if dt.numeric(df) and not df.empty:
            st.subheader("描述统计")
            table(
                memo("summary", None, lambda: dt.summary(df))
                if reuse
                else dt.summary(df)
            )
            st.caption(
                "标准差和方差采用样本口径。异常值按 1.5 倍四分位距计算，仅供核查。"
            )


def cleaning(df):
    cards(df)
    with panel("clean"):
        st.subheader("清洗工作台")
        st.caption("先预览修改，再选择应用。操作仅作用于当前范围，原始数据可恢复。")
        actions = [
            "删除重复行",
            "删除缺失行",
            "均值填充",
            "中位数填充",
            "自定义填充",
            "删除异常行",
            "重命名列",
            "删除列",
            "转换类型",
        ]
        action = st.selectbox("操作", actions)
        col = arg = None
        if action != "删除重复行":
            options = (
                dt.numeric(df)
                if action in ["删除异常行", "均值填充", "中位数填充"]
                else list(df.columns)
            )
            if not options:
                st.info("当前没有数值列。可先使用转换类型。")
                return
            col = st.selectbox(
                "操作字段",
                options,
                index=None if action == "删除缺失行" else 0,
                placeholder="任意字段缺失时删除",
            )
            if action == "转换类型":
                arg = st.radio("目标类型", ["数值", "文本", "日期"], horizontal=True)
            if action in ("重命名列", "自定义填充"):
                arg = st.text_input(
                    "新列名" if action == "重命名列" else "填充值",
                    key=f"edit_{S.version}_{action}_{col}",
                    max_chars=256 if action == "重命名列" else 1024,
                )
            if action == "删除异常行":
                flagged = df[dt.outliers(df[col])]
                st.caption(
                    f"按 1.5 倍四分位距检测，发现 {len(flagged):,} 个异常值。异常不一定代表错误。"
                )
                if not flagged.empty:
                    table(flagged.head(10))
        try:
            new = dt.clean(df, action, col, arg)
        except (TypeError, ValueError, OverflowError) as e:
            note(str(e))
            return
        note(
            f"行数 {len(df):,} → {len(new):,}　 ·　列数 {len(df.columns)} → {len(new.columns)}　 ·　缺失值 {df.isna().sum().sum()} → {new.isna().sum().sum()}"
        )
        table(new.head(6))
        changed = not new.equals(df.reset_index(drop=True))
        st.button(
            "应用清洗",
            type="primary",
            on_click=apply_change,
            args=(new, action),
            disabled=not changed,
            icon=":material/check:",
        )
        if not changed:
            st.caption("当前操作没有产生变化。")
        if S.log:
            st.caption("操作记录　" + " → ".join(S.log[-6:]))


def chart_window(df, kind, x, y, group, agg):
    params = (x, y, group, agg)
    ranks = memo("rank", params, lambda: rank_categories(df, x, y, group, agg))
    if len(ranks) <= 20:
        return None
    lines = kind in ("折线图", "面积图")
    sizes = (
        [50, 100, 200, 500]
        if lines
        else ([10, 15, 20] if kind == "饼图" else [10, 20, 30, 50])
    )
    a, b, c, d = st.columns([2, 1.4, 1, 1])
    identity = f"{S.version}_{x}"
    query = a.text_input(
        "搜索分类",
        placeholder="输入分类关键词",
        key="cat_search_" + identity,
        max_chars=100,
    ).strip()
    if not lines:
        order = b.selectbox("排序方式", ["数值从高到低", "数值从低到高", "分类顺序"])
        if order != "分类顺序":
            ranks = memo(
                "sorted",
                (params, order),
                lambda: ranks.sort_values(
                    ascending=order == "数值从低到高", kind="stable"
                ),
            )
    else:
        b.caption("按 X 轴顺序展示")
    size = c.selectbox(
        "每页分类数", sizes, index=2 if lines else (0 if kind == "饼图" else 1)
    )
    matches = ranks.index
    if query:
        matches = matches[
            matches.astype(str).str.contains(query, case=False, regex=False, na=False)
        ]
    if not len(matches):
        st.info("没有匹配的分类，请修改搜索词或清空搜索框。")
        return matches
    pages = (len(matches) + size - 1) // size
    key = f"cat_page_{identity}_{kind}_{y}_{group}_{agg}_{size}_{query}_{pages}"
    page = d.number_input("页码", 1, pages, 1, key=key)
    start = (page - 1) * size
    shown = matches[start : start + size]
    details = f"共 {len(ranks):,} 个分类"
    if query:
        details += f" · 匹配 {len(matches):,} 个"
    details += f" · 显示第 {start + 1:,}–{start + len(shown):,} 项 · 第 {page:,} / {pages:,} 页"
    if kind == "饼图" and len(shown) < len(ranks):
        details += " · 页外分类的聚合值合并为其余分类，占比按全部分类计算"
    st.caption(details)
    if agg == "求和" and y and "评分" in y:
        st.caption("同名记录的评分会相加。如要比较平均评分，请将聚合方式改为“平均值”。")
    return shown


def visuals(df):
    with panel("plot"):
        kind = st.selectbox("图表类型", TYPES)
        nums = dt.numeric(df)
        cols = list(df.columns)
        counts = cardinality(df)
        group = x = y = None
        agg = "计数"
        if kind in ["散点图", "箱线图", "直方图", "相关性热力图"] and not nums:
            st.info("此图需要数值列，可在数据清洗中先转换字段类型。")
            return
        if kind == "相关性热力图":
            st.caption(
                "按非空数据对计算 Pearson 相关系数。常量列或样本不足的单元格留空。"
            )
        else:
            a, b, c = st.columns(3)
            if kind != "箱线图":
                xs = nums if kind in ["直方图", "散点图"] else cols
                first = next(
                    (v for v in xs if 1 < counts[v] <= 15 and v not in nums),
                    xs[0],
                )
                if kind in ["折线图", "面积图"]:
                    first = next(iter(df.select_dtypes(include="datetime")), xs[0])
                x = a.selectbox("X 轴 / 分类", xs, index=xs.index(first))
            if kind in ["散点图", "箱线图"]:
                y = b.selectbox("Y 轴", nums, index=int(len(nums) > 1 and x == nums[0]))
            elif kind != "直方图":
                choices = list(AGGS) if nums else ["计数"]
                agg = b.selectbox("聚合方式", choices)
                if agg != "计数":
                    y = c.selectbox("数值字段", nums)
            if kind != "饼图":
                groups = [v for v in cols if v not in (x, y) and counts[v] <= 20]
                if groups:
                    group = st.selectbox(
                        "分组字段（可选）", groups, index=None, placeholder="不分组"
                    )
        t, k = st.columns([4, 1])
        title = t.text_input("图表标题", placeholder="自定义标题", max_chars=80)
        color = k.color_picker("主色", COLORS[0])
        try:
            visible = None
            if kind in CATEGORY_TYPES:
                visible = chart_window(df, kind, x, y, group, agg)
                if visible is not None and not len(visible):
                    return
            source = df
            if visible is not None and kind != "饼图":
                # Slice the aggregation, not the original rows. No second full groupby.
                if group is None:
                    totals = memo(
                        "rank",
                        (x, y, group, agg),
                        lambda: rank_categories(df, x, y, group, agg),
                    )
                    label = "记录数" if agg == "计数" else f"{y} · {agg}"
                    while label == x:
                        label += "（值）"
                    source = totals.reindex(visible).rename(label).reset_index()
                else:
                    source = df.loc[
                        df[x].isin(visible),
                        list(dict.fromkeys(c for c in (x, y, group) if c is not None)),
                    ]
            fig = plot(
                source,
                kind,
                x,
                y,
                group,
                agg,
                escape(title),
                color,
                visible=visible,
                preaggregated=visible is not None and kind != "饼图" and group is None,
            )
        except (ValueError, TypeError, KeyError, OverflowError) as e:
            note("无法绘图，请调整字段或筛选范围。" + str(e))
            return
        chart(fig, "custom")
        st.caption(
            "悬停查看数值，使用图表工具栏的相机按钮下载 PNG。绘图时忽略所选字段含空值的记录。"
        )


def analysis(df):
    if not center.show(df, apply_change, memo):
        return
    with panel("report"):
        st.subheader("统计发现")
        st.caption("以下结论通过当前范围内的统计量自动生成。")
        for title, desc in memo("insights", None, lambda: dt.insights(df)):
            st.markdown("**" + title + "**")
            note(desc)
    statistics(df)


def downloads(df):
    with panel("download"):
        st.subheader("下载当前数据或分析报告")
        note(f"{S.name} · {len(df):,} 行 × {len(df.columns)} 列")
        note(
            "点击下载时生成文件，导出范围以已应用的筛选和清洗为准。CSV 与 Excel 中可能触发公式的文本前会添加单引号。"
        )
        opts = [
            ("CSV", "UTF-8 编码，便于后续处理", "text/csv"),
            (
                "XLSX",
                "Excel 工作簿，保留数值和日期",
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            ),
            ("HTML", "可直接打印的统计报告", "text/html"),
        ]
        for kind, desc, mime in opts:
            with st.container(horizontal=True, vertical_alignment="center"):
                with st.container(width="stretch"):
                    st.markdown(f"**{kind}**")
                    note(desc)
                st.download_button(
                    "下载 " + kind,
                    partial(dt.export, df, kind),
                    "DataVision." + kind.lower(),
                    mime,
                    icon=":material/download:",
                    on_click="ignore",
                    type="primary" if kind == "CSV" else "secondary",
                )
    with panel("check"):
        st.subheader("导出预览")
        table(df.head(8))


if "original" not in S:
    open_example(dt.SOURCES[0])
sidebar()
heading()
[overview, importer, preview, cleaning, visuals, analysis, downloads][S.page](
    selection()
)
