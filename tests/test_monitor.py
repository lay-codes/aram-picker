import threading
import unittest
from unittest.mock import Mock

from aram_picker.lcu import ChampionNameMapper
from aram_picker.monitor import ChampSelectMonitor


def session(ids=(1, 2), mine=3, enabled=True):
    return {
        "localPlayerCellId": 0,
        "myTeam": [{"cellId": 0, "championId": mine}],
        "benchEnabled": enabled,
        "benchChampions": [{"championId": i} for i in ids],
        "timer": {"adjustedTimeLeftInPhase": 20500},
    }


class MonitorTests(unittest.TestCase):
    def setUp(self):
        self.now = 100.0
        self.lcu = Mock(connected=True, port=12345)
        self.lcu.post.return_value = (True, 204, {})
        names = ChampionNameMapper()
        names.name_map = {1: "A", 2: "B", 3: "C"}
        self.m = ChampSelectMonitor(self.lcu, names, clock=lambda: self.now)
        # 在测试线程按确定顺序完成请求，不访问真实客户端。
        self.m._start_swap_request = self.m._execute_swap_http
        self.poll()

    def poll(self, **kwargs):
        self.lcu.get.return_value = (session(**kwargs), 200)
        self.m._poll_once()

    def test_old_card_does_not_swap_or_cancel_a_different_target(self):
        self.poll(ids=(2, 1))
        self.assertFalse(self.m.request_swap(0, expected_id=1))
        self.lcu.post.assert_not_called()
        self.m.last_swap_time = self.now
        self.m.request_swap(0, expected_id=2)
        self.assertFalse(self.m.request_swap(0, expected_id=1))
        self.assertEqual(self.m.pending_target["id"], 2)

    def test_success_then_cooldown_uses_id_after_reorder(self):
        self.assertTrue(self.m.request_swap(0, expected_id=1))
        self.assertFalse(self.m.request_swap(1, expected_id=2))
        self.poll(ids=(3, 2), mine=1)
        self.assertEqual(self.m.state, self.m.STATE_SWAPPED)
        self.assertEqual(self.m.get_cooldown_remaining(), 5)
        self.m.request_swap(1, expected_id=2)
        self.now += 4.9
        self.poll(ids=(2, 3), mine=1)
        self.assertEqual(self.lcu.post.call_count, 1)
        self.now += 0.2
        self.poll(ids=(2, 3), mine=1)
        self.lcu.post.assert_called_with("/lol-champ-select/v1/session/bench/swap/2")

    def test_teammate_takes_target(self):
        self.m.last_swap_time = self.now
        self.m.request_swap(0)
        self.poll(ids=(2,))
        self.now += 6
        self.poll()
        self.assertIsNone(self.m.pending_target)
        self.lcu.post.assert_not_called()

    def test_disable_bench_clears_pending_and_leaves(self):
        self.m.last_swap_time = self.now
        self.m.request_swap(0)
        self.now += 6
        self.poll(enabled=False)
        self.assertFalse(self.m.in_champ_select)
        self.assertIsNone(self.m.pending_target)
        self.poll()
        self.lcu.post.assert_not_called()

    def test_already_holding_target(self):
        self.m.last_swap_time = self.now
        self.m.request_swap(0)
        self.now += 6
        self.poll(ids=(2, 3), mine=1)
        self.assertEqual(self.m.state, self.m.STATE_SWAPPED)
        self.lcu.post.assert_not_called()

    def test_permanent_error_stops_immediately(self):
        self.lcu.post.return_value = (False, 400, {"message": "invalid"})
        self.m.request_swap(0)
        for _ in range(25):
            self.now += 0.6
            self.poll()
        self.assertEqual(self.lcu.post.call_count, 1)
        self.assertEqual(self.m.state, self.m.STATE_READY)

    def test_transient_errors_have_backoff_and_limit(self):
        self.lcu.post.side_effect = [(False, status, {}) for status in (0, 503, 500)]
        self.m.request_swap(0)
        for elapsed, count in [(0.9, 1), (1, 2), (2.9, 2), (3, 3), (20, 3)]:
            self.now = 100 + elapsed
            self.poll()
            self.assertEqual(self.lcu.post.call_count, count)
        self.assertIsNone(self.m.pending_target)

    def test_success_without_confirmation_is_not_reposted(self):
        self.m.request_swap(0)
        for _ in range(12):
            self.now += 1
            self.poll()
        self.assertEqual(self.m.state, self.m.STATE_READY)
        self.assertEqual(self.lcu.post.call_count, 1)

    def test_worker_from_previous_session_cannot_post(self):
        job = Mock()
        self.m._start_swap_request = job
        self.m.request_swap(0)
        self.poll(enabled=False)
        self.poll()
        self.m.request_swap(1)
        self.m._execute_swap_http(*job.call_args_list[0].args)
        self.lcu.post.assert_not_called()
        self.assertEqual(self.m.pending_target["id"], 2)

    def test_late_failure_cannot_change_new_session(self):
        started = threading.Event()
        release = threading.Event()
        workers = []

        def delayed_post(_):
            workers.append(threading.current_thread())
            started.set()
            release.wait(3)
            return False, 503, {}

        self.lcu.post.side_effect = delayed_post
        del self.m._start_swap_request  # 使用实际的后台交换线程
        self.m.request_swap(0)
        try:
            self.assertTrue(started.wait(2))
            self.poll(enabled=False)
            self.poll()
            self.m.last_swap_time = self.now
            self.m.request_swap(1)
        finally:
            release.set()
            for worker in workers:
                worker.join(2)
                self.assertFalse(worker.is_alive())
        self.assertEqual(self.m.pending_target["id"], 2)
        self.assertEqual(self.m.get_state_snapshot()["retry_remaining"], 0)

    def test_disable_during_ready_check(self):
        def disable(_):
            self.m.set_auto_accept(False)
            return {"state": "InProgress"}, 200

        self.m._leave_champ_select()
        self.m.set_auto_accept(True)
        self.lcu.get.side_effect = disable
        self.m._check_ready_check()
        self.lcu.post.assert_not_called()

    def test_ready_check_only_once_and_respects_manual_response(self):
        self.m._leave_champ_select()
        self.m.set_auto_accept(True)
        for response in ("Declined", "Accepted", "None", "None"):
            self.lcu.get.return_value = ({"state": "InProgress", "playerResponse": response}, 200)
            self.m._check_ready_check()
            if response != "None":
                self.lcu.post.assert_not_called()
        self.lcu.post.assert_called_once_with("/lol-matchmaking/v1/ready-check/accept")
