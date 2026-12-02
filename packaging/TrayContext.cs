using System;
using System.Diagnostics;
using System.Drawing;
using System.Globalization;
using System.IO;
using System.Net.Http;
using System.Reflection;
using System.Security;
using System.Text;
using System.Threading;
using System.Windows.Forms;
using Microsoft.Win32;

internal sealed class TrayContext : ApplicationContext
{
    private const string RunKey = @"Software\Microsoft\Windows\CurrentVersion\Run";
    private const string RunName = "SC Cockpit";
    private readonly string root;
    private readonly EventWaitHandle activate;
    private readonly NotifyIcon tray = new NotifyIcon();
    private readonly ContextMenuStrip menu = new ContextMenuStrip();
    private readonly ToolStripMenuItem status = new ToolStripMenuItem();
    private readonly ToolStripMenuItem startup = new ToolStripMenuItem("Start with Windows");
    private readonly ToolStripMenuItem updates = new ToolStripMenuItem("Check for updates…");
    private readonly CancellationTokenSource updateLifetime = new CancellationTokenSource();
    private DateTime nextUpdateCheck = DateTime.UtcNow.AddSeconds(5);
    private Updates.Release available;
    private bool checkingUpdate;
    private readonly ToolStripMenuItem mode = new ToolStripMenuItem();
    private readonly System.Windows.Forms.Timer timer = new System.Windows.Forms.Timer();
    private readonly Icon icon;
    private Process reader;
    private string game;
    private DateTime buildStamp;
    private DateTime nextDiscovery;
    private bool demo, openPending, stopping, quitting;
    private string openPath = "/";
    private volatile string readerStatus = "Starting reader";
    private volatile string lastError;
    private volatile int port;
    private int preferredPort;

    internal TrayContext(string root, EventWaitHandle activate, bool background, bool demo)
    {
        this.root = root;
        this.activate = activate;
        this.demo = demo;
        game = demo ? null : Launcher.FindGame();
        openPending = !background;

        using (var stream = Assembly.GetExecutingAssembly().GetManifestResourceStream("SC.Cockpit.Icon"))
        using (var image = new Icon(stream, SystemInformation.SmallIconSize))
            icon = (Icon)image.Clone();
        status.Enabled = false;
        menu.Items.Add(status);
        menu.Items.Add("Open dashboard", null, delegate { OpenDashboard(); });
        menu.Items.Add("Share dashboard on local network…", null, delegate { OpenDashboard("/share"); });
        menu.Items.Add("Locate game…", null, delegate { SelectGame(); });
        menu.Items.Add(mode);
        mode.Click += delegate { if (!stopping) SwitchReader(!demo, demo ? Launcher.FindGame() : null); };
        menu.Items.Add("Restart reader", null, delegate { if (!stopping) RestartReader(); });
        menu.Items.Add(new ToolStripSeparator());
        menu.Items.Add(updates);
        updates.ToolTipText = "Installed version " + Updates.InstalledVersion;
        updates.Click += delegate { CheckUpdates(true); };
        menu.Items.Add(startup);
        startup.Click += delegate { ToggleStartup(); };
        menu.Opening += delegate {
            try
            {
                using (var key = Registry.CurrentUser.OpenSubKey(RunKey))
                    startup.Checked = key != null && string.Equals(key.GetValue(RunName) as string, StartupCommand(),
                                                                  StringComparison.OrdinalIgnoreCase);
                startup.Enabled = true;
            }
            catch (SecurityException) { startup.Enabled = false; }
            catch (UnauthorizedAccessException) { startup.Enabled = false; }
            catch (IOException) { startup.Enabled = false; }
            mode.Text = demo ? "Use live telemetry" : "Use demo telemetry";
            status.ToolTipText = lastError ?? "";
            startup.ToolTipText = "Start quietly when you sign in to Windows";
        };
        menu.Items.Add("Quit SC Cockpit", null, delegate { Quit(); });
        tray.Icon = icon;
        tray.ContextMenuStrip = menu;
        tray.DoubleClick += delegate { OpenDashboard(); };
        tray.Text = "SC Cockpit · Starting";
        tray.Visible = true;
        timer.Interval = 500;
        timer.Tick += delegate { Tick(); };
        StartReader();
        timer.Start();
    }

    private static string StartupCommand()
    {
        return "\"" + Application.ExecutablePath + "\" --background";
    }

    private void ToggleStartup()
    {
        try
        {
            using (var key = Registry.CurrentUser.CreateSubKey(RunKey))
            {
                if (startup.Checked) key.DeleteValue(RunName, false);
                else key.SetValue(RunName, StartupCommand(), RegistryValueKind.String);
            }
        }
        catch (Exception ex) { ShowError(ex.Message); }
    }

    private void ShowError(string text)
    {
        MessageBox.Show(text, "SC Cockpit", MessageBoxButtons.OK, MessageBoxIcon.Error);
    }

    private async void CheckUpdates(bool requested)
    {
        if (checkingUpdate || quitting) return;
        checkingUpdate = true;
        nextUpdateCheck = DateTime.UtcNow.AddDays(1);
        updates.Enabled = false;
        updates.Text = "Checking for updates…";
        try
        {
            using (HttpClient client = Updates.Client())
            {
                var release = await Updates.Latest(client, updateLifetime.Token);
                var asset = Updates.Select(release, Updates.InstalledVersion);
                if (quitting) return;
                bool newlyAvailable = available == null || available.Tag != release.Tag;
                available = asset == null ? null : release;
                if (asset == null)
                {
                    if (requested) MessageBox.Show("Installed: " + Updates.InstalledVersion +
                        "\nLatest stable release: " + release.Tag + "\nYou are up to date.",
                        "SC Cockpit updates", MessageBoxButtons.OK, MessageBoxIcon.Information);
                    return;
                }
                if (!requested)
                {
                    if (newlyAvailable) tray.ShowBalloonTip(8000, "SC Cockpit update available",
                        "Choose Download " + release.Tag + " in the tray menu.", ToolTipIcon.Info);
                    return;
                }
                if (MessageBox.Show("Download " + asset.Name + " from the GitHub release " + release.Tag +
                    "?\nInstalled: " + Updates.InstalledVersion, "SC Cockpit updates",
                    MessageBoxButtons.YesNo, MessageBoxIcon.Question) != DialogResult.Yes) return;

                updates.Text = "Downloading " + release.Tag + "…";
                string folder = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
                                             "SC-Cockpit", "updates");
                string file;
                using (var timeout = CancellationTokenSource.CreateLinkedTokenSource(updateLifetime.Token))
                {
                    timeout.CancelAfter(TimeSpan.FromMinutes(10));
                    file = await Updates.Download(client, release, Updates.InstalledVersion, folder, timeout.Token);
                }
                if (quitting) return;
                string install = asset.Name.EndsWith(".zip") ? "Extract the ZIP into your app folder." :
                    "Replace your current EXE with the downloaded file, keeping its original location and name.";
                MessageBox.Show("Verified download saved to\n" + file + "\n\nTo install, quit SC Cockpit. " +
                    install + " Then start the updated app.", "SC Cockpit updates", MessageBoxButtons.OK,
                    MessageBoxIcon.Information);
                Process.Start("explorer.exe", "/select,\"" + file + "\"");
            }
        }
        catch (Exception ex)
        {
            if (requested && !quitting) ShowError("Update check or download failed. " + ex.Message);
        }
        finally
        {
            checkingUpdate = false;
            if (!quitting)
            {
                updates.Text = available == null ? "Check for updates…" : "Download " + available.Tag + "…";
                updates.Enabled = true;
            }
        }
    }

    private void StartReader()
    {
        string python = Path.Combine(root, "runtime", "python.exe");
        string script = Path.Combine(root, "app", "cockpit.py");
        string source = demo ? "--demo" : game == null ? "--wait-for-game" : "--game-exe \"" + game + "\"";
        buildStamp = game == null ? DateTime.MinValue : File.GetLastWriteTimeUtc(game);
        nextDiscovery = DateTime.UtcNow.AddSeconds(10);
        lastError = null;
        port = 0;
        readerStatus = "Starting reader";
        var info = new ProcessStartInfo(python, "-B -u \"" + script + "\" " + source +
                                        " --tray --port " + preferredPort.ToString(CultureInfo.InvariantCulture));
        info.WorkingDirectory = root;
        info.UseShellExecute = false;
        info.CreateNoWindow = true;
        info.RedirectStandardInput = info.RedirectStandardOutput = info.RedirectStandardError = true;
        info.StandardOutputEncoding = info.StandardErrorEncoding = Encoding.UTF8;
        info.EnvironmentVariables["PYTHONIOENCODING"] = "utf-8";
        var child = new Process { StartInfo = info };
        child.OutputDataReceived += delegate(object sender, DataReceivedEventArgs args) {
            string line = args.Data;
            if (line == null) return;
            int value;
            if (line.StartsWith("TRAY PORT ") && int.TryParse(line.Substring(10), out value) && value > 0 && value <= 65535)
                port = value;
            else if (line.StartsWith("TRAY STATUS ")) readerStatus = line.Substring(12);
            else if (line.StartsWith("Reader setup failed:")) lastError = line;
        };
        child.ErrorDataReceived += delegate(object sender, DataReceivedEventArgs args) {
            if (!string.IsNullOrEmpty(args.Data)) lastError = args.Data;
        };
        try
        {
            child.Start();
            reader = child;
            child.BeginOutputReadLine();
            child.BeginErrorReadLine();
        }
        catch (Exception ex)
        {
            child.Dispose();
            reader = null;
            lastError = ex.Message;
            readerStatus = "Reader could not start";
        }
    }

    private void Tick()
    {
        if (!quitting && activate.WaitOne(0)) OpenDashboard();
        if (reader != null && reader.HasExited)
        {
            reader.WaitForExit(); // Drain both redirected streams before starting another reader.
            bool failed = reader.ExitCode != 0;
            if (failed && lastError == null) lastError = "Reader exit code " + reader.ExitCode;
            reader.Dispose();
            reader = null;
            port = 0;
            if (quitting)
            {
                if (failed) ShowError(lastError);
                ExitThread();
                return;
            }
            if (stopping) { stopping = false; StartReader(); }
            else { readerStatus = "Reader stopped"; preferredPort = 0; }
        }
        if (stopping || quitting) return;
        if (DateTime.UtcNow >= nextUpdateCheck) CheckUpdates(false);
        if (!demo && reader != null && DateTime.UtcNow >= nextDiscovery)
        {
            nextDiscovery = DateTime.UtcNow.AddSeconds(15);
            string detected = game;
            if (game == null || !File.Exists(game)) detected = Launcher.FindGame();
            else if (readerStatus == "Waiting for telemetry") detected = Launcher.RunningGame() ?? game;
            if (!string.Equals(game, detected, StringComparison.OrdinalIgnoreCase) ||
                (game != null && File.GetLastWriteTimeUtc(game) != buildStamp))
                SwitchReader(false, detected);
        }
        if (openPending && port != 0 && !stopping) OpenDashboard(openPath);
        string label = !demo && game == null && readerStatus == "Waiting for telemetry" ? "Waiting for game installation" : readerStatus;
        status.Text = label;
        tray.Text = "SC Cockpit · " + label;
    }

    private void OpenDashboard(string path = "/")
    {
        openPath = path;
        openPending = true;
        if (reader == null && !quitting && !stopping) StartReader();
        int currentPort = port;
        if (currentPort == 0 || stopping || quitting) return;
        openPending = false;
        try { Process.Start(new ProcessStartInfo("http://127.0.0.1:" + currentPort + path) { UseShellExecute = true }); }
        catch (Exception ex) { ShowError(ex.Message); }
    }

    private void SelectGame()
    {
        if (stopping) return;
        try
        {
            string selected = Launcher.ChooseGame();
            if (selected != null) SwitchReader(false, selected);
        }
        catch (Exception ex) { ShowError(ex.Message); }
    }

    private void SwitchReader(bool useDemo, string selected)
    {
        demo = useDemo;
        game = selected;
        RestartReader();
    }

    private void RestartReader()
    {
        if (reader == null) { StartReader(); return; }
        stopping = true;
        preferredPort = port;
        status.Text = "Restarting reader";
        CloseInput();
    }

    private void CloseInput()
    {
        // EOF requests normal HTTP shutdown and finalization of the current recording.
        try { reader.StandardInput.Close(); }
        catch (IOException) { }
        catch (InvalidOperationException) { }
    }

    private void Quit()
    {
        quitting = true;
        updateLifetime.Cancel();
        if (reader == null) { ExitThread(); return; }
        menu.Enabled = false;
        tray.Text = "SC Cockpit · Closing reader";
        CloseInput();
    }

    protected override void Dispose(bool disposing)
    {
        if (disposing)
        {
            timer.Dispose();
            tray.Visible = false;
            tray.Dispose();
            icon.Dispose();
            menu.Dispose();
            if (reader != null)
            {
                CloseInput();
                reader.Dispose();
            }
        }
        base.Dispose(disposing);
    }
}
