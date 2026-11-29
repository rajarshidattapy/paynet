# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Flowpay
# Feature 17: Android bindings for the injected platform seams.

"""pyjnius implementations of the device-only seams recorded across
MIGRATION.md: telephony (PhonePlatform for CallManager, TelephonyAdapter for
CallStateCoordinator), runtime-permission checks, SMS ingestion, vibration,
toast, payment-result notifications, and the install-receipt POST.

UNVERIFIED FROM DESKTOP by construction: nothing here imports off Android
(the package __init__ only builds Bindings when kivy.utils.platform ==
"android"), and the unit tests drive the logic through a mocked jnius.

Notes on the seams:
- Call-state listening uses TelephonyCallback on API 31+; on API 29-30
  (minSdk 29) PhoneStateListener is an abstract class pyjnius cannot
  subclass, so the adapter polls TelephonyManager.getCallState() at 4 Hz
  while registered (registration is refcounted to active payment windows).
- SMS ingestion needs a real BroadcastReceiver subclass, which pyjnius
  cannot express: two tiny Java sources ship under android-src/ (added via
  buildozer's android.add_src) and forward assembled messages into
  SmsBridgeListener, a PythonJavaClass interface implementation.
- The metrics POST uses urllib from the app process (INTERNET permission);
  parity with the Kotlin HttpURLConnection request is asserted by tests
  against a stubbed opener.
"""

from __future__ import annotations

import json
import logging
import threading
import time
import urllib.request
from typing import Callable, Optional

log = logging.getLogger("paynet.platform.android")

try:
    from jnius import PythonJavaClass, autoclass, java_method
    JNIUS_IMPORT_ERROR = None
except ImportError as error:  # desktop: bindings are never constructed
    autoclass = None
    JNIUS_IMPORT_ERROR = error

    class PythonJavaClass:  # import-time stand-in; never instantiated
        __javainterfaces__ = []
        __javacontext__ = "app"

    def java_method(*_a, **_k):
        def _wrap(fn):
            return fn
        return _wrap

from paynet.permissions import PermissionConstants  # noqa: E402
from paynet.telephony.call_manager import CALL_STATE_IDLE  # noqa: E402

CALL_STATE_POLL_S = 0.25
METRICS_TIMEOUT_S = 8  # InstallReporter.REQUEST_TIMEOUT_MS


def _activity():
    from android import mActivity  # type: ignore  # p4a runtime module
    return mActivity


def _context():
    return _activity().getApplicationContext()


def _version_sdk() -> int:
    return autoclass("android.os.Build$VERSION").SDK_INT


# ---------------------------------------------------------------------------
# Runtime permissions
# ---------------------------------------------------------------------------


class AndroidPermissionChecker:
    """ContextCompat.checkSelfPermission binding: answers the `checker`
    callable injected into PermissionManager and the MainActivityHelper /
    QR-scanner gates."""

    def __call__(self, permission: str) -> bool:
        ContextCompat = autoclass("androidx.core.content.ContextCompat")
        PackageManager = autoclass("android.content.pm.PackageManager")
        return (ContextCompat.checkSelfPermission(_context(), permission)
                == PackageManager.PERMISSION_GRANTED)


class AndroidPermissionRequester:
    """ActivityCompat.requestPermissions binding. Results return through the
    p4a activity callback registered by the app shell (feature 17 wiring);
    `on_result` receives the all-granted boolean, matching the Kotlin
    ActivityResultContracts.RequestMultiplePermissions aggregation."""

    def __init__(self, ui_runner: Optional[Callable[[Callable], None]] = None):
        self._ui_runner = ui_runner or self._run_on_android_ui_thread

    @staticmethod
    def _run_on_android_ui_thread(callback: Callable) -> None:
        # Kivy callbacks execute on SDL's render thread, while Android's
        # permission controller must be opened from the Activity/UI thread.
        # Some ColorOS versions abort inside HWUI instead of raising a useful
        # Java exception when requestPermissions is called off-thread.
        from android.runnable import run_on_ui_thread  # type: ignore
        run_on_ui_thread(callback)()

    def request(self, permissions, on_result: Callable[[bool], None]) -> None:
        from android.permissions import request_permissions  # type: ignore

        requested_permissions = list(permissions)

        def _on_request_permissions_result(_permissions, grant_results):
            on_result(bool(grant_results) and all(grant_results))

        # Use p4a's PermissionsCallback bridge rather than android.activity:
        # recent p4a versions expose only new-intent/activity-result events
        # there, so binding on_request_permissions_result raises and exits the
        # whole Kivy application. The supported permissions module owns the
        # Java callback and request-code lifecycle.
        self._ui_runner(lambda: request_permissions(
            requested_permissions, _on_request_permissions_result))

    def request_phone_permissions(self) -> None:
        """The phone group (CALL_PHONE, READ_PHONE_STATE, ANSWER_PHONE_CALLS,
        RECEIVE_SMS) requested together before dialling. The screens that
        call this take a no-argument callable and re-read the live grant state
        on the next tap, so the result is not forwarded."""
        from paynet.permissions import PermissionConstants
        self.request(PermissionConstants.PHONE_PERMISSIONS, lambda _granted: None)

    def request_phone_permissions_for_result(
            self, on_result: Callable[[bool], None]) -> None:
        """The phone group, with the all-granted result delivered on the
        Kivy thread (the QR scanner dials again once granted)."""
        from kivy.clock import Clock
        from paynet.permissions import PermissionConstants

        def _deliver(granted):
            Clock.schedule_once(lambda _dt: on_result(bool(granted)), 0)

        self.request(PermissionConstants.PHONE_PERMISSIONS, _deliver)

    def request_camera_permission(self, on_result: Callable[[bool], None]) -> None:
        """CAMERA for the live QR scanner. The grant result comes back on
        the Android UI thread; it is handed to `on_result` on the Kivy
        thread, which is where the camera must be opened."""
        from kivy.clock import Clock
        from paynet.permissions import CAMERA

        def _deliver(granted):
            Clock.schedule_once(lambda _dt: on_result(bool(granted)), 0)

        self.request([CAMERA], _deliver)


# ---------------------------------------------------------------------------
# Telephony
# ---------------------------------------------------------------------------


class _CallStateListener(PythonJavaClass):
    """Python side of android-src/.../PayNetCallStateCallback (API 31+).
    The Java class is the TelephonyCallback subclass Android requires; it
    forwards each call state here."""

    __javainterfaces__ = ["com/paynet/app/kivy/PayNetCallStateCallback$Listener"]
    __javacontext__ = "app"

    def __init__(self, on_state_change: Callable[[int], None]):
        super().__init__()
        self._on_state_change = on_state_change

    @java_method("(I)V")
    def onCallStateChanged(self, state):
        self._on_state_change(state)


class AndroidTelephonyAdapter:
    """TelephonyAdapter for CallStateCoordinator: register/unregister/
    current_state over TelephonyManager. API 31+ uses
    registerTelephonyCallback; below that a 4 Hz poll of getCallState(),
    because pyjnius cannot subclass the abstract PhoneStateListener."""

    def __init__(self):
        self._manager = _context().getSystemService(
            autoclass("android.content.Context").TELEPHONY_SERVICE)
        self._listener = None
        self._callback = None
        self._poll_thread = None
        self._polling = threading.Event()
        # Resolved here, on the main thread: app classes are not visible to
        # FindClass from other threads.
        self._callback_class = (
            autoclass("com.paynet.app.kivy.PayNetCallStateCallback")
            if _version_sdk() >= 31 else None)

    def register(self, on_state_change: Callable[[int], None]) -> None:
        if self._callback_class is not None:
            # Keep both alive while registered: the Java callback holds the
            # Python listener only through the JNI proxy.
            self._listener = _CallStateListener(on_state_change)
            self._callback = self._callback_class(self._listener)
            executor = _context().getMainExecutor()
            self._manager.registerTelephonyCallback(executor, self._callback)
            return
        # API 29-30 fallback: poll while registered.
        self._polling.set()

        def _poll():
            last = None
            while self._polling.is_set():
                state = self._manager.getCallState()
                if state != last:
                    last = state
                    on_state_change(state)
                time.sleep(CALL_STATE_POLL_S)

        self._poll_thread = threading.Thread(target=_poll, daemon=True)
        self._poll_thread.start()

    def unregister(self) -> None:
        self._polling.clear()
        if self._poll_thread is not None:
            self._poll_thread.join(timeout=1.0)
            self._poll_thread = None
        if self._callback is not None:
            self._manager.unregisterTelephonyCallback(self._callback)
            self._callback = None
        self._listener = None

    def current_state(self) -> int:
        try:
            return self._manager.getCallState()
        except Exception:
            return CALL_STATE_IDLE


class AndroidPhonePlatform:
    """PhonePlatform for CallManager: calls, audio routing and Telecom
    end-call over the real services. `start_call` never fires without the
    CALL_PHONE grant, mirroring the Kotlin SecurityException guard."""

    def __init__(self, checker: Optional[Callable[[str], bool]] = None):
        self._context = _context()
        self._checker = checker or AndroidPermissionChecker()
        Context = autoclass("android.content.Context")
        self._telephony = self._context.getSystemService(Context.TELEPHONY_SERVICE)
        self._audio = self._context.getSystemService(Context.AUDIO_SERVICE)

    # -- calls -------------------------------------------------------------

    def has_permission(self, permission: str) -> bool:
        return bool(self._checker(permission))

    def start_call(self, uri: str) -> None:
        Intent = autoclass("android.content.Intent")
        Uri = autoclass("android.net.Uri")
        intent = Intent(Intent.ACTION_CALL, Uri.parse(uri))
        intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
        self._context.startActivity(intent)

    def telecom_end_call(self) -> bool:
        Context = autoclass("android.content.Context")
        telecom = self._context.getSystemService(Context.TELECOM_SERVICE)
        return bool(telecom.endCall())

    # -- state ---------------------------------------------------------------

    def listen_call_state(self, listener: Callable[[int], None]) -> None:
        # CallManager listens through CallStateCoordinator; direct platform
        # listens reuse the same adapter shape.
        self._direct_adapter = AndroidTelephonyAdapter()
        self._direct_adapter.register(listener)

    def unlisten_call_state(self, _listener: Callable[[int], None]) -> None:
        if getattr(self, "_direct_adapter", None) is not None:
            self._direct_adapter.unregister()
            self._direct_adapter = None

    def get_call_state(self) -> int:
        try:
            return self._telephony.getCallState()
        except Exception:
            return CALL_STATE_IDLE

    # -- audio ---------------------------------------------------------------

    def get_stream_volume(self, stream: int) -> int:
        return self._audio.getStreamVolume(stream)

    def set_stream_volume(self, stream: int, volume: int, flags: int) -> None:
        self._audio.setStreamVolume(stream, volume, flags)

    def get_mode(self) -> int:
        return self._audio.getMode()

    def set_mode(self, mode: int) -> None:
        self._audio.setMode(mode)

    def set_microphone_mute(self, muted: bool) -> None:
        self._audio.setMicrophoneMute(muted)

    def set_speakerphone_on(self, on: bool) -> None:
        self._audio.setSpeakerphoneOn(on)

    # -- ui ------------------------------------------------------------------

    def toast(self, message: str) -> None:
        android_toast(message)


def android_toast(message: str) -> None:
    """A platform Toast on the main thread (the `toast` injected seam)."""
    Toast = autoclass("android.widget.Toast")

    def _run(_dt):
        Toast.makeText(_context(), str(message), Toast.LENGTH_LONG).show()

    # The Kivy Clock lands the call on the main/UI thread.
    from kivy.clock import Clock
    Clock.schedule_once(_run, 0)


# ---------------------------------------------------------------------------
# Vibration
# ---------------------------------------------------------------------------


def android_vibrate() -> None:
    """CallOverlayService's success vibration (VIBRATOR_SERVICE; the legacy
    Vibrator API, matching the Kotlin caller)."""
    Context = autoclass("android.content.Context")
    vibrator = _context().getSystemService(Context.VIBRATOR_SERVICE)
    vibrator.vibrate(200)


# ---------------------------------------------------------------------------
# Notifications (PaymentResultNotifier's `post` seam)
# ---------------------------------------------------------------------------


class AndroidNotifier:
    """NotificationChannel + NotificationManager binding; best-effort by
    design: posting without the POST_NOTIFICATIONS grant is a silent no-op
    on Android 13+, matching the Kotlin caller's contract."""

    def __init__(self, channel_id: str, channel_name: str,
                 channel_description: str):
        self._channel_id = channel_id
        context = _context()
        if _version_sdk() >= 26:
            NotificationChannel = autoclass("android.app.NotificationChannel")
            NotificationManager = autoclass("android.app.NotificationManager")
            channel = NotificationChannel(
                channel_id, channel_name, NotificationManager.IMPORTANCE_HIGH)
            channel.setDescription(channel_description)
            context.getSystemService(
                autoclass("android.content.Context").NOTIFICATION_SERVICE
            ).createNotificationChannel(channel)
        self._context = context

    def post(self, notification_id: int, title: str, text: str) -> None:
        Builder = autoclass("android.app.Notification$Builder")
        builder = Builder(self._context, self._channel_id) if _version_sdk() >= 26 \
            else Builder(self._context)
        builder.setContentTitle(title)
        builder.setContentText(text)
        builder.setSmallIcon(
            autoclass("android.R$drawable").ic_dialog_info)
        builder.setAutoCancel(True)
        self._context.getSystemService(
            autoclass("android.content.Context").NOTIFICATION_SERVICE
        ).notify(notification_id, builder.build())


# ---------------------------------------------------------------------------
# Metrics POST (InstallReporter's `poster` seam)
# ---------------------------------------------------------------------------


def urllib_poster(url: str, payload: dict) -> Optional[dict]:
    """POST {installation_id, version} as JSON; returns the parsed response
    body on HTTP 200, None on any failure (the Kotlin IOException path:
    keep the ID, retry later). 8 s connect/read timeout, no redirects."""
    body = json.dumps(payload).encode("utf-8")
    request = urllib.request.Request(
        url, data=body, method="POST",
        headers={"Content-Type": "application/json",
                 "Content-Length": str(len(body))})

    class _NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *_a, **_k):
            return None

    opener = urllib.request.build_opener(_NoRedirect)
    try:
        with opener.open(request, timeout=METRICS_TIMEOUT_S) as response:
            if response.status != 200:
                return None
            return json.loads(response.read().decode("utf-8"))
    except Exception:
        return None


# ---------------------------------------------------------------------------
# SMS ingestion bridge (fed by android-src/ Java receiver)
# ---------------------------------------------------------------------------


class SmsBridgeListener(PythonJavaClass):
    """Registered on the Java PayNetSmsBridge; each assembled SMS goes to
    SimpleSMSReceiver.handle_sms. Runs on the receiver's background thread,
    matching the Kotlin goAsync/Dispatchers.IO shape."""

    __javainterfaces__ = ["com/paynet/app/kivy/PayNetSmsBridge$Listener"]
    __javacontext__ = "app"

    def __init__(self, handle_sms: Callable[[Optional[str], str], bool]):
        super().__init__()
        self._handle_sms = handle_sms

    @java_method("(Ljava/lang/String;Ljava/lang/String;)V")
    def onSms(self, sender, body):
        self._handle_sms(sender, body)


def register_sms_bridge(handle_sms: Callable[[Optional[str], str], bool]) -> None:
    bridge = autoclass("com.paynet.app.kivy.PayNetSmsBridge")
    bridge.setListener(SmsBridgeListener(handle_sms))


# ---------------------------------------------------------------------------
# Gallery QR decode (QRScannerController's decode_gallery_image seam)
# ---------------------------------------------------------------------------


def zxing_decode_gallery_image(uri_string: str) -> Optional[str]:
    """Decode a picked image through the Java helper
    (android-src/.../PayNetQrDecoder): BitmapFactory with downsampling to
    2048 px, ARGB pixels into RGBLuminanceSource, ZXing with an inverted
    retry. Returns the decoded text, None when the image holds no QR, and
    raises when the image cannot be opened."""
    decoder = autoclass("com.paynet.app.kivy.PayNetQrDecoder")
    text = decoder.decodeImageUri(_context(), uri_string)
    return None if text is None else str(text)


REQUEST_CODE_PICK_QR_IMAGE = 0x5152


class AndroidGalleryPicker:
    """Opens the system image picker (ACTION_GET_CONTENT, image/*) and hands
    the chosen content:// URI — or None when the user backs out — to the
    callback on the Kivy thread. The picker grants a one-shot read on the
    single chosen image, so no storage permission is needed."""

    def __init__(self):
        self._callback = None
        self._bound = False

    def pick(self, on_result: Callable[[Optional[str]], None]) -> None:
        """Raises when no picker can be opened."""
        if not self._bound:
            from android import activity  # type: ignore  # p4a runtime
            activity.bind(on_activity_result=self._on_activity_result)
            self._bound = True
        Intent = autoclass("android.content.Intent")
        intent = Intent(Intent.ACTION_GET_CONTENT)
        intent.setType("image/*")
        intent.addCategory(Intent.CATEGORY_OPENABLE)
        self._callback = on_result
        try:
            _activity().startActivityForResult(
                intent, REQUEST_CODE_PICK_QR_IMAGE)
        except Exception:
            self._callback = None
            raise

    def _on_activity_result(self, request_code, result_code, data):
        if request_code != REQUEST_CODE_PICK_QR_IMAGE:
            return
        callback, self._callback = self._callback, None
        if callback is None:
            return
        uri = None
        try:
            RESULT_OK = autoclass("android.app.Activity").RESULT_OK
            if result_code == RESULT_OK and data is not None:
                picked = data.getData()
                if picked is not None:
                    uri = str(picked.toString())
        except Exception:
            log.exception("Could not read the picked image URI")
        # Activity results arrive on the Android UI thread.
        from kivy.clock import Clock
        Clock.schedule_once(lambda _dt: callback(uri), 0)


# ---------------------------------------------------------------------------
# Live QR camera (QRScannerScreen's camera seam)
# ---------------------------------------------------------------------------


def _guard_preview_callback(camera) -> None:
    """Kivy's onPreviewFrame runs on Android's main thread and touches the
    camera object; a frame landing while the scanner releases the camera
    raises there, and an exception escaping a Java callback aborts the
    app. Swallow it: a dropped frame is harmless."""
    preview_cb = getattr(camera, "_preview_cb", None)
    original = getattr(preview_cb, "_callback", None)
    if not callable(original):
        return

    def _safe(data, android_camera):
        try:
            original(data, android_camera)
        except Exception:
            pass

    preview_cb._callback = _safe


class AndroidQrCamera:
    """The back camera for the live QR scanner, over Kivy's Android camera
    provider (android.hardware.Camera rendered into a GL texture, NV21
    preview frames kept in a double buffer).

    The scanner screen draws ``texture`` rotated by ``rotation`` degrees
    clockwise; a background loop pulls frames with ``grab_frame`` and
    decodes them with ``decode_frame``. Must be opened only after the
    CAMERA runtime permission is granted."""

    _size_cache = {}

    def __init__(self):
        self._camera = None
        self._lock = threading.Lock()
        self.rotation = 90
        self.resolution = (0, 0)
        self._decoder = None

    # -- lifecycle ------------------------------------------------------------

    def open(self, on_frame: Callable[[], None]) -> None:
        """Open and start the preview (Kivy thread). ``on_frame`` fires on
        the Kivy thread each time the preview texture has a new frame."""
        from kivy.core.camera import Camera as CoreCamera
        from paynet.qr.live import pick_preview_size

        if CoreCamera is None:
            raise RuntimeError("Kivy has no Android camera provider")
        if self._decoder is None:
            # Resolve app classes here: FindClass from the scan worker thread
            # would not see the APK's class loader.
            self._decoder = autoclass("com.paynet.app.kivy.PayNetQrDecoder")
        index, orientation = self._back_camera()
        size = self._size_cache.get(index)
        if size is None:
            size = pick_preview_size(self._supported_sizes(index))
            self._size_cache[index] = size
        camera = CoreCamera(index=index, resolution=size, stopped=True)
        _guard_preview_callback(camera)
        camera.bind(on_texture=lambda *_: on_frame())
        camera.start()
        with self._lock:
            self._camera = camera
            self.rotation = orientation
            self.resolution = size

    def close(self) -> None:
        with self._lock:
            camera, self._camera = self._camera, None
        if camera is None:
            return
        try:
            camera.stop()
        except Exception:
            log.exception("Camera stop failed")
        release = getattr(camera, "_release_camera", None)
        if callable(release):
            try:
                release()
            except Exception:
                log.exception("Camera release failed")

    @property
    def is_open(self) -> bool:
        return self._camera is not None

    @property
    def texture(self):
        camera = self._camera
        return None if camera is None else camera.texture

    # -- frames (any thread) --------------------------------------------------

    def grab_frame(self):
        """The newest NV21 preview frame as (bytes, width, height), or None
        before the first frame / after close."""
        with self._lock:
            camera = self._camera
            if camera is None:
                return None
            data = camera.grab_frame()
            width, height = self.resolution
        if not data:
            return None
        return (data, width, height)

    def decode_frame(self, frame) -> Optional[str]:
        decoder = self._decoder
        if decoder is None:
            return None
        data, width, height = frame
        text = decoder.decodeNv21(data, width, height)
        return None if text is None else str(text)

    @staticmethod
    def detach_thread() -> None:
        """Detach a worker thread from the JVM before it exits."""
        try:
            from jnius import detach
            detach()
        except Exception:
            pass

    # -- torch ------------------------------------------------------------------

    def set_torch(self, on: bool) -> bool:
        """Returns whether the torch is now in the requested state."""
        with self._lock:
            camera = self._camera
            android_camera = getattr(camera, "_android_camera", None)
            if android_camera is None:
                return False
            try:
                params = android_camera.getParameters()
                modes = params.getSupportedFlashModes()
                if modes is None or not modes.contains("torch"):
                    return False
                params.setFlashMode("torch" if on else "off")
                android_camera.setParameters(params)
                return True
            except Exception:
                log.exception("Torch toggle failed")
                return False

    # -- helpers ------------------------------------------------------------------

    @staticmethod
    def _back_camera():
        """(index, sensor orientation) of the first back-facing camera,
        falling back to camera 0."""
        Camera = autoclass("android.hardware.Camera")
        CameraInfo = autoclass("android.hardware.Camera$CameraInfo")
        fallback = None
        for index in range(Camera.getNumberOfCameras()):
            info = CameraInfo()
            Camera.getCameraInfo(index, info)
            if info.facing == CameraInfo.CAMERA_FACING_BACK:
                return index, int(info.orientation)
            if fallback is None:
                fallback = (index, int(info.orientation))
        if fallback is None:
            raise RuntimeError("This phone has no camera")
        return fallback

    @staticmethod
    def _supported_sizes(index):
        Camera = autoclass("android.hardware.Camera")
        probe = Camera.open(index)
        try:
            sizes = probe.getParameters().getSupportedPreviewSizes()
            return [(int(sizes.get(i).width), int(sizes.get(i).height))
                    for i in range(sizes.size())]
        finally:
            probe.release()


# ---------------------------------------------------------------------------
# Composition
# ---------------------------------------------------------------------------


class Bindings:
    """The full binding set the app shell wires into the injected seams when
    running on Android. Construction is lazy: no Java class is touched until
    first use, so importing this module is always safe."""

    def __init__(self):
        self.permission_checker = AndroidPermissionChecker()
        self.permission_requester = AndroidPermissionRequester()
        self.phone_platform = AndroidPhonePlatform(self.permission_checker)
        self.telephony_adapter = AndroidTelephonyAdapter()
        self.vibrate = android_vibrate
        self.toast = android_toast
        self.notifier = AndroidNotifier(
            "payment_results", "Payment results",
            "The outcome of each payment — success, failure, or needs checking")
        self.metrics_poster = urllib_poster
        self.register_sms_bridge = register_sms_bridge
        self.decode_gallery_image = zxing_decode_gallery_image
        self.gallery_picker = AndroidGalleryPicker()
        self.qr_camera_factory = AndroidQrCamera
        self.can_draw_overlays = self._can_draw_overlays

    @staticmethod
    def _can_draw_overlays() -> bool:
        Settings = autoclass("android.provider.Settings")
        return bool(Settings.canDrawOverlays(_context()))

    def overlay_settings_intent(self):
        """ACTION_MANAGE_OVERLAY_PERMISSION for this package, or None when
        already granted (PermissionManager.overlay_permission_settings_intent)."""
        if self.can_draw_overlays():
            return None
        Intent = autoclass("android.content.Intent")
        Uri = autoclass("android.net.Uri")
        Settings = autoclass("android.provider.Settings")
        intent = Intent(Settings.ACTION_MANAGE_OVERLAY_PERMISSION,
                        Uri.parse("package:" + _context().getPackageName()))
        intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
        return intent

    def phone_permissions(self):
        return list(PermissionConstants.PHONE_PERMISSIONS)
