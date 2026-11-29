# Releasing PayNet

Releases are automatic. Every push to `master` is counted, and once **5
commits** have landed since the last release, GitHub Actions
(`.github/workflows/release.yml`):

1. runs the full test suite (a failing test stops the release),
2. builds a signed release APK with buildozer,
3. tags the commit `vX.Y.Z` and publishes a GitHub Release with
   `PayNet-vX.Y.Z.apk` attached and the list of commits as release notes.

It shows up under **Releases** on the repository page. Nothing has to be
done by hand.

## Versions

Each release counts up from the previous tag: `v1.0.1`, `v1.0.2`, …,
`v1.0.99`, then `v1.1.0`. The version is written into the APK, so Android
always sees a newer release as an update. `scripts/release/plan_release.py`
holds the rules; run it locally to see what the next push would do:

```
python scripts/release/plan_release.py
```

## Releasing early

Actions → **Release APK** → **Run workflow**, tick *Release now*. That
releases as long as there is at least one commit since the last release.

## Signing key

Every release is signed with the same key, which is what lets a new APK
install over the previous one. The workflow reads it from these repository
secrets:

| Secret | Contents |
|---|---|
| `PAYNET_KEYSTORE_BASE64` | the keystore file, base64-encoded |
| `PAYNET_KEYSTORE_PASSWORD` | keystore password |
| `PAYNET_KEY_ALIAS` | key alias (`paynet`) |
| `PAYNET_KEY_PASSWORD` | key password |

The original keystore and its password live outside the repository, in
`%USERPROFILE%\.paynet-release\` on the maintainer's machine. **Back that
folder up somewhere safe.** If the key is lost, future releases can no longer
update installed copies; users would have to uninstall (losing their history)
and install again.

Release APKs and the local debug builds from
`scripts/android/build-and-install.ps1` are signed with different keys, so
a phone can't switch between them in place. Uninstall PayNet once when
switching between a local debug build and a release.
