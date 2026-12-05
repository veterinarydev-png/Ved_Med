using System.Diagnostics;
using FlaUI.Core;
using FlaUI.Core.AutomationElements;
using FlaUI.UIA3;

if (args.Length != 1 || !File.Exists(args[0]))
{
    Console.Error.WriteLine("Usage: FlaUI.Smoke.exe <installed-app-exe>");
    return 2;
}

var appPath = Path.GetFullPath(args[0]);
Console.WriteLine($"[INFO] Launching installed Vet med application: {appPath}");
Console.WriteLine($"[INFO] Interactive desktop: {Environment.UserInteractive}");

using var automation = new UIA3Automation();
using var app = Application.Launch(appPath);
app.WaitWhileMainHandleIsMissing();

var deadline = Stopwatch.StartNew();
Window? window = null;
AutomationElement? loginButton = null;
AutomationElement? productHeading = null;

while (deadline.Elapsed < TimeSpan.FromSeconds(40))
{
    try
    {
        window ??= app.GetMainWindow(automation);
        if (window is not null)
        {
            loginButton = window.FindFirstDescendant(cf => cf.ByName("تسجيل الدخول"));
            productHeading = window.FindFirstDescendant(cf => cf.ByName("Vet med"));
            if (loginButton is not null && productHeading is not null)
            {
                break;
            }
        }
    }
    catch (Exception ex)
    {
        Console.WriteLine($"[WAIT] UI tree not ready: {ex.Message}");
    }

    Thread.Sleep(500);
}

if (window is null)
{
    throw new InvalidOperationException("The installed application did not expose a main window through Windows UI Automation.");
}

Console.WriteLine($"[INFO] Window title: {window.Title}");

if (loginButton is null || productHeading is null)
{
    var visibleNames = window.FindAllDescendants()
        .Select(element => element.Name)
        .Where(name => !string.IsNullOrWhiteSpace(name))
        .Distinct()
        .Take(80);
    Console.Error.WriteLine("[FAIL] Could not locate expected login controls. Accessible names:");
    foreach (var name in visibleNames)
    {
        Console.Error.WriteLine($"  - {name}");
    }

    throw new InvalidOperationException(
        $"Login UI did not expose expected accessible elements within {deadline.Elapsed.TotalSeconds:F1}s. " +
        $"Heading found: {productHeading is not null}; login button found: {loginButton is not null}.");
}

if (!loginButton.IsEnabled)
{
    throw new InvalidOperationException("The login button is present but disabled on the initial login screen.");
}

Console.WriteLine("[PASS] Main window detected through UI Automation.");
Console.WriteLine("[PASS] Vet med heading is accessible.");
Console.WriteLine("[PASS] Arabic login button is accessible and enabled.");
Console.WriteLine("[PASS] Installed Windows UI smoke test completed.");

app.Close();
return 0;
