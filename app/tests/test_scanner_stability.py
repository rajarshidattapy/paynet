# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Flowpay

"""Scanner stability on a phone: payment-state changes from background
threads must not touch the UI off the Kivy thread, scheduled steps must not
take the app down when they fail, the call-permission request must accept
its result callback, and Android's Back key must navigate rather than quit
PayNet."""

import os
from unittest import mock

os.environ.setdefault("KIVY_NO_ARGS", "1")

import pytest  # noqa: E402

from paynet import onboarding  # noqa: E402
from paynet import setup as setup_logic  # noqa: E402
from paynet.payment import state as ps  # noqa: E402
from paynet.qr.scanner import QRScannerController  # noqa: E402
from tests.test_qr_scanner import FakeSessionManager, FakeUi  # noqa: E402

GOOD_QR = "upi://pay?pa=kirana@okhdfcbank&pn=Kirana&am=10"


def _controller(run_on_ui):
    finished = []
    session = FakeSessionManager()
    controller = QRScannerController(
        FakeUi(), session, dial=lambda uri: True,
        has_call_permission=lambda: True, on_finish=finished.append,
        run_on_ui=run_on_ui)
    controller.on_created()
    return controller, session, finished


def test_session_end_closes_screen_through_the_ui_thread():
    posted = []
    controller, session, finished = _controller(posted.append)
    controller.process_qr_code(GOOD_QR)
    session.emit(ps.Timeout(ps.TimeoutType.BANK_VERIFICATION, "", "10", controller.qr_transaction_id))
    assert finished == []  # not closed on the emitting thread
    posted.pop()()
    assert finished == [0]


def test_deferred_close_after_screen_is_gone_is_ignored():
    posted = []
    controller, session, finished = _controller(posted.append)
    controller.process_qr_code(GOOD_QR)
    session.emit(ps.Timeout(ps.TimeoutType.BANK_VERIFICATION, "", "10", controller.qr_transaction_id))
    controller.on_destroy(is_finishing=True)
    posted.pop()()
    assert finished == []


def test_scheduled_step_failure_is_logged_not_raised():
    from paynet.ui.qr_scanner import _run_guarded

    def boom():
        raise RuntimeError("bang")

    _run_guarded(boom, "test")  # must not raise


def test_call_permission_request_takes_a_result_callback():
    from paynet.platform import android

    delivered = []
    requester = android.AndroidPermissionRequester(ui_runner=lambda fn: fn())
    with mock.patch.dict("sys.modules", {
            "android": mock.MagicMock(),
            "android.permissions": mock.MagicMock(
                request_permissions=lambda perms, cb: cb(perms, [True] * len(perms)))}), \
            mock.patch("kivy.clock.Clock.schedule_once",
                       lambda fn, _t=0: fn(0)):
        requester.request_phone_permissions_for_result(delivered.append)
    assert delivered == [True]


def test_preview_callback_errors_are_swallowed():
    from paynet.platform.android import _guard_preview_callback

    class Cb:
        def _callback(self, data, cam):
            raise AttributeError("camera released")

    camera = mock.MagicMock()
    camera._preview_cb = Cb()
    _guard_preview_callback(camera)
    camera._preview_cb._callback(b"", None)  # must not raise


def test_gear_glyph_has_teeth():
    from paynet.ui.home import _gear_outline
    points = _gear_outline(0, 0, 10, 7)
    assert len(points) == 8 * 4 * 2
    radii = {round((points[i] ** 2 + points[i + 1] ** 2) ** .5)
             for i in range(0, len(points), 2)}
    assert radii == {7, 10}


# -- Back key ---------------------------------------------------------------------------


@pytest.fixture
def app(tmp_path):
    from paynet.app import PayNetApp
    from paynet.db.settings import PrefsStore
    prefs = PrefsStore(str(tmp_path), "PayNetPrefs")
    prefs.put("setup_completed", True)
    prefs.put(setup_logic.KEY_UPI_ID, "me@okaxis")
    prefs.put("selected_bank", "bob")
    prefs.put("selected_primary_sim", "airtel")
    prefs.put(onboarding.APPEARANCE_COMPLETED, True)
    prefs.put(onboarding.WELCOME_COMPLETED, True)
    instance = PayNetApp(data_dir=str(tmp_path))
    instance.build()
    instance._move_to_background = mock.MagicMock()
    return instance


def test_back_key_is_always_consumed(app):
    assert app._on_keyboard(None, 27) is True
    assert app._on_keyboard(None, 13) is False


def test_back_from_scanner_returns_home(app):
    app._open_scanner()
    assert app.sm.current == "qr_scanner"
    app._handle_back()
    assert app.sm.current == "home"
    assert app._scanner is None


def test_back_during_scan_payment_ends_it(app):
    app._open_scanner()
    controller = app._scanner.controller
    controller._has_call_permission = lambda: True
    controller.process_qr_code(GOOD_QR)
    assert controller.qr_guide_visible
    app._handle_back()
    assert app.sm.current == "home"


@pytest.mark.parametrize("screen", ["settings", "history", "diagnostics"])
def test_back_from_inner_screens_goes_home(app, screen):
    app.sm.current = screen
    app._handle_back()
    assert app.sm.current == "home"


def test_back_on_home_backgrounds_instead_of_quitting(app):
    app.sm.current = "home"
    app._handle_back()
    app._move_to_background.assert_called_once()


def test_back_closes_pay_contact_first(app):
    app._open_pay_contact()
    app._handle_back()
    assert app._pay_contact is None
    app._move_to_background.assert_not_called()
