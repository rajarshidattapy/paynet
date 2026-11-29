# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Flowpay
# Buildozer packaging spec for the PayNet Kivy port (feature 17).
# Manifest parity target: app/src/main/AndroidManifest.xml in the Kotlin app
# (last present at commit de292ba).

[app]

# (str) Title of your application
title = PayNet

# (str) Package name — buildozer joins domain + name, so domain
# com.paynet.app + name sms gives the Kotlin applicationId com.paynet.app.sms
# (app/build.gradle.kts at commit de292ba).
package.name = sms

# (str) Package domain (needed for android/java packaging)
package.domain = com.paynet.app

# (str) Source code where the main.py lives
source.dir = .

# (list) Source files to include (empty = all)
source.include_exts = py,png,jpg,kv,atlas,json

# (list) Top-level directories kept out of the APK: tests, the dev render
# harness output, and build-time-only inputs (the p4a hook and the Java
# sources, which android.add_src below adds on its own).
source.exclude_dirs = tests, snapshot_failures, p4a, android-src, bin, .buildozer, .venv

# (list) Patterns kept out of the APK: the dev-only headless render scripts.
source.exclude_patterns = render_*.py

# (str) Application versioning (method 1)
# Android's package version must be numeric; Buildozer derives versionCode from
# these components, so a suffix such as "-sms" makes APK packaging fail.
version = 1.0.0

# (list) Application requirements
# Pin both the target interpreter and python-for-android's host interpreter.
# Without this, a current Ubuntu host selects Python 3.14, whose packaging
# environment is not yet compatible with this Buildozer/python-for-android
# toolchain. Keep the two versions equal (per python-for-android's docs).
# pyjnius powers the platform bindings in paynet/platform/android.py; pillow
# decodes gallery-picked QR images; zxing-cpp is NOT used (decode runs through
# the Android ZXing binding on device, injected on desktop).
requirements = python3==3.11.11,hostpython3==3.11.11,kivy,pyjnius,pillow

# (str) Supported orientation (one of landscape, sensorLandscape, portrait or all)
# Parity: the Kotlin QR/history/settings screens lock portrait.
orientation = portrait

# (bool) Indicate if the application should be fullscreen. SDL's Android
# windowed mode renders a black surface on the tested ColorOS device; use the
# normal fullscreen activity mode so Kivy owns a valid drawing surface.
fullscreen = 1

#
# Android specific
#

# (list) Permissions — parity with app/src/main/AndroidManifest.xml:
# INTERNET + ACCESS_NETWORK_STATE serve only the optional, one-time
# installation receipt (metrics/InstallReporter); ANSWER_PHONE_CALLS lets the
# in-call overlay's "End call" button hang up via TelecomManager.endCall();
# SYSTEM_ALERT_WINDOW is the call overlay; BROADCAST_SMS is declared on the
# receiver itself (see android.manifest.intent_filters / service below).
android.permissions = INTERNET,ACCESS_NETWORK_STATE,CALL_PHONE,READ_PHONE_STATE,ANSWER_PHONE_CALLS,CAMERA,MODIFY_AUDIO_SETTINGS,SYSTEM_ALERT_WINDOW,READ_CONTACTS,VIBRATE,RECEIVE_SMS,POST_NOTIFICATIONS

# (int) Minimum API required — parity with minSdk 29.
android.minapi = 29

# (int) Android API to use. Target API 36 triggers Android's newer window/inset
# lifecycle on this ColorOS device, which crashes the SDL2 bootstrap after
# launch. API 34 retains the supported Android 10 minimum while avoiding that
# broken lifecycle path.
android.api = 34

# (bool) Android logcat only print for your application (remove to see all)
#logcat_filters = *:S python:D

# (list) The Android archs to build for — parity with the Kotlin release
# scoping (arm64-v8a + armeabi-v7a; the audience is entry-level phones).
android.archs = arm64-v8a, armeabi-v7a

# (bool) AndroidX — ContextCompat/ActivityCompat permission APIs.
android.enable_androidx = True

# (list) Gradle dependencies. AndroidX Core provides ContextCompat and
# ActivityCompat, used by paynet.platform.android for runtime permissions;
# without it the app starts, then exits with ClassNotFoundException before its
# first screen is shown. ZXing core handles QR decoding.
android.gradle_dependencies = androidx.core:core:1.13.1,com.google.zxing:core:3.5.3

# (list) Java sources added to the build: the SMS_RECEIVED manifest receiver
# and its Python bridge (pyjnius cannot subclass BroadcastReceiver).
android.add_src = android-src

# (str) p4a hook: stock buildozer has no manifest key for a <receiver>
# element, so p4a/hook.py injects the receiver + service declarations into
# the generated AndroidManifest.xml (manifest parity with the Kotlin app).
p4a.hook = p4a/hook.py

# (str) The format used to package the app for release mode
# p4a.release = aab

# (bool) enables Android auto backup feature (Android API >=23)
android.backup_rules =

[buildozer]

# (int) Log level (0 = error only, 1 = info, 2 = debug (with command output))
log_level = 1

# (int) Display warning if buildozer is run as root (0 = False, 1 = True)
warn_on_root = 1
