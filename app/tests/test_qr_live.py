# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Flowpay

"""Live QR camera scanning: preview-size choice, the frame loop, and the
scanner screen's camera lifecycle (permission, open/close around payments,
torch, payee details). Pure widget construction — no window is opened."""

import os

os.environ.setdefault("KIVY_NO_ARGS", "1")

from paynet.qr.live import (  # noqa: E402
    FALLBACK_PREVIEW,
    LiveQrScanner,
    pick_preview_size,
)
from paynet.qr.parser import UPIData  # noqa: E402
from tests.test_qr_scanner import FakeSessionManager  # noqa: E402

GOOD_QR = "upi://pay?pa=kirana@okhdfcbank&pn=Kirana%20Store&am=240.50"


# -- preview size ----------------------------------------------------------------


def test_pick_preview_size_prefers_720p():
    sizes = [(1920, 1080), (1280, 720), (640, 480), (320, 240)]
    assert pick_preview_size(sizes) == (1280, 720)


def test_pick_preview_size_closest_pixel_count():
    assert pick_preview_size([(1920, 1080), (800, 600)]) == (800, 600)
    assert pick_preview_size([(1920, 1080), (640, 480)]) == (640, 480)


def test_pick_preview_size_ignores_tiny_sizes_when_possible():
    assert pick_preview_size([(352, 288), (2592, 1944)]) == (2592, 1944)
    assert pick_preview_size([(352, 288), (176, 144)]) == (352, 288)


def test_pick_preview_size_fallback():
    assert pick_preview_size([]) == FALLBACK_PREVIEW


# -- scan loop ---------------------------------------------------------------------


class FakeCamera:
    def __init__(self, frames=None, decoded=None, torch=True):
        self.frames = list(frames or [])
        self.decoded = decoded or {}
        self.is_open = False
        self.opened = 0
        self.closed = 0
        self.torch = None
        self.has_torch = torch
        self.fail_open = False
        self.rotation = 90
        self.resolution = (1280, 720)
        self.texture = None
        self.on_frame = None

    def open(self, on_frame):
        if self.fail_open:
            raise RuntimeError("camera busy")
        self.is_open = True
        self.opened += 1
        self.on_frame = on_frame

    def close(self):
        self.is_open = False
        self.closed += 1

    def grab_frame(self):
        return self.frames.pop(0) if self.frames else None

    def decode_frame(self, frame):
        return self.decoded.get(frame)

    def set_torch(self, on):
        if not self.has_torch:
            return False
        self.torch = on
        return True


def _immediate(fn):
    fn()


def test_scan_once_delivers_detection_on_ui_thread():
    seen, scheduled = [], []
    camera = FakeCamera(frames=["f1"], decoded={"f1": GOOD_QR})
    live = LiveQrScanner(camera, seen.append, schedule=scheduled.append)
    live._active.set()
    assert live.scan_once() == GOOD_QR
    assert seen == []  # not delivered off the UI thread
    scheduled.pop()()
    assert seen == [GOOD_QR]


def test_scan_once_latches_until_rearm():
    seen = []
    camera = FakeCamera(frames=["a", "b"], decoded={"a": "one", "b": "two"})
    live = LiveQrScanner(camera, seen.append, schedule=_immediate)
    live._active.set()
    assert live.scan_once() == "one"
    assert live.scan_once() is None  # still processing "one"
    camera.frames = ["b"]
    live.rearm()
    assert live.scan_once() == "two"
    assert seen == ["one", "two"]


def test_scan_once_without_frame_or_code():
    live = LiveQrScanner(FakeCamera(frames=["x"]), lambda t: None,
                         schedule=_immediate)
    live._active.set()
    assert live.scan_once() is None  # frame with no QR
    assert live.scan_once() is None  # no frame yet


def test_detection_after_pause_is_dropped_and_rearmed():
    seen = []
    camera = FakeCamera(frames=["a", "a"], decoded={"a": "one"})
    live = LiveQrScanner(camera, seen.append, schedule=_immediate,
                         clock=iter(range(0, 100000, 5000)).__next__)
    live.pause()
    live.scan_once()
    assert seen == []
    live._active.set()
    assert live.scan_once() == "one"
    assert seen == ["one"]


def test_thread_start_and_shutdown():
    camera = FakeCamera()
    detached = []
    camera.detach_thread = lambda: detached.append(True)
    live = LiveQrScanner(camera, lambda t: None, schedule=_immediate,
                         interval_s=0.01)
    live.start()
    assert live.is_active
    live.shutdown()
    assert not live.is_active
    assert detached == [True]


# -- scanner screen ----------------------------------------------------------------


def _screen(camera, permitted=True, request=None):
    from paynet.ui.qr_scanner import QRScannerScreen

    screen = QRScannerScreen(
        FakeSessionManager(), camera=camera,
        has_camera_permission=lambda: permitted,
        request_camera_permission=request,
        dial=lambda uri: True, has_call_permission=lambda: True,
        name="qr_scanner")
    # Keep the background thread out of widget tests.
    screen._live.start = lambda: screen._live._active.set()
    return screen


def test_screen_opens_camera_on_enter_and_closes_on_dispose():
    camera = FakeCamera()
    screen = _screen(camera)
    screen.on_enter()
    assert camera.is_open and screen._live.is_active
    screen.dispose()
    assert not camera.is_open and not screen._live.is_active


def test_screen_requests_camera_permission_once():
    camera = FakeCamera()
    requests = []
    screen = _screen(camera, permitted=False, request=requests.append)
    screen.on_enter()
    assert len(requests) == 1 and not camera.is_open
    requests[0](False)
    assert screen._banner_visible
    assert "camera access" in screen._banner_body.text
    screen.resume_live_scanning()
    assert len(requests) == 1


def test_screen_opens_camera_after_permission_granted():
    camera = FakeCamera()
    state = {"granted": False}
    requests = []
    from paynet.ui.qr_scanner import QRScannerScreen

    screen = QRScannerScreen(
        FakeSessionManager(), camera=camera,
        has_camera_permission=lambda: state["granted"],
        request_camera_permission=requests.append, name="qr_scanner")
    screen._live.start = lambda: screen._live._active.set()
    screen.on_enter()
    state["granted"] = True
    requests[0](True)
    assert camera.is_open


def test_screen_camera_failure_shows_banner():
    camera = FakeCamera()
    camera.fail_open = True
    screen = _screen(camera)
    screen.on_enter()
    assert screen._banner_visible
    assert "could not start" in screen._banner_body.text


def test_valid_scan_releases_camera_and_shows_payee():
    camera = FakeCamera()
    screen = _screen(camera)
    screen.on_enter()
    screen._on_live_qr_detected(GOOD_QR)
    assert not camera.is_open
    assert screen._payee.opacity == 1
    assert "kirana@okhdfcbank" in screen._payee.text
    assert "Kirana Store" in screen._payee.text
    assert "240.50" in screen._payee.text


def test_invalid_scan_keeps_camera_running():
    camera = FakeCamera()
    screen = _screen(camera)
    screen.on_enter()
    screen._on_live_qr_detected("https://example.com")
    assert camera.is_open and screen._live.is_active
    assert screen._banner_visible


def test_pause_and_resume_release_and_reopen_camera():
    camera = FakeCamera()
    screen = _screen(camera)
    screen.on_enter()
    screen.controller.on_pause()
    assert not camera.is_open
    screen.controller.on_resume()
    assert camera.is_open and camera.opened == 2


def test_resume_during_payment_keeps_camera_closed():
    camera = FakeCamera()
    screen = _screen(camera)
    screen.on_enter()
    screen._on_live_qr_detected(GOOD_QR)
    screen.controller.on_pause()
    screen.controller.on_resume()
    assert not camera.is_open


def test_torch_toggles_through_camera():
    camera = FakeCamera()
    screen = _screen(camera)
    screen.on_enter()
    screen._flash_pressed()
    assert camera.torch is True and screen.is_flash_on
    screen._flash_pressed()
    assert camera.torch is False and not screen.is_flash_on


def test_torch_stays_off_without_flash_unit():
    camera = FakeCamera(torch=False)
    screen = _screen(camera)
    screen.on_enter()
    screen._flash_pressed()
    assert not screen.is_flash_on


def test_gallery_pick_releases_camera_and_reopens_after_bad_image():
    camera = FakeCamera()
    picks = []
    from paynet.ui.qr_scanner import QRScannerScreen

    screen = QRScannerScreen(
        FakeSessionManager(), camera=camera,
        pick_gallery_image=picks.append,
        decode_gallery_image=lambda uri: None, name="qr_scanner")
    screen._live.start = lambda: screen._live._active.set()
    screen.on_enter()
    screen._gallery_pressed()
    assert not camera.is_open and len(picks) == 1
    picks[0]("content://media/1")
    assert camera.is_open
    assert "No QR code" in screen._banner_body.text


def test_gallery_cancel_reopens_camera():
    camera = FakeCamera()
    picks = []
    from paynet.ui.qr_scanner import QRScannerScreen

    screen = QRScannerScreen(
        FakeSessionManager(), camera=camera,
        pick_gallery_image=picks.append, name="qr_scanner")
    screen._live.start = lambda: screen._live._active.set()
    screen.on_enter()
    screen._gallery_pressed()
    picks[0](None)
    assert camera.is_open


def test_show_payee_without_amount_or_name():
    screen = _screen(FakeCamera())
    screen.show_payee(UPIData(vpa="shop@okaxis", payee_name="", amount="",
                              transaction_note="", currency="INR"))
    assert "shop@okaxis" in screen._payee.text
    assert "Enter the amount" in screen._payee.text


def test_show_payee_escapes_markup():
    screen = _screen(FakeCamera())
    screen.show_payee(UPIData(vpa="shop@okaxis", payee_name="[b]Evil",
                              amount="", transaction_note="",
                              currency="INR"))
    assert "&bl;b&br;Evil" in screen._payee.text
