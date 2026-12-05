# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Flowpay

"""paynet/ui/motion.py and the UI that uses it: entrances leave nothing
behind once finished or cancelled, reduced motion applies end states at
once, press feedback restores the resting opacity, and the toast and home
rows render what they should."""

import os
import time

os.environ.setdefault("KIVY_NO_ARGS", "1")

import pytest  # noqa: E402
from kivy.animation import Animation  # noqa: E402
from kivy.uix.widget import Widget  # noqa: E402

from paynet import theme  # noqa: E402
from paynet.ui import motion  # noqa: E402


def _run_for(seconds):
    """Let real animations play: tick Kivy's clock for `seconds`."""
    from kivy.clock import Clock
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        time.sleep(0.01)
        Clock.tick()


@pytest.fixture
def motion_on():
    motion.set_enabled(True)
    yield
    motion.set_enabled(False)


def _instruction_count(widget):
    return (len(widget.canvas.before.children),
            len(widget.canvas.after.children))


def test_enter_installs_a_transform_and_removes_it_when_done(motion_on):
    widget = Widget()
    before = _instruction_count(widget)
    motion.enter(widget, rise=14)
    assert widget.opacity == 0
    assert widget._paynet_transform is not None
    assert _instruction_count(widget) != before
    Animation.stop_all(widget)  # completes: on_complete runs
    assert widget._paynet_transform is None
    assert _instruction_count(widget) == before


def test_cancel_leaves_widget_at_rest(motion_on):
    widget = Widget()
    before = _instruction_count(widget)
    motion.enter(widget, delay=0.5)
    motion.cancel(widget)
    assert getattr(widget, "_paynet_transform", None) is None
    assert _instruction_count(widget) == before


def test_leave_runs_on_complete(motion_on):
    widget = Widget()
    done = []
    motion.leave(widget, on_complete=lambda: done.append(True))
    _run_for(motion.FAST + 0.15)
    assert done == [True]
    assert widget.opacity == 0
    assert getattr(widget, "_paynet_transform", None) is None


def test_widgets_that_redraw_canvas_before_get_opacity_only(motion_on):
    widget = Widget()
    widget._paynet_no_transform = True
    motion.enter(widget, rise=20, scale_from=0.5)
    assert getattr(widget, "_paynet_transform", None) is None
    _run_for(motion.BASE + 0.15)
    assert widget.opacity == 1


def test_reduced_motion_applies_end_state_at_once():
    motion.set_enabled(False)
    widget = Widget()
    done = []
    motion.enter(widget, on_complete=lambda: done.append("in"))
    assert widget.opacity == 1 and done == ["in"]
    motion.leave(widget, on_complete=lambda: done.append("out"))
    assert widget.opacity == 0 and done == ["in", "out"]
    assert getattr(widget, "_paynet_transform", None) is None


def test_reduce_motion_env_switch(monkeypatch):
    monkeypatch.setenv("PAYNET_REDUCE_MOTION", "1")
    motion.set_enabled(None)
    try:
        assert motion.enabled() is False
    finally:
        motion.set_enabled(False)


def test_stagger_delays_grow_and_cap(motion_on):
    widgets = [Widget() for _ in range(20)]
    motion.stagger(widgets)
    assert all(w.opacity == 0 for w in widgets)
    # Capped: even the 20th row is fully in by STAGGER_MAX + one duration.
    _run_for(motion.STAGGER_MAX + motion.BASE + 0.2)
    assert all(w.opacity == 1 for w in widgets)
    assert all(getattr(w, "_paynet_transform", None) is None for w in widgets)


def test_press_feedback_dims_and_restores():
    from kivy.uix.button import Button
    motion.set_enabled(False)
    button = Button()
    motion.press_feedback(button)
    button.opacity = 0.5  # e.g. shown half-transparent while inactive
    button.state = "down"
    assert button.opacity == pytest.approx(0.5 * motion.PRESSED_OPACITY)
    button.state = "normal"
    assert button.opacity == 0.5


def test_press_feedback_ignores_disabled_controls():
    from kivy.uix.button import Button
    motion.set_enabled(False)
    button = Button(disabled=True)
    motion.press_feedback(button)
    button.state = "down"
    assert button.opacity == 1


def test_loop_start_stop(motion_on):
    loop = motion.Loop(period=0.5)
    loop.start()
    loop.stop()
    motion.set_enabled(False)
    loop.start()
    assert loop.progress == 0.5


# -- components ----------------------------------------------------------------------


def test_toast_sizes_to_text_and_sits_above_the_bottom():
    from kivy.metrics import dp
    from kivy.uix.floatlayout import FloatLayout
    from paynet.ui.toast import BOTTOM_MARGIN, Toast
    host = FloatLayout(size=(412, 892))
    gone = []
    toast = Toast("Phone call permission is required for USSD payments.",
                  on_gone=gone.append)
    host.add_widget(toast)
    toast.place((0, 0, 412, 892))
    assert toast.width <= 412 - dp(48) + 1
    assert toast.y == pytest.approx(dp(BOTTOM_MARGIN))
    assert toast.center_x == pytest.approx(206)
    # The label sits inside the pill (it used to sit at the screen corner).
    assert toast.collide_point(*toast.label.center)
    toast.show()
    toast.dismiss()
    assert gone == [toast] and toast.parent is None


def _payment(status, amount=240.0, confirmed=None):
    from paynet.db.models import PaymentDetails
    return PaymentDetails(id="1", phoneNumber="9123456780", amount=amount,
                          timestamp=int(time.time() * 1000), status=status,
                          recipientName="Kirana Store",
                          userConfirmed=confirmed)


def _labels(widget):
    from kivy.uix.label import Label
    return {w.text: w for w in widget.walk() if isinstance(w, Label)}


@pytest.mark.parametrize("status_name,text,tone", [
    ("COMPLETED", "Success", "STATUS_SUCCESS"),
    ("FAILED", "Failed", "STATUS_ERROR"),
    ("PENDING", "Awaiting your confirmation", "STATUS_WARNING"),
])
def test_home_payment_row_shows_amount_and_coloured_status(status_name, text,
                                                           tone):
    from paynet.db.models import PaymentStatus
    from paynet.ui.home import PaymentRow
    row = PaymentRow(_payment(getattr(PaymentStatus, status_name)))
    labels = _labels(row)
    assert "₹240.00" in labels
    assert labels[text].color == list(getattr(theme, tone))


def test_home_payment_row_user_confirmation_wins():
    from paynet.db.models import PaymentStatus
    from paynet.ui.home import PaymentRow
    labels = _labels(PaymentRow(_payment(PaymentStatus.PENDING,
                                         confirmed=True)))
    assert labels["Confirmed by you"].color == list(theme.STATUS_SUCCESS)


def test_scanner_waiting_labels_are_not_stretched_full_screen():
    from paynet.ui.qr_scanner import QRScannerScreen
    from tests.test_qr_scanner import FakeSessionManager
    screen = QRScannerScreen(FakeSessionManager(), name="qr_scanner")
    for label in (screen._status, screen._payee, screen._progress):
        assert label.size_hint == [None, None]


def test_scanner_banner_is_mostly_opaque():
    from paynet.ui.qr_scanner import BANNER_BG
    assert BANNER_BG[3] > 0.8


def test_press_during_entrance_does_not_freeze_half_faded(motion_on):
    from kivy.uix.button import Button
    button = Button()
    motion.press_feedback(button)
    motion.enter(button, rise=10)
    _run_for(0.05)
    button.state = "down"
    button.state = "normal"
    _run_for(motion.BASE + 0.2)
    assert button.opacity == 1
    assert getattr(button, "_paynet_transform", None) is None
