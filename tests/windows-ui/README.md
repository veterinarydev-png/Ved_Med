# Windows UI smoke tests (FlaUI)

This test project uses the published FlaUI 5.0.0 `FlaUI.UIA3` NuGet package to inspect the installed Vet med Tauri/Windows UI through Microsoft's UI Automation API.

It deliberately does not submit credentials or create/modify clinic records. The test launches the installed app and checks that the main window, product heading, and enabled Arabic login button are exposed to UI Automation.

Run on an interactive Windows desktop:

```powershell
dotnet run --project tests/windows-ui/FlaUI.Smoke.csproj -- "C:\Program Files\Vet med\vet-med.exe"
```

The executable name is resolved by the installer smoke script rather than hard-coded here.

FlaUI is MIT-licensed. It is a test-only dependency and is not bundled into the Vet med installer.
