import io
import unittest
from unittest.mock import Mock

from PIL import Image

from aram_picker.lcu import ChampionNameMapper
from aram_picker.monitor import ChampSelectMonitor
from aram_picker.ui import App, ctk
from tests.test_monitor import session


class WindowTests(unittest.TestCase):
    def test_window_interactions(self):
        ctk.set_appearance_mode("dark")
        lcu = Mock(connected=False)
        lcu.post.return_value = (True, 204, {})
        mapper = ChampionNameMapper()
        mapper.name_map = {i: f"测试英雄{i}" for i in range(1, 12)}
        mapper.name_map[11] = "诺克萨斯之手"
        now = 100.0
        monitor = ChampSelectMonitor(lcu, mapper, clock=lambda: now)
        monitor._start_swap_request = monitor._execute_swap_http
        app = App(lcu, monitor)
        self.addCleanup(app._close)
        app.withdraw()
        app.geometry("700x580+20000+20000")
        app.lift = Mock()
        app._icon_loader.request = Mock()

        def render():
            monitor.on_update()
            app._drain_events()
            app.update_idletasks()

        app.auto_accept_switch.toggle()
        self.assertTrue(monitor.auto_accept_enabled)
        app.auto_accept_switch.toggle()
        self.assertFalse(monitor.auto_accept_enabled)
        monitor._enter_champ_select()
        monitor._parse_session(session(range(1, 11), mine=11))
        render()
        self.assertTrue(app.attributes("-topmost"))
        self.assertEqual(app.countdown_label.cget("text"), "20s")
        self.assertEqual(app.my_champ_label.cget("text"), "诺克萨斯之手")
        self.assertTrue(app.my_champ_mark.winfo_ismapped())
        self.assertLessEqual(app.my_champ_label.winfo_reqwidth(), app.my_champ_label.winfo_width())
        self.assertLess(
            app.my_champ_label.winfo_rootx() + app.my_champ_label.winfo_width(),
            app.state_label.winfo_rootx(),
        )
        self.assertGreater(int(app.log_textbox.tag_cget("entry", "lmargin2")), 0)
        self.assertEqual(len(app._champ_rows), 10)
        for card in app._champ_rows:
            frame, name = card["frame"], card["name"]
            avatar = card["avatar"]
            self.assertTrue(frame.winfo_ismapped())
            self.assertGreaterEqual(avatar.winfo_y(), 0)
            self.assertLess(card["number"].winfo_x() + card["number"].winfo_width(), avatar.winfo_x())
            self.assertLess(avatar.winfo_x() + avatar.winfo_width(), card["mark"].winfo_x())
            self.assertIs(card["mark"].cget("image"), app._unchecked)
            self.assertLessEqual(avatar.winfo_y() + avatar.winfo_height(), name.winfo_y())
            self.assertLessEqual(name.winfo_y() + name.winfo_height(), frame.winfo_height())
            self.assertLessEqual(frame.winfo_y() + frame.winfo_height(), app.champ_frame.winfo_height())
            self.assertLessEqual(frame.winfo_x() + frame.winfo_width(), app.champ_frame.winfo_width())

        for i, size in enumerate(((120, 100), (100, 120), (100, 100)), start=1):
            data = io.BytesIO()
            Image.new("RGB", size).save(data, format="PNG")
            app._events.put(("icon", (i, data.getvalue())))
        app._events.put(("icon", (4, b"invalid")))
        render()
        self.assertTrue(all(c["image_visible"] for c in app._champ_rows[:3]))
        self.assertFalse(app._champ_rows[3]["image_visible"])

        monitor._pause_bench()
        render()
        self.assertFalse(any(c["frame"].winfo_ismapped() for c in app._champ_rows))
        self.assertEqual(app.countdown_label.cget("text"), "")
        self.assertIn("暂停", app.state_label.cget("text"))
        monitor._parse_session(session(range(1, 11), mine=11))
        render()
        self.assertTrue(all(c["frame"].winfo_ismapped() for c in app._champ_rows))

        first = app._champ_rows[0]
        monitor._parse_session(session(range(1, 11), mine=11, phase="BAN_PICK"))
        render()
        self.assertIn("初选中", app.status_label.cget("text"))
        first["image"]._label.event_generate("<Button-1>")
        render()
        self.assertIn("已登记: 测试英雄1", app.status_label.cget("text"))
        self.assertTrue(first["selected"])
        self.assertIs(first["mark"].cget("image"), app._checked)
        first["mark"]._label.event_generate("<Button-1>")
        monitor._parse_session(session(range(1, 11), mine=11))
        monitor._tick()
        render()
        self.assertFalse(first["selected"])
        self.assertIs(first["mark"].cget("image"), app._unchecked)
        self.assertIn("就绪", app.state_label.cget("text"))
        lcu.post.assert_not_called()

        monitor.last_swap_time = 99.0
        first["name"]._label.event_generate("<Button-1>")
        render()
        self.assertTrue(first["selected"])
        self.assertIs(first["mark"].cget("image"), app._checked)
        first["image"]._label.event_generate("<Button-1>")
        render()
        self.assertFalse(first["selected"])
        self.assertIsNone(monitor.pending_target)

        monitor.last_swap_time = 0
        monitor._parse_session(session((2, 1)))
        self.assertEqual(first["name"].cget("text"), "测试英雄1")
        first["name"]._label.event_generate("<Button-1>")
        lcu.post.assert_not_called()
        render()
        self.assertEqual(first["name"].cget("text"), "测试英雄2")
        self.assertEqual(sum(c["frame"].winfo_ismapped() for c in app._champ_rows), 2)
        first["image"]._label.event_generate("<Button-1>")
        lcu.post.assert_called_once_with("/lol-champ-select/v1/session/bench/swap/2")
        render()
        self.assertIs(first["mark"].cget("image"), app._checked)
        monitor._parse_session(session((3, 1), mine=2))
        monitor._tick()
        render()
        self.assertIn("已交换", app.state_label.cget("text"))
        self.assertTrue(app.my_champ_mark.winfo_ismapped())
        self.assertEqual(app.my_champ_label.cget("text"), "测试英雄2")
        self.assertIs(first["mark"].cget("image"), app._unchecked)
        now += 2
        monitor._tick()
        render()
        self.assertIn("就绪", app.state_label.cget("text"))
        self.assertTrue(app.my_champ_mark.winfo_ismapped())

        monitor._leave_champ_select()
        render()
        self.assertFalse(app.attributes("-topmost"))
        self.assertFalse(app.my_champ_mark.winfo_ismapped())
        self.assertFalse(any(c["frame"].winfo_ismapped() for c in app._champ_rows))
        app._clear_log()
        self.assertEqual(app.log_textbox.get("1.0", "end-1c"), "")
