"""Local document extraction, literal retrieval and deterministic analytics."""

import json
import re
from itertools import chain
from zipfile import ZipFile

import pandas as pd
from defusedxml.ElementTree import iterparse

import data as dt

DOCS = (".txt", ".json", ".docx", ".pptx", ".pdf")


def documents(raw, ext):
    raw.seek(0)
    if ext in (".docx", ".pptx"):
        with ZipFile(raw) as z:
            names = (
                ["word/document.xml"]
                if ext == ".docx"
                else sorted(
                    (
                        n
                        for n in z.namelist()
                        if re.fullmatch(r"ppt/slides/slide\d+\.xml", n)
                    ),
                    key=lambda n: int(re.search(r"\d+", n)[0]),
                )
            )
            for name in names:
                info = z.getinfo(name)
                if info.file_size > 1000 * max(1, info.compress_size):
                    raise dt.InputError("压缩比例异常，已停止解析。")
                with z.open(name) as f:
                    i = 0
                    for _, node in iterparse(f):
                        if node.tag.endswith("}p"):
                            i += 1
                            if i % 512 == 0:
                                dt.memory_check()
                            value = "".join(
                                t.text or ""
                                for t in node.iter()
                                if t.tag.endswith("}t")
                            )
                            prefix = (
                                ""
                                if ext == ".docx"
                                else f"幻灯片 {re.search('[0-9]+', name)[0]} · "
                            )
                            yield prefix + f"段落 {i}", value
                            node.clear()
    elif ext == ".pdf":
        from pypdf import PdfReader

        pdf = PdfReader(raw, strict=False)
        if pdf.is_encrypted:
            raise dt.InputError("请先解密 PDF。")
        for i, page in enumerate(pdf.pages, 1):
            dt.memory_check()
            yield f"第 {i} 页", page.extract_text()
    else:
        b = raw.read()
        try:
            text = b.decode("utf-8-sig")
        except UnicodeError:
            text = b.decode("gb18030")
        if ext == ".txt":
            for i, line in enumerate(text.splitlines(), 1):
                yield f"第 {i} 行", line
        else:

            def walk(x, path):
                if isinstance(x, dict):
                    for k, v in x.items():
                        yield from walk(
                            v, path + "[" + json.dumps(k, ensure_ascii=False) + "]"
                        )
                elif isinstance(x, list):
                    for i, v in enumerate(x):
                        yield from walk(v, f"{path}[{i}]")
                else:
                    yield path, x if isinstance(x, str) else json.dumps(x)

            yield from walk(json.loads(text), "$")


def document(raw, ext):
    rows = pd.DataFrame(
        ((p, v.strip()) for p, v in documents(raw, ext) if v.strip()),
        columns=["来源位置", "正文"],
    )
    if rows.empty:
        raise dt.InputError("没有可提取的文字。图片或扫描件请先进行 OCR 识别。")
    return rows


def sheets(book):
    frames = []
    for ws in book.worksheets:
        ws.reset_dimensions()
        rows = ws.iter_rows(values_only=True)
        header = next(rows, None)
        if not header:
            continue
        try:
            part = dt.tabular(chain([header], rows), excel=True)
        except dt.InputError as e:
            if str(e).startswith("未找到数据行"):
                continue
            raise dt.InputError(f"工作表 {ws.title} 无法合并。{e}") from e
        if {"来源工作表", "来源行号"} & set(part):
            raise dt.InputError("来源列名冲突，请单独导入工作表。")
        part.insert(0, "来源行号", part.attrs.pop("source_rows"))
        part.insert(0, "来源工作表", ws.title)
        frames.append(part)
    if not frames:
        raise dt.InputError("未找到有效工作表。")
    out = pd.concat(frames, ignore_index=True)
    for c in out.select_dtypes(include=["object", "str"]):
        out[c] = out[c].astype("string")
    return out


def search(df, words, fields=(), exact=False, case=False, any_word=False, limits=None):
    mask = pd.Series(True, index=df.index)
    for c, (lo, hi) in (limits or {}).items():
        mask &= df[c].between(lo, hi).fillna(False)
    if not words:
        return df.index[mask]
    hits = pd.Series(not any_word, index=df.index)
    for w in words:
        found = pd.Series(False, index=df.index)
        for c in fields or list(df):
            s = df[c].astype("string")
            if exact:
                match = s.eq(w) if case else s.str.lower().eq(w.lower())
            else:
                match = s.str.contains(w, case=case, regex=False, na=False)
            found |= match.fillna(False)
        if any_word:
            hits |= found
        else:
            hits &= found
    return df.index[mask & hits]


def advice(df):
    missing = df.isna().sum()
    dup = int(df.duplicated().sum())
    completeness = 1 - missing.sum() / df.size
    score = 100 * (completeness + 1 - dup / len(df)) / 2
    lines = [
        f"质量参考分 {score:.1f}/100，完整率 {completeness:.1%} 和非重复行占比 {1 - dup / len(df):.1%} 各占一半。"
    ]
    if missing.sum():
        lines.append(
            f"「{missing.idxmax()}」缺失 {missing.max():,} 条，建议先核对来源，再决定是否填补。"
        )
    if dup:
        lines.append(f"有 {dup:,} 条重复记录（不含首次），建议核对业务主键后再去重。")
    nums = [c for c in dt.numeric(df) if c != "来源行号"]
    if nums:
        for c in nums:
            s = df[c].dropna()
            if len(s) < 4:
                continue
            n = int(dt.outliers(s).sum())
            if n:
                lines.append(
                    f"「{c}」有 {n:,} 个值超出 1.5 倍四分位距边界，建议查看箱线图并逐条核实。"
                )
            if s.mean() > 0 and s.min() >= 0 and s.sum() > 0:
                top = s.nlargest(max(1, len(s) // 10))
                lines.append(
                    f"「{c}」最高的 {len(top):,} 条占该列总和的 {top.sum() / s.sum():.1%}。若数值可加总，建议比较头部与其余记录的特征。"
                )
            break
    if "正文" in df:
        lines.append(
            f"共 {len(df):,} 个文本片段。建议检索“风险”“目标”“结论”等关键词，结合原文核对。"
        )
    if len(lines) == 1:
        lines.append("未检出缺失或整行重复，建议继续核对字段类型和分类拼写。")
    return "\n".join(lines)


OPS = {
    "超过": ">",
    "大于": ">",
    "高于": ">",
    "低于": "<",
    "小于": "<",
    "不少于": ">=",
    "至少": ">=",
    "不低于": ">=",
    "不超过": "<=",
    "不高于": "<=",
    "至多": "<=",
    "等于": "=",
    "≥": ">=",
    "≤": "<=",
}


def answer(df, q):
    """Return an explanation and the exact supporting row selection."""
    nums = [c for c in dt.numeric(df) if c != "来源行号"]
    cols = sorted(nums, key=lambda c: q.find(c) if c in q else len(q))
    named = [c for c in cols if c in q]
    x = named[0] if named else (cols[0] if len(cols) == 1 else None)
    if re.search("建议|质量|诊断", q):
        return advice(df), df
    if re.search("总结|概况|概览|特点", q):
        if "正文" in df:
            return "原文摘录（按顺序取前 5 段）\n" + "\n".join(
                f"{p}  {v[:180]}"
                for p, v in zip(df["来源位置"].head(), df["正文"].head())
            ), df
        return "\n".join(desc for _, desc in dt.insights(df)), df
    if re.match(r"查找|搜索|检索|包含", q) and not re.fullmatch(
        r"(查找|搜索|检索)(重复记录|异常值|缺失值)", q
    ):
        terms = q[2:].strip(" ：:？?").split()
        if not terms:
            return "请在查找后输入关键词。", None
        df = df.loc[search(df, terms)]
        return f"匹配 {'、'.join(terms)} 的记录共 {len(df):,} 条。", df
    if "重复" in q:
        df = df[df.duplicated(keep=False)]
    elif "缺失" in q:
        df = df[df.isna().any(axis=1)]
    elif "异常" in q:
        if not x:
            return "请指定一个数值字段，例如“销售额异常值”。", None
        df = df[dt.outliers(df[x]).fillna(False)]
    else:
        conditions = []
        year = re.search(r"(\d{4})年(以后|之后|以前|之前)", q)
        if year:
            c = next((c for c in nums if "年" in c), None)
            if not c:
                return "请指定数值年份字段，例如“年份大于2010”。", None
            op = ">" if "后" in year[2] else "<"
            q = q.replace(year[0], c + op + year[1])
        for match in re.finditer(
            r"(不超过|不低于|不高于|不少于|至少|至多|超过|大于|高于|低于|小于|等于|>=|<=|[><=≥≤])\s*(-?\d+(?:\.\d+)?)",
            q,
        ):
            before = q[: match.start()]
            field = max((c for c in nums if c in before), key=before.rfind, default=x)
            if not field:
                return "请注明要比较的数值字段。", None
            op, num = match.groups()
            method = {">": "gt", "<": "lt", "=": "eq", ">=": "ge", "<=": "le"}[
                OPS.get(op, op)
            ]
            conditions.append(field + op + num)
            df = df[getattr(df[field], method)(float(num)).fillna(False)]
        if conditions and not re.search(
            "平均|均值|总和|合计|求和|中位|总额|最高|最大|最低|最小|排名|相关|前[0-9]",
            q,
        ):
            return "按 " + "、".join(
                conditions
            ) + f" 筛选，共找到 {len(df):,} 条记录。", df
        if df.empty:
            return "没有符合条件的记录。", df
        if "相关" in q and len(named) >= 2:
            a, b = named[:2]
            valid = df.dropna(subset=[a, b])
            if len(valid) < 2 or valid[a].nunique() < 2 or valid[b].nunique() < 2:
                return "有效样本不足或字段是常量，无法计算相关性。", valid
            return (
                f"「{a}」与「{b}」的 Pearson 相关系数为 {valid[a].corr(valid[b]):.3f}，相关性不能证明因果。",
                valid,
            )
        if re.search(
            "平均|均值|总和|合计|求和|中位|总额|最高|最大|最低|最小|前\\s*\\d|排名", q
        ):
            if not x:
                return "请指定数值字段，可选 " + "、".join(nums[:12]), None
            valid = df.dropna(subset=[x])
            if valid.empty:
                return "该字段没有有效数值。", valid
            for pattern, label, method in [
                ("平均|均值", "平均值", "mean"),
                ("中位", "中位数", "median"),
                ("合计|求和|总和|总额", "总和", "sum"),
            ]:
                if re.search(pattern, q):
                    return (
                        f"「{x}」{label}为 {getattr(valid[x], method)():,.4f}，按 {len(valid):,} 条非空值计算。",
                        valid,
                    )
            n = re.search(r"(?:前|最高|最低|最大|最小)的?\s*(\d{1,9}|十)", q)
            k = 10 if not n or n[1] == "十" else max(1, int(n[1]))
            low = bool(re.search("最低|最小", q))
            df = valid.sort_values(x, ascending=low, kind="stable").head(k)
            return (
                f"按「{x}」{'升' if low else '降'}序取前 {len(df):,} 条，首条为 {df[x].iloc[0]:,}。",
                df,
            )
        if not re.fullmatch(
            r"(?:当前|数据|文件|一共|共有|有|共|总|记录|行数|多少|几条|行|条|数|量|电影|部|[？? ])+",
            q,
        ) and not re.search("绘图|图表|柱状图|画图", q):
            return (
                "暂时无法识别这个问题。可以输入“查找 关键词”、字段名加“平均值”或“数据建议”。",
                None,
            )
    return f"共找到 {len(df):,} 条记录。" + (
        "包含重复组的首次记录。" if "重复" in q else ""
    ), df


def respond(df, question, *, interpret=None):
    """Optional provider adapter receives question and computed facts only.
    The caller must obtain consent before supplying an external interpreter.
    """
    facts, rows = answer(df, question)
    if interpret is None or rows is None:
        return facts, rows
    explanation = interpret(question=question, facts=facts)
    return facts + "\n" + str(explanation), rows
