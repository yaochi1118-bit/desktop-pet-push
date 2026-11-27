"""卡通小人 + 小键盘的绘制与动画状态机。

全部用 QPainter 矢量绘制，无外部图片素材。状态机由外部 60fps 定时器
调用 tick() 推进，paintEvent() 负责渲染。
"""
from __future__ import annotations

import math
import random

from PyQt6.QtCore import QPoint, QPointF, QRectF, Qt
from PyQt6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen
from PyQt6.QtWidgets import QWidget

# ---- 画布 / 几何常量 ----
WIDGET_W = 320
WIDGET_H = 380

HEAD_X, HEAD_Y = 160, 142      # 头部中心
HEAD_R = 46                    # 头部半径
EYE_L = QPointF(143, 137)      # 左眼中心
EYE_R = QPointF(177, 137)      # 右眼中心
EYE_RADIUS = 11                # 眼白半径
PUPIL_RADIUS = 5               # 瞳孔半径
PUPIL_MAX_OFFSET = EYE_RADIUS - PUPIL_RADIUS - 1  # 瞳孔最大偏移

# 键盘
KEY_W = 24
KEY_H = 20
KEY_GAP = 3
KB_TOP = 288
KB_BASE = QRectF(12, 282, WIDGET_W - 24, 96)  # 键盘底板

# ---- 颜色 ----
SKIN = QColor("#FFD7B0")
SKIN_DARK = QColor("#E8B98C")
HAIR = QColor("#3E2A18")
SHIRT = QColor("#5B9BD5")
SHIRT_DARK = QColor("#3E7BB8")
KB_PANEL = QColor("#2E2E31")
KEY_DEFAULT = QColor("#EFEFEF")
KEY_PRESSED = QColor("#FFD24D")
KEY_TEXT = QColor("#333333")
OUTLINE = QColor("#2B2B2B")
WHITE = QColor("#FFFFFF")


# ---- 帧率无关的缓动工具 ----
def _approach(cur: float, target: float, k: float, dt: float) -> float:
    """以速率 k(/秒) 指数逼近 target。"""
    return target + (cur - target) * math.exp(-k * dt)


def _approach_point(cur: QPointF, target: QPointF, k: float, dt: float) -> QPointF:
    return QPointF(
        _approach(cur.x(), target.x(), k, dt),
        _approach(cur.y(), target.y(), k, dt),
    )


def _build_layout() -> dict[str, tuple[float, float, float, float]]:
    """构建键位布局：返回 键名 -> (中心x, 中心y, 宽, 高)。"""
    layout: dict[str, tuple[float, float, float, float]] = {}
    rows = ["qwertyuiop", "asdfghjkl", "zxcvbnm"]
    for r, row in enumerate(rows):
        n = len(row)
        row_w = n * KEY_W + (n - 1) * KEY_GAP
        start_x = (WIDGET_W - row_w) / 2
        cy = KB_TOP + r * (KEY_H + KEY_GAP) + KEY_H / 2
        for i, ch in enumerate(row):
            cx = start_x + i * (KEY_W + KEY_GAP) + KEY_W / 2
            layout[ch] = (cx, cy, KEY_W, KEY_H)
    # 底行：退格 / 空格 / 回车
    by = KB_TOP + 3 * (KEY_H + KEY_GAP) + KEY_H / 2
    layout["backspace"] = (WIDGET_W / 2 - 92, by, 46, KEY_H)
    layout["space"] = (WIDGET_W / 2, by, 104, KEY_H)
    layout["enter"] = (WIDGET_W / 2 + 92, by, 46, KEY_H)
    return layout


# 键位上显示的短标签
_KEY_LABELS = {
    "backspace": "⌫",
    "space": "space",
    "enter": "⏎",
}


class CharacterWidget(QWidget):
    """绘制小人 + 键盘，并维护动画状态。"""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.layout: dict[str, tuple[float, float, float, float]] = _build_layout()
        self.setFixedSize(WIDGET_W, WIDGET_H)
        self.setAutoFillBackground(False)

        # ---- 动画状态 ----
        self.t = 0.0
        self.breathe_phase = 0.0          # 呼吸相位
        self.next_blink = random.uniform(2.0, 4.0)  # 距下次眨眼秒数
        self.blink_amount = 0.0           # 0=睁眼 1=闭眼
        self.blink_closing = False

        self.pupil_target = QPointF(0.0, 0.0)   # 瞳孔目标偏移
        self.pupil_current = QPointF(0.0, 0.0)  # 瞳孔当前偏移（平滑跟随）

        self.pressed_key: str | None = None
        self.press_target = 0.0            # 按压目标 0/1
        self.press_amount = 0.0            # 当前按压深度 0~1

        self.startle_amount = 0.0          # 点击反应强度 0~1，衰减

        self.hand_l = self._key_center("f")
        self.hand_r = self._key_center("j")

    # ---- 对外接口（由 hook 信号驱动）----
    def press_key(self, name: str) -> None:
        if name not in self.layout:
            return
        self.pressed_key = name
        self.press_target = 1.0

    def release_key(self, name: str) -> None:
        if name == self.pressed_key:
            self.press_target = 0.0

    def set_mouse_pos(self, gx: int, gy: int) -> None:
        """根据全局光标坐标设置瞳孔目标偏移（只取方向）。"""
        eye_global = self.mapToGlobal(QPoint(int(HEAD_X), int(HEAD_Y)))
        dx = gx - eye_global.x()
        dy = gy - eye_global.y()
        length = math.hypot(dx, dy)
        if length < 1.0:
            self.pupil_target = QPointF(0.0, 0.0)
        else:
            self.pupil_target = QPointF(
                dx / length * PUPIL_MAX_OFFSET,
                dy / length * PUPIL_MAX_OFFSET,
            )

    def startle(self) -> None:
        self.startle_amount = 1.0

    # ---- 状态推进（每帧调用）----
    def tick(self, dt_ms: int) -> None:
        dt = max(0.0001, dt_ms / 1000.0)
        self.t += dt
        self.breathe_phase += dt * 1.5

        self._update_blink(dt)

        # 瞳孔平滑跟随
        self.pupil_current = _approach_point(self.pupil_current, self.pupil_target, 14.0, dt)

        # 按压深度
        self.press_amount = _approach(self.press_amount, self.press_target, 22.0, dt)
        if self.press_target == 0.0 and self.press_amount < 0.01:
            self.pressed_key = None
            self.press_amount = 0.0

        # 点击反应衰减
        self.startle_amount = _approach(self.startle_amount, 0.0, 5.0, dt)

        # 手部位置插值
        rest_l = self._key_center("f")
        rest_r = self._key_center("j")
        if self.pressed_key and self.pressed_key in self.layout:
            cx, cy, _, _ = self.layout[self.pressed_key]
            down = self.press_amount * 5
            target = QPointF(cx, cy + down)
            if cx < WIDGET_W / 2:
                t_l, t_r = target, rest_r
            else:
                t_l, t_r = rest_l, target
        else:
            t_l, t_r = rest_l, rest_r
        self.hand_l = _approach_point(self.hand_l, t_l, 20.0, dt)
        self.hand_r = _approach_point(self.hand_r, t_r, 20.0, dt)

        # 请求重绘：状态变更后必须显式触发 paintEvent，否则画面停在初始帧
        self.update()

    def _update_blink(self, dt: float) -> None:
        self.next_blink -= dt
        if self.blink_closing:
            self.blink_amount = _approach(self.blink_amount, 1.0, 12.0, dt)
            if self.blink_amount > 0.98:
                self.blink_closing = False
        elif self.blink_amount > 0.001:
            self.blink_amount = _approach(self.blink_amount, 0.0, 12.0, dt)
        else:
            self.blink_amount = 0.0
            if self.next_blink <= 0:
                self.blink_closing = True
                self.next_blink = random.uniform(2.5, 5.5)

    def _key_center(self, name: str) -> QPointF:
        info = self.layout.get(name)
        if not info:
            return QPointF(WIDGET_W / 2, 320.0)
        return QPointF(info[0], info[1])

    # ---- 绘制 ----
    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)

        # 呼吸位移 + 点击惊跳（只作用于小人，不作用于键盘）
        breathe = math.sin(self.breathe_phase) * 2.0
        jump = -self.startle_amount * 8.0

        self._draw_keyboard(p)

        p.save()
        p.translate(0.0, breathe + jump)
        self._draw_body(p)
        p.restore()

    # ---- 键盘 ----
    def _draw_keyboard(self, p: QPainter) -> None:
        # 底板
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#222226"))
        p.drawRoundedRect(KB_BASE, 8.0, 8.0)
        p.setBrush(KB_PANEL)
        p.drawRoundedRect(KB_BASE.adjusted(3, 3, -3, -3), 6.0, 6.0)

        label_font = QFont()
        label_font.setPointSize(7)
        p.setFont(label_font)
        p.setPen(QColor("#999999"))

        for name, (cx, cy, kw, kh) in self.layout.items():
            pressed = name == self.pressed_key and self.press_amount > 0.25
            rect = QRectF(cx - kw / 2, cy - kh / 2, kw, kh)
            if pressed:
                rect.translate(0, self.press_amount * 3)
                p.setBrush(KEY_PRESSED)
                p.setPen(QColor("#B8860B"))
            else:
                p.setBrush(KEY_DEFAULT)
                p.setPen(QColor("#AAAAAA"))
            p.drawRoundedRect(rect, 3.0, 3.0)

            # 键面文字
            label = _KEY_LABELS.get(name, name.upper() if len(name) == 1 else "")
            if label:
                p.setPen(KEY_TEXT if not pressed else QColor("#5A4500"))
                p.drawText(rect, Qt.AlignmentFlag.AlignCenter, label)
                p.setPen(QColor("#999999"))

    # ---- 小人 ----
    def _draw_body(self, p: QPainter) -> None:
        outline = QPen(OUTLINE, 1.5)
        outline.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        outline.setCapStyle(Qt.PenCapStyle.RoundCap)

        # 躯干（T恤）
        torso = QPainterPath()
        torso.addRoundedRect(QRectF(95, 188, 130, 120), 28, 28)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(SHIRT)
        p.drawPath(torso)
        # 领口
        p.setBrush(SHIRT_DARK)
        collar = QPainterPath()
        collar.moveTo(140, 190)
        collar.quadTo(160, 208, 180, 190)
        collar.lineTo(172, 205)
        collar.quadTo(160, 214, 148, 205)
        collar.closeSubpath()
        p.drawPath(collar)

        # 手臂（从肩到手）
        shoulder_l = QPointF(108, 214)
        shoulder_r = QPointF(212, 214)
        arm_pen = QPen(SKIN, 13)
        arm_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        p.setPen(arm_pen)
        p.drawLine(shoulder_l, self.hand_l)
        p.drawLine(shoulder_r, self.hand_r)
        # 手
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(SKIN)
        p.drawEllipse(self.hand_l, 10, 10)
        p.drawEllipse(self.hand_r, 10, 10)
        p.setPen(outline)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawEllipse(self.hand_l, 10, 10)
        p.drawEllipse(self.hand_r, 10, 10)

        # 脖子
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(SKIN_DARK)
        p.drawRoundedRect(QRectF(148, 172, 24, 24), 6, 6)

        # 头部
        p.setPen(outline)
        p.setBrush(SKIN)
        p.drawEllipse(QPointF(HEAD_X, HEAD_Y), HEAD_R, HEAD_R)

        # 头发（覆盖头顶的弧）
        hair = QPainterPath()
        hair.moveTo(HEAD_X - HEAD_R + 4, HEAD_Y - 6)
        hair.quadTo(HEAD_X - HEAD_R - 2, HEAD_Y - HEAD_R - 4, HEAD_X, HEAD_Y - HEAD_R - 2)
        hair.quadTo(HEAD_X + HEAD_R + 2, HEAD_Y - HEAD_R - 4, HEAD_X + HEAD_R - 4, HEAD_Y - 6)
        hair.quadTo(HEAD_X + HEAD_R - 14, HEAD_Y - HEAD_R + 8, HEAD_X, HEAD_Y - HEAD_R + 10)
        hair.quadTo(HEAD_X - HEAD_R + 14, HEAD_Y - HEAD_R + 8, HEAD_X - HEAD_R + 4, HEAD_Y - 6)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(HAIR)
        p.drawPath(hair)

        # 眼睛
        eye_open = 1.0 - self.blink_amount
        startle_dilate = 1.0 + self.startle_amount * 0.4
        for eye in (EYE_L, EYE_R):
            if eye_open > 0.05:
                ry = EYE_RADIUS * eye_open
                p.setPen(outline)
                p.setBrush(WHITE)
                p.drawEllipse(eye, EYE_RADIUS, ry)
                # 瞳孔
                pup = eye + self.pupil_current
                pr = PUPIL_RADIUS * startle_dilate
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor("#222222"))
                p.drawEllipse(pup, pr, pr)
                # 高光
                p.setBrush(WHITE)
                p.drawEllipse(QPointF(pup.x() - pr * 0.35, pup.y() - pr * 0.35), pr * 0.35, pr * 0.35)
            else:
                # 闭眼：画一条弯线
                p.setPen(QPen(OUTLINE, 2.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
                p.setBrush(Qt.BrushStyle.NoBrush)
                path = QPainterPath()
                path.moveTo(eye.x() - EYE_RADIUS, eye.y())
                path.quadTo(eye.x(), eye.y() + 4, eye.x() + EYE_RADIUS, eye.y())
                p.drawPath(path)

        # 嘴巴（微笑）
        p.setPen(QPen(QColor("#B56B4A"), 2.2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.setBrush(Qt.BrushStyle.NoBrush)
        mouth = QPainterPath()
        mouth.moveTo(HEAD_X - 12, HEAD_Y + 18)
        mouth.quadTo(HEAD_X, HEAD_Y + 30, HEAD_X + 12, HEAD_Y + 18)
        p.drawPath(mouth)

        # 脸颊腮红
        p.setPen(Qt.PenStyle.NoPen)
        blush = QColor("#FF9AA2")
        for cx in (HEAD_X - 26, HEAD_X + 26):
            c = QColor(blush)
            c.setAlpha(120)
            p.setBrush(c)
            p.drawEllipse(QPointF(cx, HEAD_Y + 12), 7, 5)

        # 点击反应：头顶感叹号
        if self.startle_amount > 0.25:
            alpha = int(min(255, self.startle_amount * 255))
            p.setPen(QPen(QColor(220, 60, 60, alpha), 4))
            p.setFont(QFont("Arial", 20, QFont.Weight.Bold))
            p.drawText(QRectF(HEAD_X + 30, HEAD_Y - 70, 30, 30),
                       Qt.AlignmentFlag.AlignCenter, "!")
