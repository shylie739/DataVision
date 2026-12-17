import unittest
from unittest.mock import patch

import pandas as pd

import deep_chat
import library


class State(dict):
    __getattr__ = dict.__getitem__
    __setattr__ = dict.__setitem__


class LibraryTest(unittest.TestCase):
    def setUp(self):
        self.left = pd.DataFrame({"编号": ["a", "b"], "销量": [2, 4]})
        self.right = pd.DataFrame({"编号": ["a", "c"], "销量": [3, 4]})
        self.group = {"甲.csv": self.left, "乙.csv": self.right}

    def test_join(self):
        diff = library.combine(self.group, "文件对比", "编号")
        self.assertEqual(
            diff["匹配状态"].tolist(), ["共有字段不同", "仅左表", "仅右表"]
        )
        self.assertEqual(len(library.combine(self.group, "横向关联", "编号")), 3)
        self.assertEqual(library.stack(self.group)["来源文件"].nunique(), 2)
        repeated = pd.concat([self.left] * 2)
        with self.assertRaises(ValueError):
            library.combine({"a": repeated, "b": repeated}, "横向关联", "编号")

    def test_switch(self):
        state = State(version=1, sample=True)
        with (
            patch.object(library, "S", state),
            patch.object(library.transfer, "discard"),
        ):
            library.add([("a", self.left), ("a", self.right)])
            state.frame = state.frame.head(1)
            state.log = ["筛选"]
            library.sync()
            library.activate("a (2)")
            self.assertEqual(len(state.frame), 2)
            library.activate("a")
            self.assertEqual(state.log, ["筛选"])
            self.assertEqual(len(state.frame), 1)
            library.remove("a", None)
            self.assertEqual(state.name, "a (2)")
            self.assertNotIn("a", library.frames())

    def test_evidence(self):
        result = deep_chat.multi_evidence(self.group, "销量平均值")
        self.assertIn("甲.csv", result)
        self.assertIn("乙.csv", result)
        self.assertNotIn(
            "乙.csv", deep_chat.multi_evidence({"甲.csv": self.left}, "销量")
        )
