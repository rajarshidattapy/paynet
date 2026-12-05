# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Flowpay

"""Toast: a short message floating above the bottom edge.

A rounded, elevated pill that sizes itself to its text (wrapping to at most
three lines), slides up into place and fades away after a few seconds. Only
one is shown at a time; a newer message replaces the current one.
"""

from kivy.clock import Clock
from kivy.graphics import Color, RoundedRectangle
from kivy.metrics import dp, sp
from kivy.uix.floatlayout import FloatLayout
from kivy.uix.label import Label

from paynet import theme
from paynet.ui import motion

SHOW_SECONDS = 3.2
MAX_WIDTH = 360
SIDE_MARGIN = 24
# Clears the modern home's floating scan button and the scanner's controls.
BOTTOM_MARGIN = 132
PAD_X = 20
PAD_Y = 14


class Toast(FloatLayout):
    def __init__(self, message, on_gone=None, **kwargs):
        super().__init__(size_hint=(None, None), **kwargs)
        self._on_gone = on_gone
        self._dismissed = False
        with self.canvas.before:
            # Soft shadow, then the pill itself.
            Color(0, 0, 0, 0.35)
            self._shadow = RoundedRectangle(radius=[dp(18)])
            Color(rgba=theme.MEDIUM_GRAY)
            self._bg = RoundedRectangle(radius=[dp(16)])
        self.label = Label(text=message, font_size="14sp",
                           color=theme.TEXT_WHITE, halign="center",
                           valign="middle", line_height=1.15,
                           size_hint=(None, None))
        self.add_widget(self.label)
        self.bind(pos=self._draw, size=self._draw)
        self._timer = None

    def place(self, area):
        """Size to the text within `area` (the host's rect) and sit above
        its bottom edge, centred."""
        x, y, width, _height = area
        max_text = min(width - dp(2 * SIDE_MARGIN), dp(MAX_WIDTH)) - dp(2 * PAD_X)
        self.label.text_size = (max_text, None)
        self.label.texture_update()
        text_w, text_h = self.label.texture_size
        text_h = min(text_h, sp(14) * 1.15 * 3 + dp(4))
        self.label.size = (max_text, text_h)
        self.size = (min(max_text, text_w) + dp(2 * PAD_X) if text_w < max_text
                     else max_text + dp(2 * PAD_X), text_h + dp(2 * PAD_Y))
        self.label.text_size = (self.width - dp(2 * PAD_X), None)
        self.center_x = x + width / 2
        self.y = y + dp(BOTTOM_MARGIN)
        self._draw()

    def _draw(self, *_):
        self._shadow.pos = (self.x, self.y - dp(3))
        self._shadow.size = self.size
        self._bg.pos = self.pos
        self._bg.size = self.size
        self.label.center = self.center
        self.label.size = (self.width - dp(2 * PAD_X), self.height - dp(2 * PAD_Y))

    def show(self):
        motion.enter(self, rise=18, duration=motion.SLOW,
                     transition=motion.EASE_EMPHASIZED)
        self._timer = Clock.schedule_once(lambda *_: self.dismiss(), SHOW_SECONDS)

    def dismiss(self):
        if self._dismissed:
            return
        self._dismissed = True
        if self._timer is not None:
            self._timer.cancel()
        motion.leave(self, on_complete=self._gone, drop=10,
                     duration=motion.BASE)

    def _gone(self):
        if self.parent is not None:
            self.parent.remove_widget(self)
        if self._on_gone is not None:
            self._on_gone(self)
