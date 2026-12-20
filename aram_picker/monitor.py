import threading
import time


class ChampSelectMonitor:
    STATE_IDLE = "IDLE"
    STATE_READY = "READY"
    STATE_PENDING = "PENDING"
    STATE_SWAPPING = "SWAPPING"
    STATE_SWAPPED = "SWAPPED"

    SWAP_COOLDOWN = 5.0
    SWAP_MAX_WAIT = 8.0
    SWAP_MAX_ATTEMPTS = 3
    ACCEPT_MAX_ATTEMPTS = 3
    SWAPPED_DISPLAY_DURATION = 1.0
    FAIL_THRESHOLD = 5

    def __init__(
        self,
        lcu,
        name_mapper,
        clock=time.monotonic,
    ):
        self.lcu = lcu
        self.name_mapper = name_mapper
        self._clock = clock
        self._lock = threading.RLock()
        self._stop_event = threading.Event()
        self._thread = None

        self.in_champ_select = False
        self._game_id = None
        self._phase = None
        self.available_champions = []
        self.countdown = 0
        self.bench_enabled = False
        self._my_champion_id = 0

        self.state = self.STATE_IDLE
        self.pending_target = None
        self._display_target = None
        self.last_swap_time = 0.0
        self._retry_after = 0.0
        self._swap_attempts = 0
        self._swapped_at = 0.0
        self._swap_started_at = 0.0
        self._swap_http_status = None
        self._swap_epoch = 0

        self._fail_count = 0
        self._was_connected = None
        self.auto_accept_enabled = False
        self._accept_epoch = 0
        self._accept_attempts_left = self.ACCEPT_MAX_ATTEMPTS

        self.on_enter = None
        self.on_leave = None
        self.on_state_change = None
        self.on_log = None
        self.on_update = None
        self.on_connection_change = None

    def get_state_snapshot(self):
        with self._lock:
            return {
                "in_champ_select": self.in_champ_select,
                "available_champions": [dict(item) for item in self.available_champions],
                "pending_target": dict(self.pending_target) if self.pending_target else None,
                "display_target": dict(self._display_target) if self._display_target else None,
                "state": self.state,
                "countdown": self.countdown,
                "my_champion_id": self._my_champion_id,
                "my_champion_name": (
                    self.name_mapper.get_name(self._my_champion_id)
                    if self._my_champion_id
                    else ""
                ),
                "bench_enabled": self.bench_enabled,
                "waiting_for_pick": not self._pick_ready(),
                "cooldown_remaining": self.get_cooldown_remaining(),
                "retry_remaining": max(0.0, self._retry_after - self._clock()),
                "is_cooldown_over": self._is_cooldown_over(),
            }

    def start(self):
        if self._thread and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()

    def stop(self):
        self._stop_event.set()
        if self._thread and self._thread is not threading.current_thread():
            self._thread.join(timeout=1)
        self.lcu.reset()

    def set_auto_accept(self, enabled):
        with self._lock:
            if enabled != self.auto_accept_enabled:
                self._accept_epoch += 1
            self.auto_accept_enabled = enabled
            if not enabled:
                self._accept_attempts_left = self.ACCEPT_MAX_ATTEMPTS

    def request_swap(self, index, *, expected_id=None):
        job = None
        with self._lock:
            if (
                self._stop_event.is_set()
                or not self.in_champ_select
                or not self.bench_enabled
            ):
                return False
            if self.state == self.STATE_SWAPPING:
                return False
            if not 0 <= index < len(self.available_champions):
                if expected_id is not None:
                    self._log("替补席已变化，请重新选择")
                return False

            champion = dict(self.available_champions[index])
            # 两次界面刷新之间，替补席顺序可能变了。
            if expected_id is not None and champion["id"] != expected_id:
                self._log("替补席已变化，请重新选择")
                return False
            if champion["id"] == self._my_champion_id:
                return False
            if self.pending_target and self.pending_target["id"] == champion["id"]:
                return self.cancel_pending()
            self._swap_attempts = 0
            self._retry_after = 0.0
            self.pending_target = champion
            self._display_target = champion

            if not self._pick_ready():
                self._set_state(self.STATE_PENDING)
                self._log(f"已登记: {champion['name']}，等待初选完成")
            elif self._is_cooldown_over():
                job = self._prepare_swap_locked()
            else:
                self._set_state(self.STATE_PENDING)
                remaining = self.get_cooldown_remaining()
                self._log(f"冷却中，已登记: {champion['name']} (剩 {remaining:.1f}s)")

        if job:
            self._start_swap_request(*job)
        return True

    def cancel_pending(self):
        with self._lock:
            if not self.pending_target or self.state not in (
                self.STATE_PENDING,
                self.STATE_READY,
            ):
                return False
            name = self.pending_target["name"]
            self._clear_target_locked()
        self._log(f"已取消: {name}")
        return True

    def _loop(self):
        while not self._stop_event.is_set():
            try:
                self._poll_once()
            except Exception as error:
                self._pause_bench()
                self._log(f"监控异常: {error}")
                self._stop_event.wait(1)
            self._stop_event.wait(0.2)

    def _poll_once(self):
        if not self.lcu.connected and not self.lcu.connect():
            self._mark_disconnected()
            self._stop_event.wait(3)
            return

        if self._was_connected is not True:
            self._was_connected = True
            self._log(f"已连接客户端 (端口: {self.lcu.port})")
            if self.on_connection_change:
                self.on_connection_change(True)
            if not self.name_mapper.name_map:
                if self.name_mapper.load(self.lcu):
                    self._log(f"已加载 {len(self.name_mapper.name_map)} 个英雄中文名")
                else:
                    self._log("无法加载英雄中文名，将暂时显示英雄编号")

        session, status = self.lcu.get("/lol-champ-select/v1/session")
        if status == 401:
            self._log("客户端认证已失效，正在重新连接...")
            self.lcu.reset()
            self._mark_disconnected()
            return

        if status == 404:
            self._fail_count = 0
            if self.in_champ_select:
                self._leave_champ_select()
            self._check_ready_check()
            self._stop_event.wait(1)
            return

        if status != 200 or not isinstance(session, dict):
            self._pause_bench()
            self._fail_count += 1
            if self._fail_count >= self.FAIL_THRESHOLD:
                self._log("客户端连接中断，正在重新连接...")
                self.lcu.reset()
                self._mark_disconnected()
            else:
                self._stop_event.wait(1)
            return

        self._fail_count = 0
        self._accept_attempts_left = self.ACCEPT_MAX_ATTEMPTS
        phase = (session.get("timer") or {}).get("phase")
        if not session.get("benchEnabled") or phase == "GAME_STARTING":
            if self.in_champ_select:
                self._leave_champ_select()
            return

        game_id = session.get("gameId")
        if game_id and self._game_id and game_id != self._game_id:
            self._leave_champ_select()
        if not self.in_champ_select:
            self._enter_champ_select()
        if game_id:
            self._game_id = game_id
        self._parse_session(session)
        self._tick()
        if self.on_update:
            self.on_update()

    def _pause_bench(self):
        with self._lock:
            if not self.bench_enabled:
                return
            self.bench_enabled = False
            if self.pending_target:
                self._clear_target_locked()
                self._log("选人信息中断，已停止换人，请在客户端确认当前英雄")
            if self.on_update:
                self.on_update()

    def _mark_disconnected(self):
        self._fail_count = 0
        self._accept_attempts_left = self.ACCEPT_MAX_ATTEMPTS
        previous_state = self._was_connected
        self._was_connected = False
        if previous_state is not False:
            if self.on_connection_change:
                self.on_connection_change(False)
        if self.in_champ_select:
            self._leave_champ_select()

    def _check_ready_check(self):
        with self._lock:
            if not self.auto_accept_enabled or self._stop_event.is_set():
                return
            epoch = self._accept_epoch
        ready, status = self.lcu.get("/lol-matchmaking/v1/ready-check")
        with self._lock:
            # 重新开启自动接受时，忽略上次的查询结果。
            if epoch != self._accept_epoch or self._stop_event.is_set():
                return
            if status == 404:
                self._accept_attempts_left = self.ACCEPT_MAX_ATTEMPTS
                return
            if status != 200 or not isinstance(ready, dict):
                return
            if ready.get("state") != "InProgress":
                self._accept_attempts_left = self.ACCEPT_MAX_ATTEMPTS
                return
            if not self._accept_attempts_left:
                return
            if ready.get("playerResponse") in ("Accepted", "Declined"):
                return
        success, status, _ = self.lcu.post("/lol-matchmaking/v1/ready-check/accept")
        with self._lock:
            if epoch != self._accept_epoch or self._stop_event.is_set():
                return
            if success:
                self._accept_attempts_left = 0
                self._log("已自动接受对局")
                return
            if status == 0 or 500 <= status < 600:
                self._accept_attempts_left -= 1
            else:
                self._accept_attempts_left = 0
            if not self._accept_attempts_left:
                self._log(f"自动接受失败({status})，请在客户端手动确认")

    def _enter_champ_select(self):
        with self._lock:
            self.in_champ_select = True
            self.pending_target = None
            self._display_target = None
            self.last_swap_time = 0.0
            self._retry_after = 0.0
            self._swap_attempts = 0
            self._swapped_at = 0.0
            self._swap_started_at = 0.0
            self._swap_epoch += 1
            self._set_state(self.STATE_READY)
        self._log("进入选人阶段")
        if self.on_enter:
            self.on_enter()

    def _leave_champ_select(self):
        with self._lock:
            self.in_champ_select = False
            self._game_id = None
            self._phase = None
            self.available_champions = []
            self.countdown = 0
            self.bench_enabled = False
            self._my_champion_id = 0
            self.pending_target = None
            self._display_target = None
            self._swap_epoch += 1
            self._retry_after = 0.0
            self._set_state(self.STATE_IDLE)
        self._log("选人阶段结束")
        if self.on_leave:
            self.on_leave()

    def _parse_session(self, session):
        timer = session.get("timer") or {}
        milliseconds = timer.get("adjustedTimeLeftInPhase", 0)
        countdown = max(0, milliseconds if isinstance(milliseconds, int) else 0) // 1000
        local_cell_id = session.get("localPlayerCellId", -1)

        my_champion_id = 0
        for member in session.get("myTeam") or []:
            if member.get("cellId") == local_cell_id:
                my_champion_id = member.get("championId", 0)
                break

        available = []
        for champion in session.get("benchChampions") or []:
            champion_id = champion.get("championId", 0)
            if champion_id:
                available.append(
                    {
                        "id": champion_id,
                        "name": self.name_mapper.get_name(champion_id),
                    }
                )

        with self._lock:
            # 客户端手动换人时，原英雄和目标英雄会互换位置。
            if (
                self._my_champion_id
                and my_champion_id != self._my_champion_id
                and self._on_bench(my_champion_id)
                and any(item["id"] == self._my_champion_id for item in available)
            ):
                self.last_swap_time = self._clock()
                if self.pending_target and self.pending_target["id"] != my_champion_id:
                    self._clear_target_locked()
                    self._log("当前英雄已更换，已取消原来的选择")
            self.countdown = countdown
            self._phase = timer.get("phase")
            self._my_champion_id = my_champion_id
            self.bench_enabled = bool(session.get("benchEnabled", False))
            self.available_champions = available

    def _tick(self):
        job = None
        with self._lock:
            now = self._clock()
            if self.state == self.STATE_SWAPPED:
                if now - self._swapped_at >= self.SWAPPED_DISPLAY_DURATION:
                    self._clear_target_locked()
                return

            if not self.pending_target or self._stop_event.is_set():
                return
            target_id = self.pending_target["id"]
            name = self.pending_target["name"]
            if not self.bench_enabled:
                self._clear_target_locked()
                self._log("替补席已关闭，已取消交换")
            elif self._my_champion_id == target_id:
                self.last_swap_time = now
                self._display_target = self.pending_target
                self.pending_target = None
                self._retry_after = 0.0
                self._swapped_at = now
                self._set_state(self.STATE_SWAPPED)
                self._log(f"已交换: {name}")
            elif self.state == self.STATE_SWAPPING:
                if now - self._swap_started_at >= self.SWAP_MAX_WAIT:
                    current = (
                        self.name_mapper.get_name(self._my_champion_id)
                        if self._my_champion_id else "未知"
                    )
                    bench = "仍在替补席" if self._on_bench(target_id) else "已离开替补席"
                    response = (
                        f"HTTP {self._swap_http_status}"
                        if self._swap_http_status else "未收到响应"
                    )
                    self._clear_target_locked()
                    self._log(f"交换验证超时: {name}{bench}，当前英雄: {current}（{response}）")
            elif self.state == self.STATE_PENDING:
                if not self._on_bench(target_id):
                    self._clear_target_locked()
                    self._log(f"{name} 被队友换走，已取消等待")
                elif self._pick_ready() and self._is_cooldown_over() and now >= self._retry_after:
                    job = self._prepare_swap_locked()

        if job:
            self._start_swap_request(*job)

    def _on_bench(self, champion_id):
        return any(item["id"] == champion_id for item in self.available_champions)

    def _pick_ready(self):
        # BAN_PICK 阶段换人也可能返回 204，但实际未交换。
        return self._phase == "FINALIZATION" and (self._my_champion_id or 0) > 0

    def _prepare_swap_locked(self):
        self._swap_epoch += 1
        self._swap_attempts += 1
        self._retry_after = 0.0
        self._swap_started_at = self._clock()
        self._swap_http_status = None
        self._set_state(self.STATE_SWAPPING)
        return dict(self.pending_target), self._swap_epoch

    def _start_swap_request(self, champion, epoch):
        self._log(f"交换中: {champion['name']}...")
        threading.Thread(
            target=self._execute_swap_http,
            args=(champion, epoch),
            daemon=True,
        ).start()

    def _active_swap(self, epoch):
        return (
            not self._stop_event.is_set()
            and self.in_champ_select
            and self.state == self.STATE_SWAPPING
            and epoch == self._swap_epoch
        )

    def _execute_swap_http(self, champion, epoch):
        target_id = champion["id"]
        with self._lock:
            if not self._active_swap(epoch):
                return
            if (
                not self.bench_enabled
                or not self._pick_ready()
                or not self._on_bench(target_id)
                or self._my_champion_id == target_id
            ):
                self._clear_target_locked()
                self._log("选人状态已变化，已取消交换")
                return

        success, status, body = self.lcu.post(
            f"/lol-champ-select/v1/session/bench/swap/{target_id}"
        )
        with self._lock:
            if not self._active_swap(epoch):
                return
            if success:
                self._swap_http_status = status
                return
            message = ""
            if isinstance(body, dict):
                message = body.get("message") or body.get("error")
            reason = f"交换失败({status}): {message or '未知错误'}"
            transient = status == 0 or 500 <= status < 600
            if transient and self._swap_attempts < self.SWAP_MAX_ATTEMPTS:
                delay = self._swap_attempts
                self._retry_after = self._clock() + delay
                self._set_state(self.STATE_PENDING)
                self._log(f"{reason}，{delay}s 后重试")
            else:
                self._clear_target_locked()
                self._log(f"{reason}，已停止尝试")

    def _clear_target_locked(self):
        self.pending_target = None
        self._display_target = None
        self._retry_after = 0.0
        self._set_state(self.STATE_READY)

    def _set_state(self, new_state):
        if self.state == new_state:
            return
        self.state = new_state
        if self.on_state_change:
            self.on_state_change(new_state)

    def _log(self, message):
        if self.on_log:
            self.on_log(message)

    def _is_cooldown_over(self):
        return not self.last_swap_time or (
            self._clock() - self.last_swap_time >= self.SWAP_COOLDOWN
        )

    def get_cooldown_remaining(self):
        if not self.last_swap_time:
            return 0.0
        return max(0.0, self.SWAP_COOLDOWN - (self._clock() - self.last_swap_time))
