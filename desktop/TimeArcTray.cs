using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Net;
using System.Text;
using System.Web.Script.Serialization;
using System.Windows.Forms;

namespace TimeArcTray
{
    public sealed class TrayAlert
    {
        public string id { get; set; }
        public string title { get; set; }
        public string body { get; set; }
    }

    public sealed class TrayState
    {
        public int total { get; set; }
        public bool paused { get; set; }
        public List<TrayAlert> alerts { get; set; }
    }

    public sealed class TrayResponse
    {
        public bool ok { get; set; }
        public TrayState data { get; set; }
    }

    public sealed class BackupData
    {
        public string path { get; set; }
        public string name { get; set; }
        public long size { get; set; }
    }

    public sealed class BackupResponse
    {
        public bool ok { get; set; }
        public BackupData data { get; set; }
    }

    internal sealed class TrayContext : ApplicationContext
    {
        private readonly string _baseDir;
        private readonly NotifyIcon _notify;
        private readonly ContextMenuStrip _menu;
        private readonly ToolStripMenuItem _todayItem;
        private readonly ToolStripMenuItem _pauseItem;
        private readonly Timer _timer;
        private readonly JavaScriptSerializer _json = new JavaScriptSerializer();
        private readonly HashSet<string> _seen = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        private readonly Icon _appIcon;
        private int _port;
        private bool _paused;
        private int _total;
        private bool _offlineShown;

        public TrayContext(int port)
        {
            _baseDir = AppDomain.CurrentDomain.BaseDirectory.TrimEnd('\\');
            _port = port > 0 ? port : FindHealthyPort();

            _menu = new ContextMenuStrip();
            ToolStripMenuItem openItem = new ToolStripMenuItem("Open TimeArc");
            openItem.Font = new Font(openItem.Font, FontStyle.Bold);
            openItem.Click += delegate { OpenApp(); };

            _todayItem = new ToolStripMenuItem("Today: --");
            _todayItem.Enabled = false;

            _pauseItem = new ToolStripMenuItem("Pause tracking");
            _pauseItem.Click += delegate { TogglePause(); };

            ToolStripMenuItem backupItem = new ToolStripMenuItem("Backup data now");
            backupItem.Click += delegate { BackupNow(); };

            ToolStripMenuItem folderItem = new ToolStripMenuItem("Open data folder");
            folderItem.Click += delegate { OpenDataFolder(); };

            ToolStripMenuItem quitItem = new ToolStripMenuItem("Quit TimeArc");
            quitItem.Click += delegate { Quit(); };

            _menu.Items.Add(openItem);
            _menu.Items.Add(_todayItem);
            _menu.Items.Add(new ToolStripSeparator());
            _menu.Items.Add(_pauseItem);
            _menu.Items.Add(backupItem);
            _menu.Items.Add(folderItem);
            _menu.Items.Add(new ToolStripSeparator());
            _menu.Items.Add(quitItem);

            _appIcon = LoadAppIcon();
            _notify = new NotifyIcon();
            _notify.Icon = _appIcon;
            _notify.Text = "TimeArc";
            _notify.ContextMenuStrip = _menu;
            _notify.Visible = true;
            _notify.DoubleClick += delegate { OpenApp(); };
            _notify.MouseClick += delegate(object sender, MouseEventArgs e)
            {
                if (e.Button == MouseButtons.Left)
                {
                    OpenApp();
                }
            };

            _timer = new Timer();
            _timer.Interval = 15000;
            _timer.Tick += delegate { Poll(); };
            _timer.Start();

            Log("tray started; port=" + _port);
            Poll();
        }

        private Icon LoadAppIcon()
        {
            string path = Path.Combine(_baseDir, "TimeArc.ico");
            if (File.Exists(path))
            {
                try
                {
                    return new Icon(path);
                }
                catch
                {
                }
            }
            return SystemIcons.Application;
        }

        private void Poll()
        {
            if (_port <= 0)
            {
                _port = FindHealthyPort();
            }
            if (_port <= 0)
            {
                SetOffline();
                return;
            }

            try
            {
                string body = GetJson("http://127.0.0.1:" + _port + "/api/tray");
                TrayResponse response = _json.Deserialize<TrayResponse>(body);
                if (response == null || !response.ok || response.data == null)
                {
                    SetOffline();
                    return;
                }

                TrayState state = response.data;
                _offlineShown = false;
                _paused = state.paused;
                _total = state.total;
                _pauseItem.Text = _paused ? "Resume tracking" : "Pause tracking";
                _todayItem.Text = "Today: " + FormatDuration(_total);
                _notify.Text = "TimeArc - " + (_paused ? "paused" : FormatDuration(_total) + " today");

                if (state.alerts != null)
                {
                    foreach (TrayAlert alert in state.alerts)
                    {
                        if (alert == null)
                        {
                            continue;
                        }
                        string key = string.IsNullOrWhiteSpace(alert.id)
                            ? (alert.title ?? "") + "|" + (alert.body ?? "")
                            : alert.id;
                        if (_seen.Add(key))
                        {
                            ShowBalloon(alert.title ?? "TimeArc", alert.body ?? "", ToolTipIcon.Warning);
                        }
                    }
                }
            }
            catch (Exception ex)
            {
                int found = FindHealthyPort();
                if (found > 0 && found != _port)
                {
                    _port = found;
                    Poll();
                    return;
                }
                Log("poll failed: " + ex.Message);
                SetOffline();
            }
        }

        private void SetOffline()
        {
            _notify.Text = "TimeArc - service offline";
            _todayItem.Text = "Today: unavailable";
            if (!_offlineShown)
            {
                ShowBalloon(
                    "TimeArc service offline",
                    "The local service is not responding. Open TimeArc to restart it.",
                    ToolTipIcon.Error);
                _offlineShown = true;
            }
        }

        private void TogglePause()
        {
            try
            {
                if (_port <= 0)
                {
                    _port = FindHealthyPort();
                }
                if (_port <= 0)
                {
                    throw new Exception("The local service is not running.");
                }
                string value = _paused ? "1" : "0";
                PostJson(
                    "http://127.0.0.1:" + _port + "/api/settings",
                    "{\"collect_enabled\":\"" + value + "\"}");
                Poll();
            }
            catch (Exception ex)
            {
                ShowBalloon("Could not change tracking", ex.Message, ToolTipIcon.Error);
            }
        }

        private void BackupNow()
        {
            try
            {
                if (_port <= 0)
                {
                    _port = FindHealthyPort();
                }
                if (_port <= 0)
                {
                    throw new Exception("The local service is not running.");
                }
                string body = PostJson("http://127.0.0.1:" + _port + "/api/backup", "{}");
                BackupResponse response = _json.Deserialize<BackupResponse>(body);
                if (response == null || !response.ok || response.data == null)
                {
                    throw new Exception("The server did not return a backup path.");
                }
                string name = string.IsNullOrWhiteSpace(response.data.name)
                    ? response.data.path
                    : response.data.name;
                ShowBalloon("Backup created", name, ToolTipIcon.Info);
            }
            catch (Exception ex)
            {
                ShowBalloon("Backup failed", ex.Message, ToolTipIcon.Error);
            }
        }

        private void OpenApp()
        {
            try
            {
                string exe = Path.Combine(_baseDir, "TimeArc.exe");
                if (File.Exists(exe))
                {
                    ProcessStartInfo psi = new ProcessStartInfo(exe);
                    psi.WorkingDirectory = _baseDir;
                    psi.UseShellExecute = true;
                    Process.Start(psi);
                    return;
                }
                if (_port > 0)
                {
                    Process.Start("http://127.0.0.1:" + _port + "/");
                }
            }
            catch (Exception ex)
            {
                ShowBalloon("Could not open TimeArc", ex.Message, ToolTipIcon.Error);
            }
        }

        private void OpenDataFolder()
        {
            try
            {
                string data = Path.Combine(_baseDir, "data");
                Directory.CreateDirectory(data);
                Process.Start("explorer.exe", data);
            }
            catch (Exception ex)
            {
                ShowBalloon("Could not open the data folder", ex.Message, ToolTipIcon.Error);
            }
        }

        private void Quit()
        {
            DialogResult answer = MessageBox.Show(
                "Stop TimeArc, the app window, and the background tracker?",
                "Quit TimeArc",
                MessageBoxButtons.YesNo,
                MessageBoxIcon.Question);
            if (answer != DialogResult.Yes)
            {
                return;
            }

            Log("quit requested");
            _timer.Stop();
            _notify.Visible = false;
            string stop = Path.Combine(_baseDir, "stop.bat");
            if (File.Exists(stop))
            {
                try
                {
                    ProcessStartInfo psi = new ProcessStartInfo("cmd.exe", "/c \"" + stop + "\"");
                    psi.WorkingDirectory = _baseDir;
                    psi.UseShellExecute = false;
                    psi.CreateNoWindow = true;
                    Process.Start(psi);
                }
                catch (Exception ex)
                {
                    Log("stop.bat failed: " + ex.Message);
                }
            }
            Application.Exit();
        }

        private void ShowBalloon(string title, string body, ToolTipIcon icon)
        {
            try
            {
                Log("notification: " + title);
                _notify.BalloonTipTitle = title;
                _notify.BalloonTipText = body;
                _notify.BalloonTipIcon = icon;
                _notify.ShowBalloonTip(7000);
            }
            catch (Exception ex)
            {
                Log("balloon failed: " + ex.Message);
            }
        }

        private static string FormatDuration(int seconds)
        {
            int minutes = Math.Max(0, seconds) / 60;
            if (minutes < 60)
            {
                return minutes + "m";
            }
            int hours = minutes / 60;
            int rest = minutes % 60;
            return rest == 0 ? hours + "h" : hours + "h " + rest.ToString("00") + "m";
        }

        private int FindHealthyPort()
        {
            for (int port = 8787; port < 8795; port++)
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
                request.Timeout = 900;
                request.ReadWriteTimeout = 900;
                request.Proxy = null;
                request.KeepAlive = false;
                using (HttpWebResponse response = (HttpWebResponse)request.GetResponse())
                using (StreamReader reader = new StreamReader(response.GetResponseStream()))
                {
                    if ((int)response.StatusCode != 200)
                    {
                        return false;
                    }
                    return reader.ReadToEnd().IndexOf("\"tracker\"", StringComparison.Ordinal) >= 0;
                }
            }
            catch
            {
                return false;
            }
        }

        private static string GetJson(string url)
        {
            HttpWebRequest request = (HttpWebRequest)WebRequest.Create(url);
            request.Method = "GET";
            request.Timeout = 1800;
            request.ReadWriteTimeout = 1800;
            request.Proxy = null;
            request.KeepAlive = false;
            using (HttpWebResponse response = (HttpWebResponse)request.GetResponse())
            using (StreamReader reader = new StreamReader(response.GetResponseStream(), Encoding.UTF8))
            {
                if ((int)response.StatusCode != 200)
                {
                    throw new Exception("HTTP " + (int)response.StatusCode);
                }
                return reader.ReadToEnd();
            }
        }

        private static string PostJson(string url, string json)
        {
            byte[] bytes = Encoding.UTF8.GetBytes(json);
            HttpWebRequest request = (HttpWebRequest)WebRequest.Create(url);
            request.Method = "POST";
            request.ContentType = "application/json; charset=utf-8";
            request.ContentLength = bytes.Length;
            request.Timeout = 2500;
            request.ReadWriteTimeout = 2500;
            request.Proxy = null;
            request.KeepAlive = false;
            using (Stream requestStream = request.GetRequestStream())
            {
                requestStream.Write(bytes, 0, bytes.Length);
            }
            using (HttpWebResponse response = (HttpWebResponse)request.GetResponse())
            using (StreamReader reader = new StreamReader(response.GetResponseStream(), Encoding.UTF8))
            {
                if ((int)response.StatusCode != 200)
                {
                    throw new Exception("HTTP " + (int)response.StatusCode);
                }
                return reader.ReadToEnd();
            }
        }

        private void Log(string message)
        {
            try
            {
                string data = Path.Combine(_baseDir, "data");
                Directory.CreateDirectory(data);
                File.AppendAllText(
                    Path.Combine(data, "tray.log"),
                    DateTime.Now.ToString("yyyy-MM-dd HH:mm:ss") + " " + message + Environment.NewLine);
            }
            catch
            {
            }
        }

        protected override void Dispose(bool disposing)
        {
            if (disposing)
            {
                _timer.Stop();
                _timer.Dispose();
                _notify.Visible = false;
                _notify.Dispose();
                _menu.Dispose();
                _appIcon.Dispose();
            }
            base.Dispose(disposing);
        }
    }

    internal static class Program
    {
        [STAThread]
        private static void Main(string[] args)
        {
            bool created;
            using (System.Threading.Mutex mutex = new System.Threading.Mutex(
                true, "TimeArcTray.SingleInstance", out created))
            {
                if (!created)
                {
                    return;
                }

                int port = 0;
                for (int i = 0; i < args.Length - 1; i++)
                {
                    if (string.Equals(args[i], "--port", StringComparison.OrdinalIgnoreCase))
                    {
                        int.TryParse(args[i + 1], out port);
                    }
                }

                Application.EnableVisualStyles();
                Application.SetCompatibleTextRenderingDefault(false);
                Application.Run(new TrayContext(port));
            }
        }
    }
}
