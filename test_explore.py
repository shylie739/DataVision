import unittest
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

import pandas as pd
from openpyxl import Workbook
from streamlit.testing.v1 import AppTest

import explore as ex


class TestCenter(unittest.TestCase):
    def setUp(self):
        self.df = pd.DataFrame(
            {
                "电影": ["A.B", "ABC", "C"],
                "类别": ["科幻", "剧情", "科幻"],
                "评分": [9.2, 9, 9.8],
            }
        )

    def test_query(self):
        self.assertEqual(list(ex.search(self.df, ["a.b", "科幻"])), [0])
        self.assertEqual(
            list(
                ex.search(
                    self.df, ["A", "科幻"], any_word=True, limits={"评分": (9.1, 10)}
                )
            ),
            [0, 2],
        )
        self.assertEqual(list(ex.search(self.df, ["a.b"], exact=True, case=True)), [])
        _, rows = ex.answer(self.df, "评分超过9的电影有多少部？")
        self.assertEqual(list(rows.index), [0, 2])
        self.assertIn("9.5000", ex.answer(rows, "评分平均值")[0])
        self.assertEqual(list(ex.answer(rows, "评分最高的1条")[1].index), [2])
        self.assertIsNone(ex.answer(self.df, "诺兰的电影有多少部")[1])

    def test_files(self):
        for path, ext in [
            ("word/document.xml", ".docx"),
            ("ppt/slides/slide2.xml", ".pptx"),
        ]:
            buffer = BytesIO()
            with ZipFile(buffer, "w") as f:
                f.writestr(
                    path,
                    '<root xmlns:a="urn:a"><a:p><a:t>目标</a:t><a:t>分析</a:t></a:p></root>',
                )
            self.assertEqual(ex.document(buffer, ext).iloc[0, 1], "目标分析")
        self.assertIn(
            "数据", ex.document(BytesIO('{"数据":[1]}'.encode()), ".json").iloc[0, 0]
        )
        self.assertEqual(ex.document(BytesIO(b"\na\nb"), ".txt").iloc[0, 0], "第 2 行")
        w = Workbook()
        for sheet in [w.active, w.create_sheet("表2")]:
            sheet.append(["字段"])
            sheet.append([None])
            sheet.append(["abc"])
        import data as dt

        f = BytesIO()
        w.save(f)
        f.seek(0)
        with __import__("contextlib").closing(dt.workbook(f)) as book:
            self.assertEqual(ex.sheets(book)["来源行号"].tolist(), [3, 3])

    def test_hub(self):
        at = AppTest.from_file(
            str(Path(__file__).with_name("app.py").resolve()), default_timeout=30
        ).run()
        at.button(key="nav5").click().run()
        at.toggle[0].set_value(True).run()
        self.assertFalse(at.exception)
        at.segmented_control[0].set_value("全局检索").run()
        at.text_input[0].input("华东")
        next(b for b in at.button if b.label == "开始检索").click().run()
        self.assertFalse(at.exception)
        self.assertGreater(len(at.session_state["hub"]["hit"][0]), 0)
        at.segmented_control[0].set_value("问答助手").run()
        at.radio[0].set_value("免费问答").run()
        at.chat_input[0].set_value("销售额最高的10条").run()
        self.assertFalse(at.exception)
        self.assertEqual(len(at.session_state["hub"]["context"]), 10)
        at.chat_input[0].set_value("销售额平均值").run()
        self.assertEqual(at.session_state["hub"]["turns"][-1][3], 10)
        at.selectbox(key="period_widget").select("最近 7 天").run()
        self.assertEqual(at.session_state["hub"]["turns"], [])
