using System;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Net;
using System.Runtime.InteropServices;
using System.Text;
using System.Threading;
using System.Windows.Forms;

internal static class Program
{
    private const string AppName = "TimeArc";
    private const int StartPort = 8787;
    private const int PortAttempts = 8;

    private static string BaseDir
    {
        get { return AppDomain.CurrentDomain.BaseDirectory.TrimEnd('\\'); }
    }

    [STAThread]
    private static void Main()
    {
        try
        {
            if (FocusExistingWindow())
            {
                EnsureTray(FindHealthyPort());
                return;
            }

            int port = EnsureServer();
            if (port <= 0)
            {
                MessageBox.Show(
                    "The TimeArc background service did not start.\n\n" +
                    "Check data\\server.log for details, then try again.",
                    AppName, MessageBoxButtons.OK, MessageBoxIcon.Error);
                return;
            }

            LaunchAppWindow(port);
            EnsureTray(port);
        }
        catch (Exception ex)
        {
            MessageBox.Show(
                "TimeArc could not start.\n\n" + ex.Message,
                AppName, MessageBoxButtons.OK, MessageBoxIcon.Error);
        }
    }

    /* ------------------------------------------------------------- service */

    private static int EnsureServer()
    {
        int port = FindHealthyPort();
        if (port > 0)
        {
            return port;
        }

        string python = PythonPath();
        string script = Path.Combine(BaseDir, "server.py");
        string dataDir = Path.Combine(BaseDir, "data");
        Directory.CreateDirectory(dataDir);
        string log = Path.Combine(dataDir, "server.log");

        try
        {
            FileInfo info = new FileInfo(log);
            if (info.Exists && info.Length > 1024 * 1024)
            {
                info.Delete();
            }
        }
        catch
        {
        }

        string command = "\"" + python + "\" \"" + script + "\" --no-browser --port " +
                         StartPort + " >> \"" + log + "\" 2>&1";
        ProcessStartInfo psi = new ProcessStartInfo("cmd.exe", "/c \"" + command + "\"");
        psi.WorkingDirectory = BaseDir;
        psi.UseShellExecute = false;
        psi.CreateNoWindow = true;
        psi.WindowStyle = ProcessWindowStyle.Hidden;

        try
        {
            Process.Start(psi);
        }
        catch (Exception ex)
        {
            throw new Exception("Could not launch the local service.\n\n" + ex.Message);
        }

        for (int i = 0; i < 100; i++)
        {
            Thread.Sleep(250);
            port = FindHealthyPort();
            if (port > 0)
            {
                return port;
            }
        }
        return 0;
    }

    private static int FindHealthyPort()
    {
        for (int port = StartPort; port < StartPort + PortAttempts; port++)
        {
            if (Healthy(port))
            {
                return port;
            }
        }
        return 0;
    }

    private static bool Healthy(int port)
    {
        try
        {
            HttpWebRequest request = (HttpWebRequest)WebRequest.Create(
                "http://127.0.0.1:" + port + "/api/health");
            request.Timeout = 700;
            request.ReadWriteTimeout = 700;
            request.Proxy = null;
            request.KeepAlive = false;

            using (HttpWebResponse response = (HttpWebResponse)request.GetResponse())
            using (StreamReader reader = new StreamReader(response.GetResponseStream()))
            {
                if ((int)response.StatusCode != 200)
                {
                    return false;
                }
                string body = reader.ReadToEnd();
                return body.IndexOf("\"tracker\"", StringComparison.Ordinal) >= 0;
            }
        }
        catch
        {
            return false;
        }
    }

    private static string PythonPath()
    {
        string local = Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);
        string alias = Path.Combine(local, "Microsoft", "WindowsApps", "python.exe");
        if (File.Exists(alias))
        {
            return alias;
        }

        string path = Environment.GetEnvironmentVariable("PATH") ?? "";
        string[] dirs = path.Split(';');
        foreach (string dir in dirs)
        {
            if (dir.Trim().Length == 0)
            {
                continue;
            }
            try
            {
                string candidate = Path.Combine(dir.Trim(), "python.exe");
                if (File.Exists(candidate))
                {
                    return candidate;
                }
            }
            catch
            {
            }
        }
        return "python.exe";
    }

    /* --------------------------------------------------------------- window */

    private static void LaunchAppWindow(int port)
    {
        string profile = Path.Combine(
            Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
            "TimeArc", "AppProfile");
        Directory.CreateDirectory(profile);

        Rectangle area = Screen.PrimaryScreen.WorkingArea;
        int width = Math.Min(1280, Math.Max(900, area.Width - 80));
        int height = Math.Min(860, Math.Max(620, area.Height - 60));
        int left = area.X + Math.Max(0, (area.Width - width) / 2);
        int top = area.Y + Math.Max(0, (area.Height - height) / 2);

        string url = "http://127.0.0.1:" + port + "/";
        string browser = FindBrowser();
        if (browser == null)
        {
            Process.Start(url);
            return;
        }

        string arguments =
            "--app=" + url + " " +
            "--user-data-dir=\"" + profile + "\" " +
            "--no-first-run --no-default-browser-check " +
            "--disable-features=Translate,MediaRouter " +
            "--hide-crash-restore-bubble " +
            "--window-size=" + width + "," + height + " " +
            "--window-position=" + left + "," + top;

        ProcessStartInfo psi = new ProcessStartInfo(browser, arguments);
        psi.WorkingDirectory = BaseDir;
        psi.UseShellExecute = false;
        Process.Start(psi);
    }

    private static void EnsureTray(int port)
    {
        string tray = Path.Combine(BaseDir, "TimeArcTray.exe");
        if (!File.Exists(tray))
        {
            return;
        }

        try
        {
            if (Process.GetProcessesByName("TimeArcTray").Length > 0)
            {
                return;
            }
        }
        catch
        {
        }

        try
        {
            ProcessStartInfo psi = new ProcessStartInfo(
                tray, "--port " + Math.Max(0, port));
            psi.WorkingDirectory = BaseDir;
            psi.UseShellExecute = false;
            psi.CreateNoWindow = true;
            Process.Start(psi);
        }
        catch
        {
            // The dashboard still works without the optional tray agent.
        }
    }

    private static string FindBrowser()
    {
        string pf = Environment.GetFolderPath(Environment.SpecialFolder.ProgramFiles);
        string pf86 = Environment.GetFolderPath(Environment.SpecialFolder.ProgramFilesX86);
        string local = Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);

        string[] candidates = new string[]
        {
            Path.Combine(pf, "Google", "Chrome", "Application", "chrome.exe"),
            Path.Combine(pf86, "Google", "Chrome", "Application", "chrome.exe"),
            Path.Combine(local, "Google", "Chrome", "Application", "chrome.exe"),
            Path.Combine(pf86, "Microsoft", "Edge", "Application", "msedge.exe"),
            Path.Combine(pf, "Microsoft", "Edge", "Application", "msedge.exe"),
        };

        foreach (string candidate in candidates)
        {
            if (File.Exists(candidate))
            {
                return candidate;
            }
        }
        return null;
    }

    /* -------------------------------------------------------- single window */

    private delegate bool EnumWindowsProc(IntPtr hWnd, IntPtr lParam);

    [DllImport("user32.dll")]
    private static extern bool EnumWindows(EnumWindowsProc callback, IntPtr lParam);

    [DllImport("user32.dll")]
    private static extern bool IsWindowVisible(IntPtr hWnd);

    [DllImport("user32.dll")]
    private static extern int GetWindowTextLength(IntPtr hWnd);

    [DllImport("user32.dll", CharSet = CharSet.Unicode)]
    private static extern int GetWindowText(IntPtr hWnd, StringBuilder text, int count);

    [DllImport("user32.dll")]
    private static extern bool ShowWindow(IntPtr hWnd, int command);

    [DllImport("user32.dll")]
    private static extern bool SetForegroundWindow(IntPtr hWnd);

    private static IntPtr _found = IntPtr.Zero;

    private static bool FocusExistingWindow()
    {
        _found = IntPtr.Zero;
        EnumWindows(FindWindowCallback, IntPtr.Zero);
        if (_found == IntPtr.Zero)
        {
            return false;
        }

        ShowWindow(_found, 9);
        SetForegroundWindow(_found);
        return true;
    }

    private static bool FindWindowCallback(IntPtr hWnd, IntPtr lParam)
    {
        if (!IsWindowVisible(hWnd))
        {
            return true;
        }

        int length = GetWindowTextLength(hWnd);
        if (length <= 0)
        {
            return true;
        }

        StringBuilder title = new StringBuilder(length + 1);
        GetWindowText(hWnd, title, title.Capacity);
        string text = title.ToString();

        bool isAppWindow =
            text.IndexOf(AppName, StringComparison.OrdinalIgnoreCase) >= 0 &&
            text.IndexOf("Google Chrome", StringComparison.OrdinalIgnoreCase) < 0 &&
            text.IndexOf("Microsoft Edge", StringComparison.OrdinalIgnoreCase) < 0;

        if (isAppWindow)
        {
            _found = hWnd;
            return false;
        }
        return true;
    }
}
