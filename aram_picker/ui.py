import queue
import sys
import time
import tkinter as tk
from pathlib import Path
import customtkinter as ctk
from .icons import (
    AVATAR_SIZE,
    COOLDOWN_BRIGHTNESS,
    MY_AVATAR_SIZE,
    IconLoader,
    load_icon,
    prepare_avatar,
    selection_badge,
)
from .lcu import ChampionNameMapper, LCUConnector
from .monitor import ChampSelectMonitor

CARD_BG = "#1E2029"
CARD_BG_HOVER = "#262A38"
CARD_BG_SELECTED = "#2A2D3E"
CARD_BG_HOVER_SELECTED = "#3A3D4E"
PLACEHOLDER_BG = "#2B2B2B"


class App(ctk.CTk):
    LOG_COLORS = {
        "success": "#4ECDC4",
        "error": "#FF6B6B",
        "warning": "#FFD93D",
        "info": "#CCCCCC",
    }

    def __init__(self, lcu, monitor):
        super().__init__()
        self.lcu = lcu
        self.monitor = monitor
        self._in_champ_select = False
        self._last_signature = None
        self._events = queue.SimpleQueue()
        self._closing = False
        self._icon_images = {}
        self._my_icon_images = {}
        self._icon_pending = set()
        self._icon_failed = set()
        self._icon_loader = IconLoader(
            lcu,
            lambda champion_id, data: self._events.put(("icon", (champion_id, data))),
        )

        self.title("大乱斗换人助手-PJlay")
        self.geometry("700x580")
        self.resizable(False, False)
        self.attributes("-topmost", False)
        self.grid_columnconfigure(0, weight=45, uniform="panels")
        self.grid_columnconfigure(1, weight=55, uniform="panels")
        self.grid_rowconfigure(1, weight=1)
        self.protocol("WM_DELETE_WINDOW", self._close)

        self._unchecked = ctk.CTkImage(selection_badge(), size=(18, 18))
        self._checked = ctk.CTkImage(selection_badge("#FFD93D"), size=(18, 18))
        self._confirmed = ctk.CTkImage(selection_badge("#4ECDC4"), size=(16, 16))
        self._set_icon()
        self._build_status_bar()
        self._build_left_panel()
        self._build_right_panel()
        self._connect_monitor_events()
        self.after(100, self._drain_events)

    def _set_icon(self):
        bundle_dir = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))
        icon_path = bundle_dir / "lol.ico"
        try:
            self.iconbitmap(str(icon_path))
        except tk.TclError:
            pass

    def _connect_monitor_events(self):
        self.monitor.on_enter = lambda: self._events.put(("enter", None))
        self.monitor.on_leave = lambda: self._events.put(("leave", None))
        self.monitor.on_state_change = lambda _: self._events.put(("update", None))
        self.monitor.on_log = lambda message: self._events.put(("log", message))
        self.monitor.on_update = lambda: self._events.put(("update", None))
        self.monitor.on_connection_change = lambda connected: self._events.put(
            ("connection", connected)
        )

    def _drain_events(self):
        if self._closing:
            return

        refresh_requested = False
        while True:
            try:
                event, value = self._events.get_nowait()
            except queue.Empty:
                break

            if event == "enter":
                self._show_champ_select()
            elif event == "leave":
                self._leave_champ_select()
            elif event == "log":
                self._append_log(str(value))
            elif event == "connection":
                self._update_connection_status(bool(value))
            elif event == "icon":
                champion_id, data = value
                if self._install_icon(champion_id, data):
                    refresh_requested = True
            elif event == "update":
                refresh_requested = True

        if refresh_requested:
            self._refresh_ui()
        self.after(100, self._drain_events)

    def _build_status_bar(self):
        status_frame = ctk.CTkFrame(self, height=52, corner_radius=8)
        status_frame.grid(
            row=0, column=0, columnspan=2, sticky="ew", padx=10, pady=(10, 5)
        )
        status_frame.grid_columnconfigure(0, weight=1)

        self.status_label = ctk.CTkLabel(
            status_frame,
            text="正在连接客户端...",
            font=ctk.CTkFont(size=16, weight="bold"),
        )
        self.status_label.grid(row=0, column=0, sticky="w", padx=12, pady=10)

        self.auto_accept_switch = ctk.CTkCheckBox(
            status_frame,
            text="自动接受对局",
            checkbox_width=18, checkbox_height=18, border_width=2, corner_radius=5,
            fg_color="#4ECDC4", hover_color="#64DECF", checkmark_color="#141922",
            border_color="#8992A6",
            font=ctk.CTkFont(size=13),
            command=self._toggle_auto_accept,
        )
        self.auto_accept_switch.grid(row=0, column=1, sticky="e", padx=(0, 8), pady=10)

        self.countdown_label = ctk.CTkLabel(
            status_frame,
            text="",
            width=54,
            anchor="e",
            font=ctk.CTkFont(size=24, weight="bold"),
            text_color="#FF6B6B",
        )
        self.countdown_label.grid(row=0, column=2, sticky="e", padx=12, pady=10)

    def _build_left_panel(self):
        left_frame = ctk.CTkFrame(self, corner_radius=8)
        left_frame.grid(row=1, column=0, sticky="nsew", padx=(10, 5), pady=5)
        left_frame.grid_columnconfigure(0, weight=1)
        left_frame.grid_rowconfigure(2, weight=1)

        info_frame = ctk.CTkFrame(left_frame, fg_color="transparent")
        info_frame.grid(row=0, column=0, sticky="ew", padx=12, pady=(8, 4))
        info_frame.grid_columnconfigure(1, weight=1)

        self.my_avatar_box = ctk.CTkFrame(
            info_frame,
            width=MY_AVATAR_SIZE,
            height=MY_AVATAR_SIZE,
            corner_radius=5,
            fg_color=PLACEHOLDER_BG,
        )
        self.my_avatar_box.grid(row=0, column=0, rowspan=2, padx=(0, 8))
        self.my_avatar_box.grid_propagate(False)

        self.my_champ_glyph = ctk.CTkLabel(
            self.my_avatar_box,
            text="-",
            width=MY_AVATAR_SIZE,
            height=MY_AVATAR_SIZE,
            font=ctk.CTkFont(size=11, weight="bold"),
            text_color="#888888",
        )
        self.my_champ_glyph.place(relx=0.5, rely=0.5, anchor="center")

        self.my_champ_icon = ctk.CTkLabel(
            self.my_avatar_box, text="", width=MY_AVATAR_SIZE, height=MY_AVATAR_SIZE
        )
        self._my_icon_visible = False

        caption = ctk.CTkFrame(info_frame, fg_color="transparent")
        caption.grid(row=0, column=1, sticky="w")
        ctk.CTkLabel(
            caption, text="当前英雄", height=16, text_color="#A7ADBA",
            font=ctk.CTkFont(size=12),
        ).grid(row=0, column=0)
        self.my_champ_label = ctk.CTkLabel(
            info_frame,
            text="-",
            height=22,
            font=ctk.CTkFont(size=15, weight="bold"),
            anchor="w",
            text_color="#F0F2F6",
        )
        self.my_champ_label.grid(row=1, column=1, sticky="ew")
        self.my_champ_mark = ctk.CTkLabel(
            caption, text="", image=self._confirmed, width=16, height=16
        )
        self.my_champ_mark.grid(row=0, column=1, padx=(6, 0))
        self.my_champ_mark.grid_remove()

        self.state_label = ctk.CTkLabel(
            info_frame,
            text="等待", width=86, height=26, corner_radius=7,
            font=ctk.CTkFont(size=13, weight="bold"),
            text_color="#BBC2CF", fg_color="#353943",
        )
        self.state_label.grid(row=0, column=2, rowspan=2, sticky="e", padx=(8, 0))

        separator = ctk.CTkFrame(left_frame, height=2, fg_color="#333333")
        separator.grid(row=1, column=0, sticky="ew", padx=8, pady=2)

        self.champ_frame = ctk.CTkFrame(left_frame, corner_radius=4)
        self.champ_frame.grid(row=2, column=0, sticky="nsew", padx=6, pady=(2, 4))
        self.champ_frame.grid_columnconfigure(0, weight=1, uniform="champ")
        self.champ_frame.grid_columnconfigure(1, weight=1, uniform="champ")
        for row in range(5):
            self.champ_frame.grid_rowconfigure(row, weight=1, uniform="bench")
        self._champ_rows = []

    def _build_right_panel(self):
        log_frame = ctk.CTkFrame(self, corner_radius=8)
        log_frame.grid(row=1, column=1, sticky="nsew", padx=(5, 10), pady=5)
        log_frame.grid_columnconfigure(0, weight=1)
        log_frame.grid_rowconfigure(1, weight=1)

        title = ctk.CTkLabel(
            log_frame,
            text="日志",
            font=ctk.CTkFont(size=14, weight="bold"),
            text_color="#888888",
            anchor="w",
        )
        title.grid(row=0, column=0, sticky="w", padx=12, pady=(8, 4))

        self.log_textbox = ctk.CTkTextbox(
            log_frame,
            font=ctk.CTkFont(size=13),
            state="disabled",
            wrap="char",
            border_spacing=8,
            spacing1=3, spacing2=2, spacing3=3,
            text_color="#CCCCCC",
        )
        self.log_textbox.grid(row=1, column=0, sticky="nsew", padx=8, pady=(0, 8))
        for tag, color in self.LOG_COLORS.items():
            self.log_textbox.tag_config(tag, foreground=color)
        self.log_textbox.tag_config("time", foreground="#929CAB")
        self.log_textbox.bind("<Configure>", self._layout_log)
        self.log_textbox.bind("<Button-3>", self._show_log_menu)

    def _layout_log(self, event):
        font = event.widget.cget("font")
        indent = int(self.tk.call("font", "measure", font, "00:00:00   "))
        self.log_textbox.tag_config("entry", lmargin2=indent, tabs=(indent,))

    def _show_log_menu(self, event):
        menu = tk.Menu(self, tearoff=0)
        menu.add_command(label="清空日志", command=self._clear_log)
        try:
            menu.tk_popup(event.x_root, event.y_root)
        finally:
            menu.grab_release()

    def _clear_log(self):
        self.log_textbox.configure(state="normal")
        self.log_textbox.delete("1.0", "end")
        self.log_textbox.configure(state="disabled")

    def _toggle_auto_accept(self):
        enabled = self.auto_accept_switch.get() == 1
        self.monitor.set_auto_accept(enabled)
        self._append_log("已开启自动接受" if enabled else "已关闭自动接受")

    def _update_connection_status(self, connected):
        if self._in_champ_select:
            return
        if connected:
            self.status_label.configure(
                text="已连接客户端，等待进入大乱斗选人...", text_color="#4ECDC4"
            )
        else:
            self.status_label.configure(
                text="客户端未连接，等待重连...", text_color="#FF6B6B"
            )

    def _show_champ_select(self):
        self._in_champ_select = True
        self.deiconify()
        self.attributes("-topmost", True)
        self.lift()
        self.title("大乱斗换人助手 - 选人中")

    def _leave_champ_select(self):
        self._in_champ_select = False
        self.attributes("-topmost", False)
        self.title("大乱斗换人助手")
        text = (
            "已连接客户端，等待下一局选人..."
            if self.lcu.connected
            else "客户端未连接，等待重连..."
        )
        color = "#4ECDC4" if self.lcu.connected else "#FF6B6B"
        self.status_label.configure(text=text, text_color=color)
        self.countdown_label.configure(text="")
        self._update_my_champion(0, "")
        self._set_status("等待")
        for card in self._champ_rows:
            card["frame"].grid_remove()
        self._last_signature = None
        self._icon_failed.clear()

    def _set_status(self, text, tone="idle"):
        colors = {
            "idle": ("#BBC2CF", "#353943"),
            "ready": ("#64DFCD", "#193D39"),
            "waiting": ("#FFDB6B", "#483A1F"),
            "active": ("#9EC9FF", "#243956"),
        }
        fg, bg = colors[tone]
        self.state_label.configure(text=text, text_color=fg, fg_color=bg)

    @staticmethod
    def _log_tag(message):
        if any(word in message for word in ("已交换", "已连接", "已加载", "已开启")):
            return "success"
        if any(word in message for word in ("失败", "错误", "异常", "超时", "已关闭", "中断")):
            return "error"
        if any(word in message for word in ("冷却", "已登记", "已取消", "被换走", "等待")):
            return "warning"
        return "info"

    def _append_log(self, message):
        timestamp = time.strftime("%H:%M:%S")
        self.log_textbox.configure(state="normal")
        self.log_textbox.insert("end", f"{timestamp}\t", ("entry", "time"))
        self.log_textbox.insert("end", message + "\n", ("entry", self._log_tag(message)))
        self.log_textbox.see("end")
        self.log_textbox.configure(state="disabled")

    def _refresh_ui(self):
        if not self._in_champ_select:
            return
        snapshot = self.monitor.get_state_snapshot()
        if not snapshot["bench_enabled"]:
            self.status_label.configure(text="正在重新获取选人信息...", text_color="#FFD93D")
            self.countdown_label.configure(text="")
            self._set_status("暂停")
            for card in self._champ_rows:
                card["frame"].grid_remove()
            self._last_signature = None
            return
        countdown = snapshot["countdown"]
        self.countdown_label.configure(text=f"{countdown}s" if countdown > 0 else "")

        my_champion_id = snapshot["my_champion_id"]
        self._update_my_champion(my_champion_id, snapshot["my_champion_name"])

        state = snapshot["state"]
        pending = snapshot["pending_target"]
        if snapshot["waiting_for_pick"] and state in (
            ChampSelectMonitor.STATE_READY, ChampSelectMonitor.STATE_PENDING
        ):
            text = (
                f"已登记: {pending['name']}，等待初选完成"
                if pending else "初选中，可提前选择替补英雄"
            )
            self.status_label.configure(text=text, text_color="#FFD93D")
            self._set_status("已登记" if pending else "初选中", "waiting")
        elif state == ChampSelectMonitor.STATE_PENDING and pending and snapshot["retry_remaining"]:
            remaining = snapshot["retry_remaining"]
            self.status_label.configure(
                text=f"重试: {pending['name']} ({remaining:.1f}s)", text_color="#FFD93D"
            )
            self._set_status("待重试", "waiting")
        elif state == ChampSelectMonitor.STATE_PENDING and pending:
            remaining = snapshot["cooldown_remaining"]
            self.status_label.configure(
                text=f"等待: {pending['name']} (冷却 {remaining:.1f}s)",
                text_color="#FFD93D",
            )
            self._set_status(f"冷却 {remaining:.1f}s", "waiting")
        elif state == ChampSelectMonitor.STATE_READY:
            text = (
                "左键选择 / 取消选择"
                if snapshot["available_champions"]
                else "等待替补席加载..."
            )
            self.status_label.configure(text=text, text_color="#4ECDC4")
            self._set_status("就绪", "ready")
        elif state == ChampSelectMonitor.STATE_SWAPPING:
            self.status_label.configure(text="交换验证中...", text_color="#9EC9FF")
            self._set_status("交换中", "active")
        elif state == ChampSelectMonitor.STATE_SWAPPED:
            swapped = snapshot["display_target"]
            text = f"已交换: {swapped['name']}" if swapped else "交换成功!"
            self.status_label.configure(text=text, text_color="#4ECDC4")
            self._set_status("已交换", "ready")

        champions = snapshot["available_champions"][:10]
        self._ensure_icons([item["id"] for item in champions], my_champion_id)

        target_id = pending["id"] if pending else None
        on_cooldown = not snapshot["is_cooldown_over"]
        signature = (
            tuple((item["id"], item["name"]) for item in champions),
            target_id,
            on_cooldown,
            my_champion_id,
            tuple(item["id"] in self._icon_images for item in champions),
            my_champion_id in self._my_icon_images,
        )
        if signature == self._last_signature:
            return
        self._last_signature = signature

        while len(self._champ_rows) < len(champions):
            self._create_champ_card(len(self._champ_rows))
        for index, champion in enumerate(champions):
            self._update_champ_card(
                index,
                champion,
                champion["id"] == target_id,
                on_cooldown,
            )
        for index in range(len(champions), len(self._champ_rows)):
            self._champ_rows[index]["frame"].grid_remove()

    def _create_champ_card(self, index):
        frame = ctk.CTkFrame(
            self.champ_frame,
            fg_color=CARD_BG,
            corner_radius=8,
            border_width=2,
            border_color=CARD_BG,
            height=82,
        )
        frame.grid(row=index // 2, column=index % 2, padx=3, pady=2, sticky="nsew")
        frame.grid_propagate(False)
        frame.grid_columnconfigure(0, weight=1)
        frame.grid_rowconfigure(0, weight=1)

        avatar_box = ctk.CTkFrame(
            frame,
            width=AVATAR_SIZE,
            height=AVATAR_SIZE,
            corner_radius=8,
            fg_color=PLACEHOLDER_BG,
        )
        avatar_box.grid(row=0, column=0, pady=(2, 0))
        avatar_box.grid_propagate(False)

        glyph = ctk.CTkLabel(
            avatar_box,
            text="",
            width=AVATAR_SIZE,
            height=AVATAR_SIZE,
            font=ctk.CTkFont(size=20, weight="bold"),
            text_color="#7A7A7A",
        )
        glyph.place(relx=0.5, rely=0.5, anchor="center")

        image = ctk.CTkLabel(
            avatar_box, text="", width=AVATAR_SIZE, height=AVATAR_SIZE
        )

        number = ctk.CTkLabel(
            frame,
            text=str(index + 1),
            width=18,
            height=18,
            corner_radius=4,
            fg_color="transparent",
            text_color="#9AA3B6",
            font=ctk.CTkFont(size=11, weight="bold"),
        )
        number.place(x=5, y=5)

        mark = ctk.CTkLabel(
            frame,
            text="",
            image=self._unchecked,
            width=18, height=18,
        )
        mark.place(relx=1.0, x=-7, y=7, anchor="ne")

        name_font = ctk.CTkFont(size=12)
        name_font_bold = ctk.CTkFont(size=12, weight="bold")
        name = ctk.CTkLabel(
            frame,
            text="",
            height=18,
            font=name_font,
            text_color="#FFFFFF",
        )
        name.grid(row=1, column=0, pady=(0, 5))

        card = {
            "champion_id": None,
            "frame": frame,
            "avatar": avatar_box,
            "glyph": glyph,
            "image": image,
            "image_visible": False,
            "number": number,
            "mark": mark,
            "name": name,
            "name_font": name_font,
            "name_font_bold": name_font_bold,
            "selected": False,
            "hovered": False,
        }

        def select(_event):
            self._select_row(index)

        def highlight(_event):
            card["hovered"] = True
            self._apply_card_colors(card)

        def unhighlight(_event):
            card["hovered"] = False
            self._apply_card_colors(card)

        for widget in (frame, avatar_box, glyph, image, number, mark, name):
            widget.bind("<Button-1>", select)
            widget.bind("<Enter>", highlight)
            widget.bind("<Leave>", unhighlight)
        self._champ_rows.append(card)

    def _update_champ_card(self, index, champion, selected, on_cooldown):
        card = self._champ_rows[index]
        frame = card["frame"]
        if not frame.winfo_ismapped():
            frame.grid()

        card["champion_id"] = champion["id"]
        card["selected"] = selected
        self._apply_card_colors(card)
        card["number"].configure(text=str(index + 1))

        name = champion["name"]
        if selected:
            color = "#FFD93D"
        elif on_cooldown:
            color = "#A7ADBA"
        else:
            color = "#FFFFFF"
        card["name"].configure(
            text=name,
            text_color=color,
            font=card["name_font_bold"] if selected else card["name_font"],
        )

        icons = self._icon_images.get(champion["id"])
        if icons:
            normal, dim = icons
            image = dim if on_cooldown and not selected else normal
            card["image"].configure(image=image)
            if not card["image_visible"]:
                card["image"].place(x=0, y=0)
                card["image_visible"] = True
                card["avatar"].configure(fg_color="transparent")
            card["glyph"].place_forget()
        else:
            if card["image_visible"]:
                card["image"].place_forget()
                card["image_visible"] = False
                card["avatar"].configure(fg_color=PLACEHOLDER_BG)
            card["glyph"].configure(text=name[:1] if name else "?")
            card["glyph"].place(relx=0.5, rely=0.5, anchor="center")

        card["mark"].configure(image=self._checked if selected else self._unchecked)

    def _apply_card_colors(self, card):
        selected = card["selected"]
        hovered = card["hovered"]
        if selected:
            border = "#FFD93D"
            background = CARD_BG_HOVER_SELECTED if hovered else CARD_BG_SELECTED
        else:
            border = CARD_BG
            background = CARD_BG_HOVER if hovered else CARD_BG
        card["frame"].configure(fg_color=background, border_color=border)

    def _update_my_champion(self, champion_id, champion_name):
        self.my_champ_label.configure(text=champion_name or "-")
        if champion_id:
            self.my_champ_mark.grid()
        else:
            self.my_champ_mark.grid_remove()
        icon = self._my_icon_images.get(champion_id)
        if icon is None:
            self._show_my_avatar_placeholder(champion_name[:1] if champion_name else "-")
            return

        self.my_champ_glyph.place_forget()
        self.my_champ_icon.configure(image=icon)
        if not self._my_icon_visible:
            self.my_champ_icon.place(x=0, y=0)
            self.my_avatar_box.configure(fg_color="transparent")
            self._my_icon_visible = True

    def _show_my_avatar_placeholder(self, text):
        if self._my_icon_visible:
            self.my_champ_icon.place_forget()
            self.my_avatar_box.configure(fg_color=PLACEHOLDER_BG)
            self._my_icon_visible = False
        self.my_champ_glyph.configure(text=text)
        self.my_champ_glyph.place(relx=0.5, rely=0.5, anchor="center")

    def _ensure_icons(self, champion_ids, my_champion_id):
        wanted = list(champion_ids)
        if my_champion_id:
            wanted.append(my_champion_id)
        for champion_id in wanted:
            if (
                not champion_id
                or champion_id in self._icon_images
                or champion_id in self._icon_pending
                or champion_id in self._icon_failed
            ):
                continue
            self._icon_pending.add(champion_id)
            self._icon_loader.request(champion_id)

    def _install_icon(self, champion_id, data):
        self._icon_pending.discard(champion_id)
        source = load_icon(data)
        if source is None:
            self._icon_failed.add(champion_id)
            return False

        normal_source = prepare_avatar(source)
        dim_source = prepare_avatar(source, COOLDOWN_BRIGHTNESS)
        self._icon_images[champion_id] = (
            ctk.CTkImage(
                light_image=normal_source,
                dark_image=normal_source,
                size=(AVATAR_SIZE, AVATAR_SIZE),
            ),
            ctk.CTkImage(
                light_image=dim_source,
                dark_image=dim_source,
                size=(AVATAR_SIZE, AVATAR_SIZE),
            ),
        )
        self._my_icon_images[champion_id] = ctk.CTkImage(
            light_image=normal_source,
            dark_image=normal_source,
            size=(MY_AVATAR_SIZE, MY_AVATAR_SIZE),
        )
        return True

    def _select_row(self, index):
        if not self._in_champ_select or not 0 <= index < len(self._champ_rows):
            return
        card = self._champ_rows[index]
        if card["champion_id"] is not None and card["frame"].winfo_ismapped():
            self.monitor.request_swap(index, expected_id=card["champion_id"])
            self._refresh_ui()

    def _close(self):
        if self._closing:
            return
        self._closing = True
        self._icon_loader.close()
        self.monitor.stop()
        self.destroy()


def run():
    ctk.set_appearance_mode("dark")
    ctk.set_default_color_theme("blue")

    lcu = LCUConnector()
    monitor = ChampSelectMonitor(lcu, ChampionNameMapper())
    app = App(lcu, monitor)
    monitor.start()
    try:
        app.mainloop()
    finally:
        monitor.stop()
