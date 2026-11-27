"""桌面打字小人 入口。

运行：  pip install -r requirements.txt  &&  python main.py
操作：  左键拖动小人 · 右键弹出菜单 · Ctrl+Alt+P 切换点击穿透
"""
from __future__ import annotations

import sys

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QApplication

from hooks import GlobalInputHooks
from pet_window import PetWindow


def main() -> int:
    # 高 DPI：避免在缩放屏幕上绘制模糊
    QApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
    )
    app = QApplication(sys.argv)

    hooks = GlobalInputHooks()
    window = PetWindow()

    # 全局输入 -> 小人动画
    hooks.key_pressed.connect(window.character.press_key)
    hooks.key_released.connect(window.character.release_key)
    hooks.mouse_moved.connect(window.character.set_mouse_pos)
    hooks.mouse_clicked.connect(window.character.startle)
    # 兜底热键：点击穿透开启后，用 Ctrl+Alt+P 切换回来
    hooks.hotkey_toggle.connect(window.toggle_click_through)

    window.show()
    hooks.start()

    print("桌面打字小人已启动。左键拖动 · 右键菜单 · Ctrl+Alt+P 切换点击穿透 · 菜单中可退出。")

    try:
        return app.exec()
    finally:
        hooks.stop()


if __name__ == "__main__":
    raise SystemExit(main())
