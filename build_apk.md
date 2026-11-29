# Build and install the latest APK

```powershell
.\scripts\android\build-and-install.ps1
```

After the first successful setup, skip the dependency setup step:

```powershell
.\scripts\android\build-and-install.ps1 -SkipSetup
```

Build the APK without installing it on a USB-connected phone:

```powershell
.\scripts\android\build-and-install.ps1 -SkipSetup -NoInstall
```

