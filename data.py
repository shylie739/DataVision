"""DataVision: session-independent operations. Uploaded streams are session-local."""

import csv
import random
import re
from datetime import date, timedelta
from html import escape
from io import BytesIO, TextIOWrapper
from zipfile import BadZipFile, ZipFile

import numpy as np
import pandas as pd
from openpyxl import load_workbook
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.xml import DEFUSEDXML

SOURCES = ["电商销售数据", "学生成绩数据", "个人消费数据"]
from pathlib import Path

MAX_TEXT = 12_000_000


class InputError(ValueError):
    """Only messages written by this application may be shown as file errors."""


def validate_header(name):
    if not name or len(name) > 256 or ILLEGAL_CHARACTERS_RE.search(name):
        raise InputError("列名须为 1 至 256 个字符，且不能含非法控制字符。")


def example(name):
    rng = random.Random(42)
    if name == SOURCES[1]:
        rows = []
        for i in range(180):
            base = rng.gauss(76, 9)
            scores = [min(100, max(30, round(rng.gauss(base, 7)))) for _ in range(3)]
            rows.append([f"S{i + 1:03}", f"{i // 45 + 1} 班", *scores, sum(scores)])
        return pd.DataFrame(
            rows, columns=["学号", "班级", "语文", "数学", "英语", "总分"]
        )
    if name == SOURCES[2]:
        rows = []
        for i in range(300):
            kind = rng.choice(["餐饮", "交通", "日用", "娱乐", "学习"])
            channel = rng.choice(["微信", "支付宝", "银行卡"]) if i % 23 else None
            rows.append(
                [
                    pd.Timestamp(2026, 9, 1) + pd.Timedelta(days=i // 3),
                    kind,
                    round(rng.uniform(6, 155), 2),
                    channel,
                ]
            )
        return pd.DataFrame(
            rows + rows[:4], columns=["日期", "消费类别", "金额", "支付方式"]
        )
    daily = [
        64,
        75,
        72,
        91,
        95,
        79,
        82,
        112,
        120,
        107,
        98,
        124,
        148,
        137,
        116,
        109,
        133,
        141,
        125,
        117,
        143,
        176,
        161,
        148,
        128,
        137,
        159,
        166,
        151,
        185,
    ]
    categories = ["数码电子", "服饰鞋包", "家居生活", "美妆个护", "运动户外"]
    products = [
        ["蓝牙降噪耳机", "无线机械键盘", "便携充电宝"],
        ["休闲双肩包", "纯棉卫衣", "帆布鞋"],
        ["实木置物架", "陶瓷餐具套装", "阅读台灯"],
        ["保湿精华液", "修护面霜", "补水面膜"],
        ["户外折叠椅", "瑜伽垫", "运动水杯"],
    ]
    areas = ["华东", "华南", "华北", "西南", "华中", "西北"]
    orders = []
    for i in range(180):
        day = pd.Timestamp(date(2026, 11, 30) - timedelta(days=179 - i))
        count = daily[i - 150] if i >= 150 else rng.randrange(62, 128)
        kinds = rng.choices(range(5), weights=[37, 25, 18, 12, 8], k=count)
        amounts = [rng.randint(90, 590) for _ in kinds]
        scale = count * rng.randint(317, 359) / sum(amounts)
        for c, raw in zip(kinds, amounts):
            amount = round(raw * scale)
            profit = round(amount * rng.uniform(0.11, 0.34))
            orders.append(
                [
                    f"DV{10001 + len(orders)}",
                    day,
                    rng.choice(products[c]),
                    categories[c],
                    rng.choice(areas),
                    amount,
                    profit,
                ]
            )
    return pd.DataFrame(
        orders,
        columns=[
            "订单编号",
            "订单日期",
            "商品名称",
            "商品类别",
            "销售区域",
            "销售额",
            "利润",
        ],
    )


def binary_stream(raw):
    if isinstance(raw, bytes):
        return BytesIO(raw)
    raw.seek(0)
    return raw


def memory_check():
    # Leave room for other sessions on memory-constrained container hosts.
    try:
        cg = Path("/sys/fs/cgroup")
        limit = int((cg / "memory.max").read_text().strip())
        used = int((cg / "memory.current").read_text().strip())
        stats = dict(
            line.split() for line in (cg / "memory.stat").read_text().splitlines()
        )
        if limit - used + int(stats.get("inactive_file", 0)) < min(
            limit // 8, 96 * 1024**2
        ):
            raise InputError(
                "文件已接收，当前可用内存不足以完成表格分析。请稍后重试或选择较小的工作表。"
            )
    except (OSError, ValueError) as exc:
        if isinstance(exc, InputError):
            raise


def workbook(raw):
    if not DEFUSEDXML:
        raise InputError("Excel 安全解析组件未启用，请联系管理员或改用 CSV。")
    stream = binary_stream(raw)
    try:
        with ZipFile(stream) as archive:
            entries = archive.infolist()
            names = set(archive.namelist())
            if (
                len(names) != len(entries)
                or "[Content_Types].xml" not in names
                or any(f.flag_bits & 1 for f in entries)
            ):
                raise InputError("工作簿结构异常或已加密，请重新另存为 XLSX。")
            if any(f.file_size > 1000 * max(1, f.compress_size) for f in entries):
                raise InputError("工作簿压缩比例异常，已停止解析。")
    except BadZipFile as exc:
        raise InputError("无法读取工作簿，请确认是有效的 XLSX 文件。") from exc
    memory_check()
    stream.seek(0)
    return load_workbook(stream, read_only=True, data_only=True, keep_links=False)


def read_sheet(book, sheet):
    if sheet not in [ws.title for ws in book.worksheets]:
        raise InputError("请选择有效的数据工作表。")
    ws = book[sheet]
    # Ignore inflated/stale dimensions left behind by formatting.
    ws.reset_dimensions()
    return tabular(ws.iter_rows(values_only=True), excel=True)


def tabular(rows, *, excel=False):
    rows = iter(rows)
    headers = list(next(rows, ()))
    if excel:
        while headers and headers[-1] is None:
            headers.pop()
    names = [str(v).strip() if v is not None else "" for v in headers]
    if excel:
        used = set()
        for i, name in enumerate(names):
            base = name or f"未命名列{i + 1}"
            label = base
            j = 1
            while label in used:
                j += 1
                label = f"{base}_{j}"
            names[i] = label
            used.add(label)
    if not names or not all(names) or len(set(names)) != len(names):
        raise InputError("首行需要非空且互不重复的列名。")
    for name in names:
        validate_header(name)
    # Compact batches into Arrow string buffers instead of retaining Python row objects.
    batches = []
    pending = []
    source_rows = []
    width = len(names)
    batch_size = max(1, min(8192, 100000 // width))

    def flush():
        memory_check()
        batches.append(pd.DataFrame(pending, columns=names, dtype="string[pyarrow]"))
        pending.clear()

    for i, row in enumerate(rows, 2):
        if not row or all(v is None or not str(v).strip() for v in row):
            continue
        if excel and len(row) != width:
            if len(row) > width and any(v is not None for v in row[width:]):
                raise InputError(f"第 {i} 行存在没有对应表头的数据，请补齐表头。")
            row = tuple(row[:width]) + (None,) * max(0, width - len(row))
        if len(row) != width:
            raise InputError(f"第 {i} 行的列数与表头不同，请检查分隔符。")
        source_rows.append(i)
        pending.append(row)
        if len(pending) >= batch_size:
            flush()
    if pending:
        flush()
    if not batches:
        raise InputError("未找到数据行，请检查文件或工作表。")
    df = pd.concat(batches, ignore_index=True)
    batches.clear()
    for col in names:
        s = df[col]
        if pd.api.types.is_datetime64_any_dtype(s):
            continue
        s = s.mask(s.str.fullmatch(r"\s*", na=False))
        present = s.dropna()
        df[col] = s
        if present.empty or present.str.len().max() > 64:
            continue
        if present.str.fullmatch(
            r"\d{4}[-/]\d{1,2}[-/]\d{1,2}(?:[ T]\d\d:\d\d(?::\d\d(?:\.\d+)?)?)?"
        ).all():
            dates = pd.to_datetime(s, format="mixed", errors="coerce")
            if dates.notna().sum() == len(present):
                df[col] = dates
                continue
        if (
            re.search(
                r"(?:编号|学号|电话|手机|编码|邮编|证号|^id$|_id$)", col, re.IGNORECASE
            )
            or present.str.match(r"^0\d|^\d{16,}$").any()
        ):
            continue
        numbers = pd.to_numeric(s, errors="coerce")
        if (
            numbers.notna().sum() == len(present)
            and np.isfinite(numbers.dropna()).all()
        ):
            df[col] = numbers
    df.attrs["source_rows"] = tuple(source_rows)
    return df


def load(raw, filename, sheet=None, separator=None):
    if filename.lower().endswith(".xlsx"):
        book = workbook(raw)
        try:
            return read_sheet(
                book, sheet or (book.worksheets[0].title if book.worksheets else None)
            )
        finally:
            book.close()
    if not filename.lower().endswith(".csv"):
        raise InputError("仅支持 CSV 和 XLSX 文件。")
    try:
        return read_csv(raw, separator, "utf-8-sig")
    except UnicodeDecodeError:
        pass
    return read_csv(raw, separator, "gb18030")


def read_csv(raw, separator, encoding):
    # The uploader already holds the bytes. Avoid another full-size decoded copy.
    stream = TextIOWrapper(binary_stream(raw), encoding=encoding, newline="")
    try:
        if not separator:
            try:
                separator = (
                    csv.Sniffer().sniff(stream.read(8192), delimiters=",;\t|").delimiter
                )
            except csv.Error:
                separator = ","
            stream.seek(0)

        def checked_lines():
            for line in stream:
                if "\x00" in line:
                    raise InputError("请保存为 UTF-8 或 GB18030 编码的 CSV。")
                yield line

        return tabular(csv.reader(checked_lines(), delimiter=separator, strict=True))
    finally:
        stream.detach()


def numeric(df):
    return df.select_dtypes(include="number").columns.tolist()


def outliers(s):
    q1, q3 = s.quantile([0.25, 0.75])
    band = (q3 - q1) * 1.5
    return ((s < q1 - band) | (s > q3 + band)).fillna(False)


def clean(df, action, col=None, arg=""):
    result = df.copy()
    s = df[col] if col is not None else None
    if action == "删除重复行":
        result = df.drop_duplicates()
    elif action == "删除缺失行":
        result = df.dropna(subset=[col] if col else None)
    elif action in ("均值填充", "中位数填充"):
        if col not in numeric(df) or s.dropna().empty:
            raise ValueError("请选择含有效数据的数值列。")
        result[col] = s.astype(float).fillna(
            s.mean() if action == "均值填充" else s.median()
        )
    elif action == "自定义填充":
        if not arg.strip():
            raise ValueError("请输入填充值。")
        if len(arg) > 1024 or len(arg) * int(s.isna().sum()) > MAX_TEXT:
            raise ValueError("填充值过长或填充后的文本过大，请缩短内容。")
        if col in numeric(df):
            if not np.isfinite(float(arg)):
                raise ValueError("请输入有限数值。")
            result[col] = s.astype(float).fillna(float(arg))
        elif pd.api.types.is_datetime64_any_dtype(s):
            value = pd.Timestamp(arg)
            if pd.isna(value) or value.tzinfo != s.dt.tz:
                raise ValueError("请输入与该列时区一致的有效日期。")
            result[col] = s.fillna(value)
        else:
            result[col] = s.fillna(arg)
    elif action == "删除异常行":
        result = df.loc[~outliers(s)]
    elif action == "删除列":
        result = df.drop(columns=[col])
    elif action == "重命名列":
        validate_header(arg.strip())
        if not arg.strip() or arg.strip() in df:
            raise ValueError("请填写未被使用的新列名。")
        result = df.rename(columns={col: arg.strip()})
    elif action == "转换类型":
        if arg == "文本":
            result[col] = s.astype("string")
        else:
            text = s.astype("string")
            values = (
                pd.to_numeric(text, errors="coerce")
                if arg == "数值"
                else pd.to_datetime(text, format="mixed", errors="coerce")
            )
            if values.isna().sum() > s.isna().sum() or (
                arg == "数值" and not np.isfinite(values.dropna()).all()
            ):
                raise ValueError("有值无法转换，请先修正原始数据。")
            result[col] = values
    else:
        raise ValueError("未知操作。")
    if result.empty:
        raise ValueError("该操作会清空整个数据集，未应用。")
    return result.reset_index(drop=True)


def profile(df):
    return pd.DataFrame(
        {
            "字段": df.columns,
            "类型": df.dtypes.astype(str).values,
            "非空值": df.count().values,
            "缺失值": df.isna().sum().values,
            "不同值": df.nunique().values,
        }
    )


def summary(df):
    if not numeric(df):
        return pd.DataFrame()
    x = df[numeric(df)].astype(float)
    return (
        pd.DataFrame(
            {
                "均值": x.mean(),
                "中位数": x.median(),
                "最小值": x.min(),
                "最大值": x.max(),
                "标准差": x.std(),
                "方差": x.var(),
                "异常值": x.apply(lambda s: outliers(s).sum()),
            }
        )
        .round(3)
        .rename_axis("字段")
        .reset_index()
    )


def insights(df):
    missing = int(df.isna().sum().sum())
    notes = [
        (
            "数据质量",
            f"共 {len(df):,} 行、{len(df.columns)} 列，缺失 {missing:,} 个单元格，完整率 {1 - missing / df.size:.2%}。有 {df.duplicated().sum():,} 个重复行（不含首次出现）。",
        )
    ]
    cols = [c for c in numeric(df) if df[c].notna().any()]
    cats = [
        c
        for c in df
        if c not in cols
        and 1 < df[c].nunique() <= 30
        and not pd.api.types.is_datetime64_any_dtype(df[c])
    ]
    dates = list(df.select_dtypes(include="datetime"))
    if cats:
        v = df[cats[0]].value_counts()
        notes.append(
            (
                "类别分布",
                f"「{cats[0]}」中出现最多的是「{v.index[0]}」，共 {v.iloc[0]:,} 条，占该列非空记录的 {v.iloc[0] / v.sum():.1%}。",
            )
        )
    if cols:
        c = cols[0]
        s = df[c]
        notes.append(
            (
                "数值分布",
                f"「{c}」均值 {s.mean():,.2f}，中位数 {s.median():,.2f}，范围 {s.min():,.2f} 至 {s.max():,.2f}。",
            )
        )
        if dates:
            series = df.groupby(df[dates[0]].dt.normalize())[c].mean().dropna()
            if len(series) > 1:
                notes.append(
                    (
                        "时间趋势",
                        f"按「{dates[0]}」统计，「{c}」日均值最高的一天是 {series.idxmax():%Y-%m-%d}（{series.max():,.2f}）。首末两天的均值相差 {series.iloc[-1] - series.iloc[0]:+,.2f}。",
                    )
                )
        flags = [(int(outliers(df[c]).sum()), c) for c in cols]
        count, field = max(flags)
        notes.append(
            (
                "异常检查",
                f"以 1.5 倍四分位距为界，共发现 {sum(n for n, _ in flags)} 个异常数值。"
                + (
                    f"「{field}」最多，有 {count} 个，建议核对后再清洗。"
                    if count
                    else ""
                ),
            )
        )
        corr = df[cols].corr(min_periods=3)
        pairs = (
            corr.where(np.triu(np.ones(corr.shape), 1).astype(bool)).stack().dropna()
        )
        if not pairs.empty:
            a, b = pairs.abs().idxmax()
            notes.append(
                (
                    "相关性",
                    f"绝对相关系数最大的一对是「{a}」和「{b}」，Pearson 系数为 {pairs[a, b]:.3f}。相关性不能证明因果关系。",
                )
            )
    return notes


def safe_cell(v):
    if isinstance(v, str) and re.match(
        r"^[\s\ufeff\u200b-\u200f\u2060]*[=+@\-＝＋＠－]", v
    ):
        return "'" + v
    return v


def export(df, kind):
    if kind == "HTML":
        body = "".join(
            f"<h2>{escape(k)}</h2><p>{escape(v)}</p>" for k, v in insights(df)
        )
        for title, table in [("字段概况", profile(df)), ("描述统计", summary(df))]:
            if not table.empty:
                body += f"<h2>{title}</h2>" + table.to_html(
                    index=False, escape=True, na_rep="—"
                )
        return (
            """<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'"><title>DataVision 分析报告</title>
        <style>body{font:16px/1.8 system-ui;margin:5% auto;max-width:1000px;padding:16px;color:#222943}
        h2{font-size:19px;color:#5943e7}table{border-collapse:collapse;width:100%;font-size:14px}
        td,th{padding:8px;border:1px solid #ddd;text-align:left}th{background:#f3f2fe}</style>
        <h1>DataVision · 数据分析报告</h1>"""
            + body
            + "</html>"
        ).encode()
    if kind not in {"CSV", "XLSX"}:
        raise ValueError("不支持该格式。")
    if kind == "XLSX":
        for col in df:
            validate_header(col)
            if isinstance(df[col].dtype, pd.DatetimeTZDtype):
                raise TypeError("Excel 无法保存时区，请先转为文本。")
            if col not in numeric(df):
                values = [col, *df[col].dropna()]
                if any(
                    isinstance(v, str)
                    and (len(v) > 32766 or ILLEGAL_CHARACTERS_RE.search(v))
                    for v in values
                ):
                    raise ValueError("存在无法写入 Excel 的长文本或控制字符。")
    safe = df.copy()
    for c in safe:
        if c not in numeric(df) and not pd.api.types.is_datetime64_any_dtype(df[c]):
            safe[c] = df[c].map(safe_cell, na_action="ignore")
    safe.columns = [safe_cell(c) for c in safe.columns]
    if kind == "CSV":
        return safe.to_csv(
            index=False, quoting=csv.QUOTE_ALL, lineterminator="\r\n"
        ).encode("utf-8-sig")
    buf = BytesIO()
    safe.to_excel(
        buf, index=False, engine="openpyxl", sheet_name="数据", freeze_panes=(1, 0)
    )
    return buf.getvalue()
