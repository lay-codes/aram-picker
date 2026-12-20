import threading
import unittest
from unittest.mock import Mock

from aram_picker.lcu import ChampionNameMapper
from aram_picker.monitor import ChampSelectMonitor


def session(ids=(1, 2), mine=3, enabled=True, phase="FINALIZATION"):
    return {
        "localPlayerCellId": 0,
        "myTeam": [{"cellId": 0, "championId": mine}],
        "benchEnabled": enabled,
        "benchChampions": [{"championId": i} for i in ids],
        "timer": {"phase": phase, "adjustedTimeLeftInPhase": 20500},
    }


class MonitorTests(unittest.TestCase):
    def setUp(self):
        self.now = 100.0
        self.lcu = Mock(connected=True, port=12345)
        self.lcu.post.return_value = (True, 204, {})
        names = ChampionNameMapper()
        names.name_map = {1: "A", 2: "B", 3: "C"}
        self.m = ChampSelectMonitor(self.lcu, names, clock=lambda: self.now)
        self.m._start_swap_request = self.m._execute_swap_http
        self.poll()

    def poll(self, **kwargs):
        self.lcu.get.return_value = (session(**kwargs), 200)
        self.m._poll_once()

    def test_bench_visible_during_initial_pick_waits_for_finalization(self):
        self.poll(ids=(420, 142, 127), mine=1, phase="BAN_PICK")
        self.assertTrue(self.m.request_swap(1, expected_id=142))
        self.lcu.post.assert_not_called()
        self.now += 10
        self.poll(ids=(142, 420, 127), mine=1, phase="BAN_PICK")
        self.assertEqual(self.m.state, self.m.STATE_PENDING)
        self.lcu.post.assert_not_called()
        self.poll(ids=(142, 420, 127), mine=1)
        self.assertEqual(self.m.state, self.m.STATE_SWAPPING)
        self.poll(ids=(1, 420, 127), mine=142)
        self.assertEqual(self.m.state, self.m.STATE_SWAPPED)
        self.lcu.post.assert_called_once_with("/lol-champ-select/v1/session/bench/swap/142")

    def test_missing_current_champion_defers_swap(self):
        self.poll(ids=(805,), mine=0, phase="BAN_PICK")
        self.m.request_swap(0)
        self.poll(ids=(805,), mine=0)
        self.lcu.post.assert_not_called()
        self.poll(ids=(805,), mine=112)
        self.lcu.post.assert_called_once_with("/lol-champ-select/v1/session/bench/swap/805")

    def test_initial_pick_can_be_changed_or_cancelled(self):
        self.poll(phase="BAN_PICK")
        self.m.request_swap(0)
        self.m.request_swap(1)
        self.assertEqual(self.m.pending_target["id"], 2)
        self.assertTrue(self.m.request_swap(1))
        self.poll()
        self.lcu.post.assert_not_called()

    def test_initial_choice_lost_before_finalization(self):
        self.poll(phase="BAN_PICK")
        self.m.request_swap(0)
        self.poll(ids=(2,))
        self.poll()
        self.assertIsNone(self.m.pending_target)
        self.lcu.post.assert_not_called()

    def test_game_starting_drops_pending_choice(self):
        self.m.last_swap_time = self.now
        self.m.request_swap(0)
        self.now += 6
        self.poll(phase="GAME_STARTING")
        self.assertFalse(self.m.request_swap(1))
        self.assertIsNone(self.m.pending_target)
        self.lcu.post.assert_not_called()

    def test_pick_must_be_ready_when_worker_runs(self):
        job = Mock()
        self.m._start_swap_request = job
        self.m.request_swap(0)
        self.poll(phase="BAN_PICK")
        self.m._execute_swap_http(*job.call_args.args)
        self.lcu.post.assert_not_called()

    def test_finalization_does_not_skip_cooldown(self):
        self.poll(phase="BAN_PICK")
        self.m.last_swap_time = self.now
        self.m.request_swap(0)
        self.now += 2
        self.poll()
        self.lcu.post.assert_not_called()
        self.now += 3
        self.poll()
        self.lcu.post.assert_called_once_with("/lol-champ-select/v1/session/bench/swap/1")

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

    def test_manual_bench_swap_starts_cooldown(self):
        self.poll(ids=(3, 2), mine=1)
        self.assertEqual(self.m.get_cooldown_remaining(), 5)
        self.m.request_swap(1)
        self.lcu.post.assert_not_called()
        self.now += 5
        self.poll(ids=(3, 2), mine=1)
        self.lcu.post.assert_called_once_with("/lol-champ-select/v1/session/bench/swap/2")

    def test_manual_swap_cancels_previous_choice(self):
        self.m.last_swap_time = self.now
        self.m.request_swap(0)
        self.now += 5
        self.poll(ids=(1, 3), mine=2)
        self.assertIsNone(self.m.pending_target)
        self.lcu.post.assert_not_called()

    def test_new_game_discards_pending_even_if_no_leave_was_seen(self):
        self.lcu.get.return_value = (dict(session(), gameId=901), 200)
        self.m._poll_once()
        self.m.last_swap_time = self.now
        self.m.request_swap(0)
        self.now += 6
        self.lcu.get.return_value = (dict(session(), gameId=902), 200)
        self.m._poll_once()
        self.assertIsNone(self.m.pending_target)
        self.lcu.post.assert_not_called()

    def test_failed_poll_blocks_clicks_until_bench_refreshes(self):
        self.m._stop_event.wait = Mock()
        self.m.set_auto_accept(True)
        for status in (0, 500, 200):
            self.lcu.get.return_value = (None, status)
            self.m._poll_once()
            self.assertFalse(self.m.request_swap(0))
            self.assertEqual(self.lcu.get.call_args.args[0], "/lol-champ-select/v1/session")
        self.lcu.post.assert_not_called()
        self.poll()
        self.assertTrue(self.m.request_swap(0))

    def test_pending_choice_does_not_resume_after_connection_error(self):
        self.m.last_swap_time = self.now
        self.m.request_swap(0)
        self.m._stop_event.wait = Mock()
        self.lcu.get.return_value = (None, 0)
        self.m._poll_once()
        self.now += 6
        self.poll()
        self.assertIsNone(self.m.pending_target)
        self.lcu.post.assert_not_called()

    def test_removed_card_prompts_reselection(self):
        self.m.on_log = Mock()
        self.poll(ids=(1,))
        self.assertFalse(self.m.request_swap(1, expected_id=2))
        self.m.on_log.assert_called_once_with("替补席已变化，请重新选择")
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
        messages = []
        self.m.on_log = messages.append
        self.m.request_swap(0)
        for _ in range(12):
            self.now += 1
            self.poll()
        self.assertEqual(self.m.state, self.m.STATE_READY)
        self.assertEqual(self.lcu.post.call_count, 1)
        self.assertIn("HTTP 204", messages[-1])
        self.assertIn("仍在替补席", messages[-1])
        self.assertIn("当前英雄: C", messages[-1])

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
        del self.m._start_swap_request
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

    def test_new_ready_check_after_non_bench_game(self):
        self.m._stop_event.wait = Mock()
        self.m.set_auto_accept(True)
        for _ in range(2):
            self.lcu.get.side_effect = [
                (None, 404),
                ({"state": "InProgress", "playerResponse": "None"}, 200),
                (session(enabled=False), 200),
            ]
            self.m._poll_once()
            self.m._poll_once()
        self.assertEqual(self.lcu.post.call_count, 2)

    def test_manual_response_stops_ready_check_retry(self):
        self.m._leave_champ_select()
        self.m.set_auto_accept(True)
        self.lcu.post.return_value = (False, 503, {})
        for response in ("None", "Declined"):
            self.lcu.get.return_value = ({"state": "InProgress", "playerResponse": response}, 200)
            self.m._check_ready_check()
        self.lcu.post.assert_called_once_with("/lol-matchmaking/v1/ready-check/accept")

    def test_ready_check_failure_limit_and_reset(self):
        self.m._leave_champ_select()
        self.m.set_auto_accept(True)
        for status, limit in ((400, 1), (503, 3), (0, 3)):
            self.lcu.post.reset_mock()
            self.lcu.post.return_value = (False, status, {})
            self.lcu.get.return_value = ({"state": "InProgress", "playerResponse": "None"}, 200)
            for _ in range(10):
                self.m._check_ready_check()
                self.now += 1.2
            self.assertEqual(self.lcu.post.call_count, limit)
            self.lcu.get.return_value = (None, 404)
            self.m._check_ready_check()
