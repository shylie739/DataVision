import pandas as pd
import plotly.express as px
import plotly.graph_objects as go

from data import numeric

COLORS = [
    "#6956f4",
    "#5095ff",
    "#20bda7",
    "#ffa742",
    "#ed7999",
    "#8c65c6",
    "#237b9d",
    "#d75174",
]
TYPES = [
    "柱状图",
    "折线图",
    "饼图",
    "散点图",
    "直方图",
    "箱线图",
    "相关性热力图",
    "面积图",
]
AGGS = {
    "求和": "sum",
    "平均值": "mean",
    "计数": "size",
    "中位数": "median",
    "最大值": "max",
    "最小值": "min",
}


def finish(fig, height=410, title=None):
    fig.update_layout(
        template="plotly_white",
        height=height,
        title=title,
        font={"family": "Microsoft YaHei, sans-serif", "color": "#515d79", "size": 12},
        colorway=COLORS,
        margin={"l": 12, "r": 15, "t": 52 if title else 18, "b": 10},
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        legend={"orientation": "h", "y": -0.2, "title_text": ""},
        hoverlabel={"bgcolor": "white"},
    )
    fig.update_yaxes(
        gridcolor="#e6eaf4", griddash="dot", zeroline=False, automargin=True
    )
    fig.update_xaxes(showgrid=False, automargin=True)
    return fig


def sales_trend(now, previous, measure):
    def daily(d):
        group = d.groupby("订单日期")
        if measure == "订单量":
            return group.size()
        if measure == "客单价":
            return group["销售额"].mean()
        return group[measure].sum()

    current = daily(now)
    last = daily(previous).reindex(current.index - pd.Timedelta(days=len(current)))
    fig = go.Figure()
    fig.add_scatter(
        x=current.index,
        y=current.values,
        name="本期",
        mode="lines",
        line={"width": 3, "color": COLORS[0], "shape": "spline", "smoothing": 0.72},
        fill="tozeroy",
        fillcolor="rgba(105,86,244,.10)",
    )
    fig.add_scatter(
        x=current.index,
        y=last.values,
        name="上期",
        mode="lines",
        line={"width": 2, "dash": "dot", "color": "#a6b4cf", "shape": "spline"},
    )
    finish(fig, 258)
    fig.update_layout(hovermode="x unified", legend={"y": 1.18, "x": 0}, margin_t=36)
    fig.update_xaxes(tickformat="%m/%d", nticks=6)
    fig.update_yaxes(rangemode="tozero", tickformat="~s")
    return fig


def ring(df, measure):
    g = df.groupby("商品类别")
    s = (g.size() if measure == "订单量" else g[measure].sum()).sort_values(
        ascending=False
    )
    fig = go.Figure(
        go.Pie(
            labels=s.index,
            values=s.values,
            hole=0.73,
            sort=False,
            marker={"colors": COLORS, "line": {"color": "white", "width": 3}},
            textinfo="none",
            hovertemplate="%{label} · %{value:,} (%{percent})<extra></extra>",
        )
    )
    fig.data[0].labels = [f"{k}   {v / s.sum():.1%}" for k, v in s.items()]
    val = f"{s.sum():,}" if measure == "订单量" else f"¥{s.sum() / 10000:.2f}万"
    finish(fig, 258)
    fig.update_layout(
        legend={
            "orientation": "v",
            "x": 1.03,
            "y": 0.5,
            "yanchor": "middle",
            "font_size": 12,
        },
        annotations=[
            {
                "text": f"{measure}<br><b>{val}</b>",
                "x": 0.5,
                "y": 0.5,
                "showarrow": False,
                "font_size": 13,
            }
        ],
        margin={"l": 4, "r": 4, "t": 12, "b": 12},
    )
    return fig


CATEGORY_TYPES = ("柱状图", "折线图", "面积图", "饼图")


def rank_categories(df, x, y, group, agg):
    """Rank complete categories before paging. Keep all subgroups together."""
    if agg == "计数":
        y = None
    fields = list(dict.fromkeys(c for c in (x, y, group) if c is not None))
    valid = df[fields].dropna()
    if valid.empty:
        raise ValueError("所选字段没有可绘制的完整记录。")
    grouped = valid.groupby(x, observed=True, sort=True)
    return grouped.size() if y is None else grouped[y].agg(AGGS[agg])


def plot(
    df,
    kind,
    x=None,
    y=None,
    group=None,
    agg="计数",
    title="",
    color=COLORS[0],
    *,
    visible=None,
    preaggregated=False,
):
    height = 410
    if kind in CATEGORY_TYPES and agg == "计数":
        y = None
    palette = [color] + [c for c in COLORS if c != color]
    if kind == "相关性热力图":
        cols = numeric(df)
        if len(cols) < 2:
            raise ValueError("至少需要两个数值字段。")
        if len(cols) > 25:
            raise ValueError("请先在数据预览里选择不超过 25 个数值字段。")
        corr = df[cols].corr()
        if not corr.notna().any().any():
            raise ValueError("有效样本不足，或数值均为常量。")
        fig = px.imshow(
            corr,
            zmin=-1,
            zmax=1,
            text_auto=".2f" if len(cols) < 11 else False,
            color_continuous_scale=["#f78588", "#fafafa", color],
            aspect="auto",
        )
    else:
        columns = list(dict.fromkeys(c for c in [x, y, group] if c is not None))
        frame = df if preaggregated else df[columns].dropna().copy()
        if frame.empty:
            raise ValueError("所选字段没有可绘制的完整记录。")
        if group:
            if frame[group].nunique() > 20:
                raise ValueError("分组超过 20 类，请先筛选或更换字段。")
            frame[group] = frame[group].astype(str)
        if kind in CATEGORY_TYPES:
            if preaggregated:
                chart = df
                label = df.columns[1]
            else:
                keys = [x] + ([group] if group else [])
                grouped = frame.groupby(keys, observed=True)
                vals = grouped.size() if agg == "计数" else grouped[y].agg(AGGS[agg])
                label = "记录数" if agg == "计数" else f"{y} · {agg}"
                while label in keys:
                    label += "（值）"
                chart = vals.rename(label).reset_index()
            if visible is None and chart[x].nunique() > (
                30 if kind == "饼图" else 3000
            ):
                ranks = rank_categories(df, x, y, group, agg)
                visible = (
                    ranks.nlargest(20)
                    if kind in ("柱状图", "饼图")
                    else ranks.iloc[:200]
                ).index
            if visible is not None and not preaggregated:
                # Match the chosen order without dropping individual group members.
                order = pd.Index(visible)
                locations = order.get_indexer(chart[x])
                chart = (
                    chart.loc[locations >= 0]
                    .iloc[locations[locations >= 0].argsort(kind="stable")]
                    .copy()
                )
                if chart.empty:
                    raise ValueError("没有匹配的分类。")
            if kind == "饼图":
                if vals.min() < 0 or vals.sum() <= 0:
                    raise ValueError("饼图要求数值非负且总和大于零。")
                if len(chart) < len(vals):
                    rest = vals[~vals.index.isin(chart[x])].sum()
                    name = f"其余分类（{len(vals) - len(chart):,} 项）"
                    chart[x] = chart[x].astype(str)
                    while name in chart[x].values:
                        name += "*"
                    chart = pd.concat(
                        [chart, pd.DataFrame({x: [name], label: [rest]})],
                        ignore_index=True,
                    )
                fig = px.pie(
                    chart,
                    names=x,
                    values=label,
                    hole=0.45,
                    color_discrete_sequence=palette,
                )
                fig.update_traces(sort=False)
            elif kind == "柱状图" and visible is not None:
                chart[x] = chart[x].astype(str)
                names = chart[x].unique().tolist()
                height = max(
                    440,
                    105
                    + len(names)
                    * max(28, 10 * (chart[group].nunique() if group else 1)),
                )
                fig = px.bar(
                    chart,
                    x=label,
                    y=x,
                    color=group,
                    orientation="h",
                    color_discrete_sequence=palette,
                )
                fig.update_layout(barmode="group")
                fig.update_yaxes(
                    type="category",
                    categoryorder="array",
                    categoryarray=names,
                    autorange="reversed",
                    title_text=None,
                    showgrid=False,
                    tickmode="array",
                    tickvals=names,
                    ticktext=[n if len(n) <= 20 else n[:19] + "…" for n in names],
                )
                if not group:
                    fig.update_traces(texttemplate="%{x:,.4~f}", textposition="auto")
            else:
                func = {"柱状图": px.bar, "折线图": px.line, "面积图": px.area}[kind]
                fig = func(
                    chart, x=x, y=label, color=group, color_discrete_sequence=palette
                )
                if kind == "柱状图":
                    fig.update_layout(barmode="group")
                else:
                    fig.update_traces(
                        mode="lines+markers" if len(chart) < 40 else "lines"
                    )
        elif kind == "直方图":
            fig = px.histogram(frame, x=x, color=group, color_discrete_sequence=palette)
        elif kind == "箱线图":
            fig = px.box(frame, y=y, color=group, color_discrete_sequence=palette)
        else:
            fig = px.scatter(
                frame,
                x=x,
                y=y,
                color=group,
                color_discrete_sequence=palette,
                opacity=0.72,
            )
    return finish(fig, height=height, title=title or None)
