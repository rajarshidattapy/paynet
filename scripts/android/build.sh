#!/usr/bin/env bash
# Build the PayNet APK inside WSL (or on a Linux CI runner). Run as a normal
# user, not root.
#
#   build.sh <path to the repo>     e.g. build.sh /mnt/r/Paynet
#
# Environment:
#   PAYNET_BUILD_MODE  debug (default) or release. A release build is signed
#                      with the keystore named by P4A_RELEASE_KEYSTORE,
#                      P4A_RELEASE_KEYSTORE_PASSWD, P4A_RELEASE_KEYALIAS and
#                      P4A_RELEASE_KEYALIAS_PASSWD (buildozer's variables).
#   PAYNET_APK_OUT     where to write the APK (default <repo>/PayNet-latest.apk)
#
# The project is copied into the Linux filesystem first: builds on /mnt/<drive>
# are very slow and trip over file permissions. The APK is copied back to
# <repo>/PayNet-latest.apk. This stable, root-level name makes the newest
# phone-installable artifact easy to find after every successful build.
set -euo pipefail

SRC="${1:?usage: build.sh <wsl path to the repo>}"
WORK="$HOME/paynet-build"

[ -f "$SRC/app/buildozer.spec" ] || { echo "no app/buildozer.spec under $SRC" >&2; exit 1; }
[ "$(id -u)" -ne 0 ] || { echo "run as a normal user, not root" >&2; exit 1; }

MODE="${PAYNET_BUILD_MODE:-debug}"
case "$MODE" in
  debug) ;;
  release)
    # Never publish an unsigned or debug-signed release: an update signed
    # with a different key cannot be installed over the previous release.
    for var in P4A_RELEASE_KEYSTORE P4A_RELEASE_KEYSTORE_PASSWD                P4A_RELEASE_KEYALIAS P4A_RELEASE_KEYALIAS_PASSWD; do
      [ -n "${!var:-}" ] || { echo "release build needs $var" >&2; exit 1; }
    done
    [ -f "$P4A_RELEASE_KEYSTORE" ] || { echo "keystore not found: $P4A_RELEASE_KEYSTORE" >&2; exit 1; }
    ;;
  *) echo "PAYNET_BUILD_MODE must be debug or release, not $MODE" >&2; exit 1 ;;
esac

# --- Python 3.11 toolchain (the distro Python may be too new for buildozer) --
export PATH="$HOME/.local/bin:$PATH"
if ! command -v uv >/dev/null; then
  # Official uv installer (https://docs.astral.sh/uv/).
  curl -LsSf https://astral.sh/uv/install.sh | sh
fi
VENV="$HOME/buildozer-venv"
[ -x "$VENV/bin/python" ] || uv venv --python 3.11 "$VENV"
# uv venvs ship without pip, but buildozer shells out to `python -m pip`.
uv pip install --python "$VENV/bin/python" pip buildozer "cython<3" setuptools
# Same as `activate`. VIRTUAL_ENV matters: without it buildozer adds
# `pip install --user`, which pip refuses inside a venv.
export VIRTUAL_ENV="$VENV"
export PATH="$VENV/bin:$PATH"

# --- repair interrupted Android SDK downloads --------------------------------
# Buildozer 1.6 considers the SDK installed as soon as its directory exists.
# An interrupted initial download therefore leaves an empty/partial directory
# that causes the unhelpful "tools/bin/sdkmanager does not exist" error on
# every later build. Its command-line-tools archive installs this executable
# at tools/bin/sdkmanager, so remove only a cache that does not contain it and
# let Buildozer download a clean SDK on this run.
BUILDOZER_HOME_DIR="${BUILDOZER_HOME:-$HOME/.buildozer}"
SDK_DIR="$BUILDOZER_HOME_DIR/android/platform/android-sdk"
SDKMANAGER="$SDK_DIR/tools/bin/sdkmanager"
if [ -d "$SDK_DIR" ] && [ ! -x "$SDKMANAGER" ]; then
  echo "Removing incomplete Android SDK cache: $SDK_DIR"
  rm -rf -- "$SDK_DIR"
fi

# --- sync the project (keeps .buildozer and bin so rebuilds are incremental) -
mkdir -p "$WORK/app"
rsync -a --delete \
  --exclude '.buildozer/' --exclude 'bin/' --exclude '__pycache__/' \
  --exclude '.pytest_cache/' --exclude '.venv/' --exclude 'snapshot_failures/' \
  "$SRC/app/" "$WORK/app/"

# python-for-android reuses a generated distribution even when Android build
# settings change. That leaves old values (notably targetSdkVersion) in a new
# APK. Keep a fingerprint of the distribution-defining settings and recreate
# only that generated distribution when they change; compiled recipe caches
# remain intact for fast rebuilds.
P4A_STORAGE="$WORK/app/.buildozer/android/platform/build-arm64-v8a_armeabi-v7a"
P4A_DIST="$P4A_STORAGE/dists/sms"
P4A_CONFIG_STAMP="$WORK/.paynet-p4a-config.sha256"
P4A_CONFIG="$(awk -F= '/^(requirements|android\.minapi|android\.api|android\.archs|android\.enable_androidx|android\.gradle_dependencies|p4a\.hook)[[:space:]]*=/{gsub(/[[:space:]]/, "", $1); print $1 "=" $2}' "$WORK/app/buildozer.spec" | sha256sum | awk '{print $1}')"
if [ ! -f "$P4A_CONFIG_STAMP" ] || [ "$(cat "$P4A_CONFIG_STAMP")" != "$P4A_CONFIG" ]; then
  echo "Android build settings changed; removing generated distribution cache"
  rm -rf -- "$P4A_DIST"
  printf '%s\n' "$P4A_CONFIG" > "$P4A_CONFIG_STAMP"
fi

# python-for-android upgrades pip in this throwaway virtual environment during
# its pure-Python dependency stage. If a build is interrupted while pip is
# upgrading, it leaves mixed pip files behind and every retry fails before it
# can package the APK. Recreate only this disposable venv; all SDK, NDK,
# downloaded recipe, and compiled-native caches remain available for reuse.
P4A_VENV="$P4A_STORAGE/build/venv"
if [ -d "$P4A_VENV" ]; then
  echo "Removing stale python-for-android dependency venv"
  rm -rf -- "$P4A_VENV"
fi

# --- build -------------------------------------------------------------------
# Buildozer writes these values into its own environment after a build. Export
# the current spec values explicitly so a stale setting cannot override a
# later build during either p4a's create or packaging stage.
ANDROIDAPI="$(awk -F= '/^android\.api[[:space:]]*=/{gsub(/[[:space:]]/, "", $2); print $2; exit}' "$WORK/app/buildozer.spec")"
ANDROIDMINAPI="$(awk -F= '/^android\.minapi[[:space:]]*=/{gsub(/[[:space:]]/, "", $2); print $2; exit}' "$WORK/app/buildozer.spec")"
export ANDROIDAPI ANDROIDMINAPI
# The p4a hook is loaded only at APK packaging time, after distribution
# creation. Export this here so p4a's earlier temporary-venv pip upgrade is
# constrained too and cannot create a mixed/broken pip installation.
export PIP_CONSTRAINT="$WORK/app/p4a/pip-constraint.txt"
cd "$WORK/app"
# buildozer.spec sets android.accept_sdk_license, so no prompt can block a
# CI build.
buildozer -v android "$MODE"

# --- publish the newest APK back to the repository root --------------------
# Buildozer's output name contains implementation details and may change. Keep
# exactly one stable artifact at the repository root instead. Copy through a
# temporary file so an existing good APK is never replaced by a partial copy.
apk="$(find bin -maxdepth 1 -type f -name '*.apk' -printf '%T@ %p\n' | sort -nr | head -n 1 | cut -d' ' -f2-)"
[ -n "$apk" ] && [ -f "$apk" ] || { echo "build succeeded but no APK was produced" >&2; exit 1; }

if [ "$MODE" = release ]; then
  # Fail rather than publish an APK that is not signed with the release key.
  apksigner="$(find "${BUILDOZER_HOME:-$HOME/.buildozer}/android/platform/android-sdk/build-tools"                -name apksigner -type f | sort -V | tail -n 1)"
  [ -n "$apksigner" ] || { echo "apksigner not found in the Android SDK" >&2; exit 1; }
  "$apksigner" verify --print-certs "$apk"
fi

output="${PAYNET_APK_OUT:-$SRC/PayNet-latest.apk}"
temporary_output="$output.tmp"
cp -v "$apk" "$temporary_output"
mv -f "$temporary_output" "$output"
echo "APK: $output"
echo "build: done"
