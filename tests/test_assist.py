import unittest
from unittest.mock import Mock, patch
from glidewren.assist import execute


class ControlTest(unittest.TestCase):
    def setUp(self):
        self.target = {
            "app": "kate",
            "action": "find",
            "pid": 1,
            "start": "42",
            "path": [0, 2],
            "number": 0,
            "title": "Sample",
        }
        self.node = Mock()

    def attempt(self, choices):
        with (
            patch("glidewren.assist.discover", return_value=choices),
            patch("glidewren.assist.birth", return_value="42"),
            patch("glidewren.assist.visible", return_value=True),
        ):
            return execute(None, self.target)

    def test_one_explicit_press(self):
        self.attempt([(self.target, self.node)])
        self.node.do_action.assert_called_once_with(0)

    def test_ambiguous_or_stale(self):
        item = (self.target, self.node)
        for entries in (
            [],
            [item, item],
            [({**self.target, "start": "41"}, self.node)],
        ):
            with self.assertRaises(RuntimeError):
                self.attempt(entries)
        self.node.do_action.assert_not_called()

    def test_unsupported(self):
        self.target["action"] = "send"
        with self.assertRaises(RuntimeError):
            self.attempt([(self.target, self.node)])
        self.node.do_action.assert_not_called()

    def test_changed_process_identity_rejected(self):
        with (
            patch("glidewren.assist.discover", return_value=[(self.target, self.node)]),
            patch("glidewren.assist.birth", return_value="different"),
            patch("glidewren.assist.visible", return_value=True),
        ):
            with self.assertRaises(RuntimeError):
                execute(None, self.target)
        self.node.do_action.assert_not_called()

    def test_hidden_control_rejected(self):
        with (
            patch("glidewren.assist.discover", return_value=[(self.target, self.node)]),
            patch("glidewren.assist.birth", return_value="42"),
            patch("glidewren.assist.visible", return_value=False),
        ):
            with self.assertRaises(RuntimeError):
                execute(None, self.target)
        self.node.do_action.assert_not_called()
