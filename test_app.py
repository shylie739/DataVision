"""Run with python -m unittest -v from the repository root."""

import csv
import hashlib
import unittest
from base64 import b64encode
from io import BytesIO, StringIO
from pathlib import Path
from unittest.mock import patch

import pandas as pd
from openpyxl import load_workbook
from streamlit.testing.v1 import AppTest

import data as dt
from charts import TYPES, plot, rank_categories
from transfer import Upload


class DataTests(unittest.TestCase):
    def setUp(self):
        self.df = dt.load(
            (
                "编号,日期,城市,金额,成本\n001,2026-01-01,上海,10,5\n002,2026-01-02,北京,20,7\n"
                "003,2026-01-02,上海,15,9\n004,2026-01-03,上海,,10\n004,2026-01-03,上海,,10\n"
            ).encode("gb18030"),
            "a.csv",
        )

    def test_csv(self):
        self.assertEqual(self.df.iloc[0, 0], "001")
        self.assertEqual(self.df["金额"].sum(), 45)
        self.assertEqual(self.df["日期"].iloc[0], pd.Timestamp(2026, 1, 1))
        self.assertEqual(dt.load(b"x;y\n1;2\n", "x.csv").shape, (1, 2))
        for raw in (b"", b"a,b\n", b"a,a\n1,2", b"a,b\n1,2,3"):
            with self.assertRaises(ValueError):
                dt.load(raw, "test.csv")

    def test_sheet_choice(self):
        stream = BytesIO()
        with pd.ExcelWriter(stream, engine="openpyxl") as wb:
            self.df[:1].to_excel(wb, sheet_name="A", index=False)
            self.df.to_excel(wb, sheet_name="B", index=False)
        self.assertEqual(dt.load(stream.getvalue(), "a.xlsx", "B").shape, (5, 5))

    def test_cleaning(self):
        x = dt.clean(self.df, "删除重复行")
        self.assertEqual(len(x), 4)
        self.assertEqual(len(dt.clean(x, "删除缺失行")), 3)
        for method in ("均值填充", "中位数填充"):
            self.assertEqual(dt.clean(x, method, "金额")["金额"].iloc[-1], 15)
        self.assertEqual(dt.clean(x, "自定义填充", "金额", "17")["金额"].iloc[-1], 17)
        self.assertIn("销售额", dt.clean(x, "重命名列", "金额", "销售额"))
        self.assertNotIn("金额", dt.clean(x, "删除列", "金额"))
        with self.assertRaises(ValueError):
            dt.clean(x, "转换类型", "城市", "数值")
        self.assertEqual(self.df["金额"].isna().sum(), 2)
        self.assertEqual(
            len(dt.clean(pd.DataFrame({"a": [1, 1, 1, 1, 100]}), "删除异常行", "a")), 4
        )

    def test_charts(self):
        for kind in TYPES:
            x = "成本" if kind in ("直方图", "散点图") else "城市"
            fig = plot(self.df, kind, x, "金额", agg="求和")
            self.assertTrue(fig.data, kind)
            self.assertTrue(fig.to_json())

    def test_many_movies(self):
        df = pd.DataFrame(
            {
                "电影名称": [f"影片{i:05}" for i in range(62500)] + ["影片00001"],
                "评分": [i % 10 for i in range(62500)] + [10],
                "地区": ["甲"] * 62500 + ["乙"],
            }
        )
        x, y = "电影名称", "评分"
        ranks = rank_categories(df, x, y, None, "求和").sort_values(ascending=False)
        self.assertEqual(ranks.iloc[0], 11)
        fig = plot(df, "柱状图", x, y, agg="求和")
        self.assertEqual(len(fig.data[0].y), 20)
        self.assertEqual(fig.data[0].y[0], "影片00001")
        self.assertEqual(fig.data[0].x[0], 11)
        grouped = plot(df, "柱状图", x, y, "地区", agg="求和", visible=ranks.index[:1])
        self.assertEqual(sum(sum(t.x) for t in grouped.data), 11)
        for kind in ["折线图", "面积图", "柱状图", "饼图"]:
            fig = plot(df, kind, x, y, agg="求和", visible=ranks.index[20:40])
            self.assertTrue(fig.data)
            if kind == "饼图":
                self.assertEqual(sum(fig.data[0].values), df[y].sum())
            elif kind == "柱状图":
                self.assertEqual(list(fig.data[0].y), list(ranks.index[20:40]))

    def test_chart_navigation(self):
        at = AppTest.from_file(
            str(Path(__file__).with_name("app.py").resolve()), default_timeout=35
        ).run()
        df = pd.DataFrame(
            {
                "电影名称": [f"影片{i}" for i in range(3501)],
                "评分": [i % 10 for i in range(3501)],
            }
        )
        at.session_state["frame"] = df
        at.session_state["sample"] = False
        at.session_state["period"] = 0
        at.button(key="nav4").click().run()
        self.assertFalse(at.exception)
        self.assertEqual(len(at.get("plotly_chart")), 1)
        next(i for i in at.number_input if i.label == "页码").set_value(176).run()
        self.assertTrue(any("3,501–3,501" in c.value for c in at.caption))
        next(i for i in at.text_input if i.label == "搜索分类").input("影片3499").run()
        self.assertEqual(len(at.get("plotly_chart")), 1)
        self.assertTrue(any("匹配 1 个" in c.value for c in at.caption))
        next(i for i in at.text_input if i.label == "搜索分类").input("查无此片").run()
        self.assertTrue(at.info)
        self.assertFalse(at.exception)

    def test_session_speedups(self):
        at = AppTest.from_file(
            str(Path(__file__).with_name("app.py").resolve()), default_timeout=40
        ).run()
        with patch.object(dt, "export", wraps=dt.export) as generate:
            at.button(key="nav6").click().run()
            self.assertFalse(at.exception)
            generate.assert_not_called()
        with patch.object(dt, "insights", wraps=dt.insights) as inspect_data:
            at.button(key="nav5").click().run()
            at.button(key="nav5").click().run()
            self.assertEqual(inspect_data.call_count, 1)
            at.selectbox(key="period_widget").select("最近 7 天").run()
            self.assertEqual(inspect_data.call_count, 2)
            self.assertFalse(at.exception)

    def test_downloads(self):
        for form in ("CSV", "XLSX"):
            self.assertEqual(
                dt.load(dt.export(self.df, form), "a." + form.lower()).shape,
                self.df.shape,
            )
        bad = pd.DataFrame({"<script>": ["=1+2", "@sample", "-text"], "a": [-3, 1, 2]})
        self.assertNotIn(b"<script>", dt.export(bad, "HTML"))
        self.assertIn(b"'=1+2", dt.export(bad, "CSV"))
        self.assertIn(b"-3", dt.export(bad, "CSV"))
        self.assertIn("相关性", dt.export(self.df, "HTML").decode())

    def test_demo(self):
        for source in dt.SOURCES:
            df = dt.example(source)
            self.assertTrue(dt.insights(df))
            self.assertTrue(dt.summary(df).shape[0])
        self.assertEqual(len(dt.example(dt.SOURCES[0])), 17948)

    def test_upload_guards(self):
        self.assertTrue(dt.DEFUSEDXML)
        for raw, file in [
            (b"hello", "a.xlsx"),
            (b"x\n1", "a.txt"),
            (b"q" * 257 + b"\n1", "a.csv"),
        ]:
            with self.assertRaises(dt.InputError):
                dt.load(raw, file)
        with patch.object(dt, "DEFUSEDXML", False), self.assertRaises(dt.InputError):
            dt.workbook(b"test")

    def test_large_csv(self):
        raw = b"category,amount\n" + (b"x" * 1000 + b",1\n") * 13000
        frame = dt.load(raw, "large.csv")
        self.assertEqual(frame.shape, (13000, 2))
        self.assertEqual(frame["amount"].sum(), 13000)

    def test_stream_transfer(self):
        with patch("transfer.CHUNK", 3):
            item = Upload()
            packet = {
                "name": "sample.pptx",
                "id": "a",
                "size": 5,
                "offset": 0,
                "content": b64encode(b"abc").decode(),
            }
            item.accept(packet)
            item.accept(packet)
            self.assertFalse(item.done)
            with self.assertRaises(ValueError):
                item.accept({**packet, "offset": 4, "content": "YQ=="})
            item.accept({**packet, "offset": 3, "content": b64encode(b"de").decode()})
            self.assertTrue(item.done)
            self.assertEqual(
                item.digest.hexdigest(), hashlib.sha256(b"abcde").hexdigest()
            )
            handle = item.handle
            self.assertEqual(handle.read(), b"abcde")
            item.accept({"clear": True})
            self.assertTrue(handle.closed)
            self.assertFalse(item.done)

    def test_large_sheet(self):
        from openpyxl import Workbook

        book = Workbook(write_only=True)
        ws = book.create_sheet()
        ws.append(["编号", "标题", "评论"])
        for n in range(1000):
            ws.append([n, "影片", "x" * 25000])
        book.create_sheet().append(["y" * 20000] * 1000)
        payload = BytesIO()
        book.save(payload)
        self.assertEqual(dt.load(payload, "movies.xlsx").shape, (1000, 3))
        self.assertEqual(
            dt.tabular([list(map(str, range(105))), [1] * 105], excel=True).shape,
            (1, 105),
        )

    def test_export_boundaries(self):
        labels = [
            "＝test",
            "\ufeff@sample",
            " ＋abc",
            "\u200b-test",
            "one\rtwo",
            'a,"quote"',
        ]
        source = pd.DataFrame({"=heading": labels, "number": [-7] * len(labels)})
        out = dt.export(source, "CSV").decode("utf-8-sig")
        parsed = list(csv.reader(StringIO(out, newline="")))
        self.assertEqual(len(parsed), len(source) + 1)
        self.assertEqual(parsed[0][0], "'=heading")
        self.assertEqual([r[0] for r in parsed[1:5]], ["'" + x for x in labels[:4]])
        self.assertEqual([r[0] for r in parsed[5:]], labels[4:])
        wb = load_workbook(BytesIO(dt.export(source, "XLSX")))
        self.assertTrue(all(cell.data_type == "s" for cell in wb.active["A"]))
        self.assertEqual(wb.active["B2"].value, -7)
        wb.close()
        self.assertIn(b"Content-Security-Policy", dt.export(source, "HTML"))

    def test_edit_limits(self):
        with self.assertRaises(ValueError):
            dt.clean(self.df, "自定义填充", "城市", "X" * 1025)
        with self.assertRaises(ValueError):
            dt.clean(self.df, "重命名列", "城市", "abc\x08")
        with self.assertRaises(ValueError):
            dt.clean(self.df, "自定义填充", "日期", "NaT")

    def test_workflow(self):
        at = AppTest.from_file(
            str(Path(__file__).with_name("app.py").resolve()), default_timeout=40
        ).run()

        def check():
            self.assertFalse(at.exception, [e.message for e in at.exception])

        def button(label):
            next(b for b in at.button if b.label == label).click().run()
            check()

        check()
        at.selectbox(key="period_widget").select("最近 7 天").run()
        self.assertEqual(at.session_state["period"], 1)
        for i in [2, 3, 4, 5, 6, 1]:
            at.button(key=f"nav{i}").click().run()
            check()
        button("打开个人消费数据")
        button("数据清洗")
        button("应用清洗")
        self.assertEqual(len(at.session_state["frame"]), 300)
        button("撤销上一步")
        self.assertEqual(len(at.session_state["frame"]), 304)
        button("数据预览")
        at.text_input[0].input("餐饮").run()
        button("应用筛选")
        self.assertEqual(
            at.session_state["frame"]["消费类别"].unique().tolist(), ["餐饮"]
        )
        button("恢复原始数据")
        self.assertEqual(len(at.session_state["frame"]), 304)
        button("数据导入")
        button("打开学生成绩数据")
        button("可视化分析")
        for k in TYPES:
            at.selectbox[0].select(k).run()
            check()
            self.assertEqual(len(at.get("plotly_chart")), 1, k)


if __name__ == "__main__":
    unittest.main()
