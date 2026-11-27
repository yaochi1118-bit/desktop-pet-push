"""全局键鼠输入钩子：用 pynput 监听系统级键鼠事件，通过 Qt 信号转发到主线程。

仅监听、不拦截输入，绝不影响用户正常操作。监听运行在 pynput 后台线程，
Qt 信号以队列连接方式投递到主线程，保证 UI 操作线程安全。
"""
from __future__ import annotations

from PyQt6.QtCore import QObject, pyqtSignal
from pynput import keyboard, mouse


class GlobalInputHooks(QObject):
    """封装 pynput keyboard / mouse / hotkey 监听器，暴露 Qt 信号。"""

    key_pressed = pyqtSignal(str)      # 归一化后的键名（如 "a"、"space"）
    key_released = pyqtSignal(str)
    mouse_moved = pyqtSignal(int, int)  # 全局屏幕坐标
    mouse_clicked = pyqtSignal(str)    # 按钮名 left / right / middle
    hotkey_toggle = pyqtSignal()        # Ctrl+Alt+P：兜底切换点击穿透

    # 特殊键 -> 展示名 的映射；未列出的控制键（ctrl/alt/fn 等）返回 None 表示忽略
    _SPECIAL_KEYS = {
        keyboard.Key.space: "space",
        keyboard.Key.enter: "enter",
        keyboard.Key.backspace: "backspace",
        keyboard.Key.tab: "tab",
        keyboard.Key.caps_lock: "caps",
        keyboard.Key.shift: "shift",
        keyboard.Key.shift_l: "shift",
        keyboard.Key.shift_r: "shift",
        keyboard.Key.ctrl_l: "ctrl",
        keyboard.Key.ctrl_r: "ctrl",
        keyboard.Key.alt_l: "alt",
        keyboard.Key.alt_r: "alt",
        keyboard.Key.up: "up",
        keyboard.Key.down: "down",
        keyboard.Key.left: "left",
        keyboard.Key.right: "right",
        keyboard.Key.delete: "delete",
        keyboard.Key.esc: "esc",
    }

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._kb_listener: keyboard.Listener | None = None
        self._mouse_listener: mouse.Listener | None = None
        self._hotkey_listener: keyboard.GlobalHotKeys | None = None

    # ---- 生命周期 ----
    def start(self) -> None:
        self._kb_listener = keyboard.Listener(
            on_press=self._on_key_press, on_release=self._on_key_release
        )
        self._mouse_listener = mouse.Listener(
            on_move=self._on_mouse_move, on_click=self._on_mouse_click
        )
        self._hotkey_listener = keyboard.GlobalHotKeys(
            {"<ctrl>+<alt>+p": self._on_hotkey_toggle}
        )
        self._kb_listener.start()
        self._mouse_listener.start()
        self._hotkey_listener.start()

    def stop(self) -> None:
        for lst in (self._kb_listener, self._mouse_listener, self._hotkey_listener):
            if lst is not None:
                try:
                    lst.stop()
                except Exception:
                    pass

    # ---- 归一化 ----
    @classmethod
    def _key_name(cls, key) -> str | None:
        """把 pynput 的按键对象转成统一键名；不关心的键返回 None。"""
        if isinstance(key, keyboard.KeyCode):
            ch = key.char
            if ch is None:
                return None
            ch = ch.lower()
            return ch
        return cls._SPECIAL_KEYS.get(key)

    # ---- pynput 回调（运行在后台线程，仅 emit 信号）----
    def _on_key_press(self, key) -> None:
        try:
            name = self._key_name(key)
            if name:
                self.key_pressed.emit(name)
        except Exception:
            pass

    def _on_key_release(self, key) -> None:
        try:
            name = self._key_name(key)
            if name:
                self.key_released.emit(name)
        except Exception:
            pass

    def _on_mouse_move(self, x: int, y: int) -> None:
        try:
            self.mouse_moved.emit(int(x), int(y))
        except Exception:
            pass

    def _on_mouse_click(self, x: int, y: int, button, pressed: bool) -> None:
        if not pressed:
            return
        try:
            name = {
                mouse.Button.left: "left",
                mouse.Button.right: "right",
                mouse.Button.middle: "middle",
            }.get(button)
            if name:
                self.mouse_clicked.emit(name)
        except Exception:
            pass

    def _on_hotkey_toggle(self) -> None:
        try:
            self.hotkey_toggle.emit()
        except Exception:
            pass
