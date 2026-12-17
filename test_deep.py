import unittest
from pathlib import Path
from unittest.mock import patch

import pandas as pd
from streamlit.testing.v1 import AppTest

import deep_chat as chat


class ChatTest(unittest.TestCase):
    def test_context(self):
        df = pd.DataFrame({"名称": ["A", "B"], "评分": [1, 5]})
        self.assertIn("3.0", chat.evidence(df, "评分平均值"))
        self.assertNotIn("评分", str(chat.build([], "hello")))
        self.assertEqual(len(chat.build([("a", "b")] * 9, "test")), 14)

    @patch("deep_chat.HTTPSConnection")
    def test_stream(self, client):
        response = client.return_value.getresponse.return_value
        response.status = 200
        response.__iter__.return_value = [
            b'data: {"choices":[{"delta":{"reasoning_content":"hidden"}}]}',
            b'data: {"choices":[{"delta":{"content":"ok"}}]}',
            b"data: [DONE]",
        ]
        key = "sk-" + "x" * 30
        self.assertEqual(list(chat.stream(key, [], True)), ["ok"])
        client.return_value.close.assert_called()
        response.status = 402
        with self.assertRaisesRegex(chat.ChatError, "余额不足"):
            list(chat.stream(key, [], False))

    @patch("deep_chat.admin", return_value=("", ""))
    @patch("deep_chat.stream", return_value=["测试", "回答"])
    def test_app(self, stream, admin):
        at = AppTest.from_file(
            str(Path(__file__).with_name("app.py").resolve()), default_timeout=30
        ).run()
        at.button(key="nav5").click().run()
        at.segmented_control[0].set_value("问答助手").run()
        self.assertFalse(at.exception)
        at.text_input(key="dv_personal").input("dummy").run()
        at.chat_input[0].set_value("你好").run()
        self.assertEqual(at.session_state["hub"]["ds_history"], [("你好", "测试回答")])
        self.assertNotIn("销售额", str(stream.call_args.args[1]))
        at.radio[1].set_value("当前数据").run()
        self.assertFalse(at.session_state["hub"]["ds_history"])
        at.chat_input[0].set_value("销售额平均值").run()
        self.assertIn("销售额", str(stream.call_args.args[1]))
        next(b for b in at.button if b.label == "移除凭据").click().run()
        self.assertFalse(at.exception)
        self.assertFalse(at.session_state["dv_personal"])
