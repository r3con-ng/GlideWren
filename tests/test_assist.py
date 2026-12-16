import unittest
from unittest.mock import Mock, patch
from glidewren.assist import execute, walk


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

    def test_kate_find_menu_only(self):
        from types import SimpleNamespace
        api = SimpleNamespace(Role=SimpleNamespace(BUTTON=1, MENU_ITEM=2, TEXT=3, PASSWORD_TEXT=4, DOCUMENT_WEB=5, DOCUMENT_TEXT=6, TABLE=7), StateType=SimpleNamespace(SHOWING=1, VISIBLE=2, ENABLED=3))
        node = Mock()
        node.get_role.return_value = 2
        node.get_name.return_value = "Find…"
        node.get_n_actions.return_value = 1
        node.get_child_count.return_value = 0
        node.get_action_name.return_value = "Press"
        node.get_state_set.return_value.contains.return_value = True
        with patch("glidewren.assist.time.monotonic", return_value=1):
            self.assertEqual(len(list(walk(api, node, [0], [5], 2, "kate"))), 1)
            self.assertEqual(list(walk(api, node, [0], [5], 2, "kwrite")), [])
            node.get_name.return_value = "Save As"
            self.assertEqual(list(walk(api, node, [0], [5], 2, "kate")), [])

    def test_collapsed_kate_find_menu_only(self):
        from types import SimpleNamespace
        api = SimpleNamespace(Role=SimpleNamespace(BUTTON=1, MENU_ITEM=2, TEXT=3, PASSWORD_TEXT=4, DOCUMENT_WEB=5, DOCUMENT_TEXT=6, TABLE=7), StateType=SimpleNamespace(SHOWING=1, VISIBLE=2, ENABLED=3))
        node = Mock()
        node.get_role.return_value = 2
        node.get_name.return_value = "Find…"
        node.get_n_actions.return_value = 1
        node.get_child_count.return_value = 0
        node.get_action_name.return_value = "Press"
        node.get_state_set.return_value.contains.side_effect = lambda s: s == 3
        with patch("glidewren.assist.time.monotonic", return_value=1):
            self.assertEqual(len(list(walk(api, node, [0], [5], 2, "kate"))), 1)
            self.assertFalse(list(walk(api, node, [0], [5], 2, "kwrite")))
            node.get_name.return_value = "Save As"
            self.assertFalse(list(walk(api, node, [0], [5], 2, "kate")))

    def test_readiness_fails_closed_when_dbus_missing(self):
        from glidewren.assist import readiness
        import sys
        with patch.dict(sys.modules, {"dbus": None}):
            result = readiness()
        self.assertFalse(result["ready"])
        self.assertIn("AT-SPI", result["reason"])

    def test_kate_nested_edit_menu_discovery(self):
        from types import SimpleNamespace
        roles = SimpleNamespace(BUTTON=1, MENU_ITEM=2, TEXT=3, PASSWORD_TEXT=4,
                                DOCUMENT_WEB=5, DOCUMENT_TEXT=6, TABLE=7)
        api = SimpleNamespace(Role=roles, StateType=SimpleNamespace(SHOWING=1, VISIBLE=2, ENABLED=3))
        parent = Mock()
        parent.get_role.return_value = 2
        parent.get_name.return_value = "Edit"
        parent.get_child_count.return_value = 1
        leaf = Mock()
        leaf.get_role.return_value = 2
        leaf.get_name.return_value = "Find…"
        leaf.get_child_count.return_value = 0
        leaf.get_n_actions.return_value = 1
        leaf.get_action_name.return_value = "Press"
        leaf.get_state_set.return_value.contains.return_value = True
        parent.get_child_at_index.return_value = leaf
        with patch("glidewren.assist.time.monotonic", return_value=1):
            found = list(walk(api, parent, [0], [10], 2, "kate"))
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0][0], "find")
        self.assertEqual(found[0][1], [0, 0])


    def test_malformed_approval_rejected_before_discovery(self):
        bad = [
            None, [], {}, {**self.target, "pid": True},
            {**self.target, "path": [-1]},
            {**self.target, "path": ["0"]},
            {**self.target, "number": 99},
            {**self.target, "start": "not-a-start-time"},
            {**self.target, "title": ""},
            {**self.target, "extra": "unexpected"},
        ]
        with patch("glidewren.assist.discover") as discover:
            for item in bad:
                with self.subTest(item=item), self.assertRaises(RuntimeError):
                    execute(None, item)
            discover.assert_not_called()
        self.node.do_action.assert_not_called()
