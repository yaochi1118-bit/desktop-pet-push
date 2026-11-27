"""桌面小人主窗口：无边框透明置顶、左键拖拽、右键菜单、60fps 动画驱动。"""
from __future__ import annotations

from PyQt6.QtCore import QElapsedTimer, QPoint, Qt, QTimer
from PyQt6.QtGui import QActionGroup, QGuiApplication
from PyQt6.QtWidgets import QApplication, QMenu, QVBoxLayout, QWidget

from character import WIDGET_H, WIDGET_W, CharacterWidget


class PetWindow(QWidget):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setFixedSize(WIDGET_W, WIDGET_H)
        self.setWindowTitle("桌面打字小人")

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.character = CharacterWidget()
        layout.addWidget(self.character)

        # 拖拽状态
        self._drag_offset: QPoint | None = None

        # 60fps 动画定时器
        self._elapsed = QElapsedTimer()
        self._elapsed.start()
        self._timer = QTimer(self)
        self._timer.setInterval(16)
        self._timer.timeout.connect(self._on_tick)
        self._timer.start()

        self._position_to_bottom_right()

    # ---- 初始定位到主屏右下角 ----
    def _position_to_bottom_right(self) -> None:
        geom = QGuiApplication.primaryScreen().availableGeometry()
        x = geom.right() - WIDGET_W - 40
        y = geom.bottom() - WIDGET_H - 40
        self.move(max(0, x), max(0, y))

    # ---- 动画帧 ----
    def _on_tick(self) -> None:
        dt = min(100, self._elapsed.restart())  # 限制单帧最大步长，避免切屏后大跳
        self.character.tick(dt)

    # ---- 拖拽 ----
    def mousePressEvent(self, e) -> None:
        if e.button() == Qt.MouseButton.LeftButton:
            self._drag_offset = e.globalPosition().toPoint() - self.frameGeometry().topLeft()
            e.accept()

    def mouseMoveEvent(self, e) -> None:
        if (
            self._drag_offset is not None
            and e.buttons() & Qt.MouseButton.LeftButton
        ):
            self.move(e.globalPosition().toPoint() - self._drag_offset)
            e.accept()

    def mouseReleaseEvent(self, e) -> None:
        if e.button() == Qt.MouseButton.LeftButton:
            self._drag_offset = None
            e.accept()

    # ---- 右键菜单 ----
    def contextMenuEvent(self, e) -> None:
        menu = QMenu(self)

        act_top = menu.addAction("切换置顶")
        act_top.setCheckable(True)
        act_top.setChecked(self.is_always_on_top())

        act_through = menu.addAction("点击穿透 (Ctrl+Alt+P)")
        act_through.setCheckable(True)
        act_through.setChecked(self.is_click_through())

        menu.addSeparator()
        opacity_menu = menu.addMenu("透明度")
        group = QActionGroup(self)
        group.setExclusive(True)
        current_op = self.windowOpacity()
        for v in (1.0, 0.8, 0.6):
            act = opacity_menu.addAction(f"{int(v * 100)}%")
            act.setCheckable(True)
            act.setChecked(abs(current_op - v) < 0.01)
            act.triggered.connect(lambda _checked=False, val=v: self.setWindowOpacity(val))
            group.addAction(act)

        menu.addSeparator()
        act_quit = menu.addAction("退出")

        chosen = menu.exec(e.globalPos())
        if chosen is act_top:
            self.toggle_always_on_top()
        elif chosen is act_through:
            self.toggle_click_through()
        elif chosen is act_quit:
            QApplication.quit()

    # ---- 开关 ----
    def is_always_on_top(self) -> bool:
        return bool(self.windowFlags() & Qt.WindowType.WindowStaysOnTopHint)

    def toggle_always_on_top(self) -> None:
        flags = self.windowFlags()
        if flags & Qt.WindowType.WindowStaysOnTopHint:
            flags &= ~Qt.WindowType.WindowStaysOnTopHint
        else:
            flags |= Qt.WindowType.WindowStaysOnTopHint
        geom = self.geometry()
        self.setWindowFlags(flags)
        self.setGeometry(geom)
        self.show()

    def is_click_through(self) -> bool:
        return self.testAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)

    def toggle_click_through(self) -> bool:
        on = not self.is_click_through()
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, on)
        return on
