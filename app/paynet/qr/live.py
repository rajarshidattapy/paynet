# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Flowpay

"""Live camera scanning loop for the QR scanner screen.

A background thread pulls the newest preview frame from the injected camera
a few times a second and runs it through QRCodeAnalyzer (duplicate cooldown,
processing latch, never-crash decode). Detections are handed to the UI
thread through ``schedule``; QRScannerController.process_qr_code decides what
to do with them.

The camera is duck-typed so the loop runs from the desktop tests:
``grab_frame() -> frame | None``, ``decode_frame(frame) -> str | None`` and an
optional ``detach_thread()`` called as the worker exits (pyjnius needs it).
"""

import logging
import threading

from paynet.qr.analyzer import QRCodeAnalyzer

log = logging.getLogger("paynet.qr.live")

# Preview size closest to this pixel count wins: enough detail for a QR at
# arm's length without making each decode slow.
PREFERRED_PREVIEW = (1280, 720)
# Below this short edge a printed QR has to be held very close.
MIN_PREVIEW_SHORT_EDGE = 480
FALLBACK_PREVIEW = (640, 480)
# Seconds between decode attempts.
SCAN_INTERVAL_S = 0.15


def pick_preview_size(sizes, preferred=PREFERRED_PREVIEW):
    """The supported (width, height) preview size closest in pixel count to
    ``preferred``, ignoring sizes too small to read a QR from a distance
    when bigger ones exist. Ties go to the larger size."""
    candidates = [(int(w), int(h)) for w, h in sizes if w > 0 and h > 0]
    if not candidates:
        return FALLBACK_PREVIEW
    usable = [s for s in candidates if min(s) >= MIN_PREVIEW_SHORT_EDGE]
    target = preferred[0] * preferred[1]
    return min(usable or candidates,
               key=lambda s: (abs(s[0] * s[1] - target), -s[0] * s[1]))


class LiveQrScanner:
    def __init__(self, camera, on_detected, schedule,
                 interval_s=SCAN_INTERVAL_S, clock=None):
        """on_detected(text) runs on the UI thread via schedule(fn)."""
        self._camera = camera
        self._on_detected = on_detected
        self._schedule = schedule
        self._interval_s = interval_s
        self._analyzer = QRCodeAnalyzer(
            self._detected, decode_source=camera.decode_frame, clock=clock)
        self._active = threading.Event()
        self._stopped = threading.Event()
        self._thread = None

    @property
    def is_active(self):
        return self._active.is_set()

    def start(self):
        """Begin (or resume) analysing frames with a fresh latch."""
        self._analyzer.reset_processing()
        self._active.set()
        if self._thread is None or not self._thread.is_alive():
            self._stopped.clear()
            self._thread = threading.Thread(
                target=self._run, name="paynet-qr-scan", daemon=True)
            self._thread.start()

    def pause(self):
        self._active.clear()

    def rearm(self):
        """Accept the next detection (the 2 s duplicate cooldown stays)."""
        self._analyzer.reset_processing()

    def shutdown(self):
        self._active.clear()
        self._stopped.set()
        thread, self._thread = self._thread, None
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=1.0)

    def scan_once(self):
        """One frame through the analyzer; returns the detected text."""
        frame = self._camera.grab_frame()
        if frame is None:
            return None
        return self._analyzer.analyze(frame)

    def _run(self):
        try:
            while not self._stopped.is_set():
                if self._active.is_set():
                    try:
                        self.scan_once()
                    except Exception:
                        log.exception("Live QR scan failed")
                self._stopped.wait(self._interval_s)
        finally:
            detach = getattr(self._camera, "detach_thread", None)
            if callable(detach):
                detach()

    def _detected(self, text):
        if not self._active.is_set():
            # Stopped between the decode and now: drop it and re-arm so the
            # next resume starts clean.
            self._analyzer.reset_processing()
            return
        self._schedule(lambda: self._deliver(text))

    def _deliver(self, text):
        if self._active.is_set():
            self._on_detected(text)
        else:
            self._analyzer.reset_processing()
