# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Flowpay

"""PayNet motion: one set of durations and easings, and small helpers every
screen uses, so movement feels the same everywhere.

Principles
- Things enter by fading in while rising a few dp; they leave faster than
  they arrive.
- Lists stagger their rows by a few tens of milliseconds, capped, so a long
  list never makes the user wait.
- Taps answer immediately: pressed controls dim, then recover.
- Movement is a canvas transform, never a change to a widget's real
  position, so layouts never fight an animation and a cancelled animation
  cannot leave anything misplaced.
- No FBOs (ScreenManager's slide/fade transitions render through FBOs that
  some Mali/ColorOS GPUs leave black), only opacity and matrix transforms.
- Motion switches off when Android's "Remove animations" accessibility
  setting is on, when PAYNET_REDUCE_MOTION=1, and in the test suite; every
  helper then applies its end state at once.
"""

import os

from kivy.animation import Animation
from kivy.event import EventDispatcher
from kivy.graphics import PopMatrix, PushMatrix, Scale, Translate
from kivy.metrics import dp
from kivy.properties import NumericProperty

# Durations (seconds).
INSTANT = 0.0
FAST = 0.12        # press feedback, exits
BASE = 0.22        # most entrances
SLOW = 0.32        # sheets, dialogs, screen changes
STAGGER = 0.035    # between list rows
STAGGER_MAX = 0.28  # cap: the 9th row onwards enters with the 8th

# Easings: decelerate in, accelerate out.
EASE_OUT = "out_cubic"
EASE_IN = "in_cubic"
EASE_EMPHASIZED = "out_quart"
EASE_SPRING = "out_back"

PRESSED_OPACITY = 0.62
RISE = 14  # dp an entering element travels

_enabled = None


def enabled():
    """Whether to animate. Read once: the platform setting is a startup
    preference, and tests flip it with set_enabled()."""
    global _enabled
    if _enabled is None:
        _enabled = _platform_allows_motion()
    return _enabled


def set_enabled(value):
    global _enabled
    _enabled = bool(value) if value is not None else None


def _platform_allows_motion():
    if os.environ.get("PAYNET_REDUCE_MOTION", "") == "1":
        return False
    try:
        from kivy.utils import platform
        if platform != "android":
            return True
        from jnius import autoclass  # type: ignore
        Global = autoclass("android.provider.Settings$Global")
        from android import mActivity  # type: ignore
        resolver = mActivity.getContentResolver()
        scale = Global.getFloat(resolver, Global.ANIMATOR_DURATION_SCALE, 1.0)
        return scale > 0
    except Exception:
        return True


# --- canvas transform --------------------------------------------------------------


class _Transform(EventDispatcher):
    """A temporary translate + scale (around the widget's centre) wrapped
    around a widget's whole drawing: canvas.before, canvas, children and
    canvas.after. Removed again when its animation ends."""

    dx = NumericProperty(0)
    dy = NumericProperty(0)
    scale = NumericProperty(1)

    def __init__(self, widget):
        super().__init__()
        self.widget = widget
        self._push = PushMatrix()
        self._move = Translate(0, 0)
        self._to_center = Translate(0, 0)
        self._scale = Scale(1, 1, 1)
        self._from_center = Translate(0, 0)
        self._pop = PopMatrix()
        before = widget.canvas.before
        for index, instruction in enumerate(
                (self._push, self._move, self._to_center, self._scale,
                 self._from_center)):
            before.insert(index, instruction)
        widget.canvas.after.add(self._pop)
        self.bind(dx=self._sync, dy=self._sync, scale=self._sync)
        widget.bind(pos=self._sync, size=self._sync)
        self._sync()

    def _sync(self, *_):
        widget = self.widget
        self._move.xy = (self.dx, self.dy)
        cx, cy = widget.center
        self._to_center.xy = (cx, cy)
        self._scale.xyz = (self.scale, self.scale, 1)
        self._from_center.xy = (-cx, -cy)

    def remove(self):
        widget = self.widget
        widget.unbind(pos=self._sync, size=self._sync)
        for instruction in (self._push, self._move, self._to_center,
                            self._scale, self._from_center):
            try:
                widget.canvas.before.remove(instruction)
            except Exception:
                pass
        try:
            widget.canvas.after.remove(self._pop)
        except Exception:
            pass
        if getattr(widget, "_paynet_transform", None) is self:
            widget._paynet_transform = None


def _transform_for(widget):
    """The widget's live transform, created on demand. Widgets that clear
    and rebuild their canvas.before mid-animation would lose the
    PushMatrix and unbalance the matrix stack; they opt out with
    `_paynet_no_transform = True` and get opacity-only motion."""
    if getattr(widget, "_paynet_no_transform", False):
        return None
    transform = getattr(widget, "_paynet_transform", None)
    if transform is None:
        transform = _Transform(widget)
        widget._paynet_transform = transform
    return transform


def _finish(widget, transform, on_complete):
    widget._paynet_entering = False
    if transform is not None:
        transform.remove()
    if on_complete is not None:
        on_complete()


def cancel(widget):
    """Stop any PayNet motion on the widget, leaving it at rest."""
    Animation.cancel_all(widget)
    widget._paynet_entering = False
    transform = getattr(widget, "_paynet_transform", None)
    if transform is not None:
        Animation.cancel_all(transform)
        transform.remove()


# --- entrances / exits -------------------------------------------------------------


def enter(widget, delay=0.0, rise=RISE, duration=BASE, scale_from=1.0,
          opacity_to=1.0, on_complete=None, transition=EASE_OUT):
    """Fade in while rising `rise` dp (and growing from `scale_from`)."""
    cancel(widget)
    if not enabled():
        widget.opacity = opacity_to
        if on_complete is not None:
            on_complete()
        return None
    transform = None
    if rise or scale_from != 1.0:
        transform = _transform_for(widget)
    widget.opacity = 0
    widget._paynet_entering = True
    if transform is not None:
        transform.dy = -dp(rise)
        transform.scale = scale_from
        move = Animation(dy=0, scale=1.0, duration=duration, t=transition)
        if delay:
            move = Animation(duration=delay) + move
        move.start(transform)
    fade = Animation(opacity=opacity_to, duration=duration * 0.8, t=EASE_OUT)
    if delay:
        fade = Animation(duration=delay) + fade
    fade.bind(on_complete=lambda *_: _finish(widget, transform, on_complete))
    fade.start(widget)
    return fade


def leave(widget, on_complete=None, drop=8, duration=FAST, scale_to=1.0):
    """Fade out while sinking `drop` dp; on_complete runs at the end (or at
    once without motion), typically to remove the widget."""
    cancel(widget)
    if not enabled():
        widget.opacity = 0
        if on_complete is not None:
            on_complete()
        return None
    transform = _transform_for(widget) if (drop or scale_to != 1.0) else None
    if transform is not None:
        Animation(dy=-dp(drop), scale=scale_to, duration=duration,
                  t=EASE_IN).start(transform)
    fade = Animation(opacity=0, duration=duration, t=EASE_IN)
    fade.bind(on_complete=lambda *_: _finish(widget, transform, on_complete))
    fade.start(widget)
    return fade


def stagger(widgets, rise=RISE * 0.7, start=0.0, step=STAGGER,
            duration=BASE):
    """Enter a list of widgets top to bottom, a beat apart."""
    for index, widget in enumerate(widgets):
        enter(widget, delay=start + min(index * step, STAGGER_MAX),
              rise=rise, duration=duration)


def pop(widget, delay=0.0, duration=SLOW, scale_from=0.6):
    """A springy scale-in for a single focal element (a success check)."""
    return enter(widget, delay=delay, rise=0, scale_from=scale_from,
                 duration=duration, transition=EASE_SPRING)


def slide_up(widget, distance, duration=SLOW, on_complete=None):
    """Bottom sheets: travel up `distance` px from below while fading in."""
    cancel(widget)
    if not enabled():
        widget.opacity = 1
        if on_complete is not None:
            on_complete()
        return None
    transform = _transform_for(widget)
    widget.opacity = 0
    if transform is not None:
        transform.dy = -distance
        Animation(dy=0, duration=duration, t=EASE_EMPHASIZED).start(transform)
    fade = Animation(opacity=1, duration=duration * 0.6, t=EASE_OUT)
    fade.bind(on_complete=lambda *_: _finish(widget, transform, on_complete))
    fade.start(widget)
    return fade


def fade(widget, to, duration=BASE, delay=0.0, on_complete=None):
    """Plain opacity change (scrims, labels swapping copy)."""
    Animation.cancel_all(widget, "opacity")
    if not enabled():
        widget.opacity = to
        if on_complete is not None:
            on_complete()
        return None
    animation = Animation(opacity=to, duration=duration, t=EASE_OUT)
    if delay:
        animation = Animation(duration=delay) + animation
    if on_complete is not None:
        animation.bind(on_complete=lambda *_: on_complete())
    animation.start(widget)
    return animation


# --- press feedback -------------------------------------------------------------------


def press_feedback(widget):
    """Dim a ButtonBehavior widget while it is held, and recover on
    release. Works relative to the widget's current opacity, so a control
    shown half-transparent while disabled keeps that look."""
    def _on_state(_widget, state):
        # Mid-entrance (at most ~0.5 s) the opacity belongs to the entrance:
        # dimming now would cancel it half-faded and keep that as "rest".
        if widget.disabled or getattr(widget, "_paynet_entering", False):
            return
        if state == "down":
            widget._paynet_rest_opacity = (
                getattr(widget, "_paynet_rest_opacity", None) or widget.opacity)
            target = widget._paynet_rest_opacity * PRESSED_OPACITY
            duration = FAST * 0.5
        else:
            target = getattr(widget, "_paynet_rest_opacity", None)
            if target is None:
                return
            widget._paynet_rest_opacity = None
            duration = FAST * 1.6
        Animation.cancel_all(widget, "opacity")
        if not enabled():
            widget.opacity = target
            return
        Animation(opacity=target, duration=duration, t=EASE_OUT).start(widget)

    widget.bind(state=_on_state)


# --- loops ------------------------------------------------------------------------------


class Loop(EventDispatcher):
    """A repeating 0 -> 1 progress value (the scanner's sweep line).
    Bind to `progress`; stop() when the owner goes away."""

    progress = NumericProperty(0)

    def __init__(self, period=2.2, transition="in_out_sine", bounce=True):
        super().__init__()
        self._period = period
        self._transition = transition
        self._bounce = bounce
        self._animation = None

    def start(self):
        self.stop()
        if not enabled():
            self.progress = 0.5
            return
        forward = Animation(progress=1, duration=self._period,
                            t=self._transition)
        if self._bounce:
            back = Animation(progress=0, duration=self._period,
                             t=self._transition)
            sequence = forward + back
        else:
            sequence = forward + Animation(progress=0, duration=0)
        sequence.repeat = True
        self._animation = sequence
        sequence.start(self)

    def stop(self):
        if self._animation is not None:
            self._animation.cancel(self)
            self._animation = None
