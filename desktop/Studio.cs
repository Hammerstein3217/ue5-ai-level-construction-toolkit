using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Runtime.InteropServices;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
using System.Threading.Tasks;
using System.Web.Script.Serialization;
using System.Windows.Forms;
using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.WinForms;

internal sealed class Studio : Form
{
    static readonly string Home = AppDomain.CurrentDomain.BaseDirectory;
    static readonly JavaScriptSerializer Json = new JavaScriptSerializer();
    readonly Dictionary<string, object> config = Read("studio.json");
    readonly WebView2 viewport = new WebView2 { Dock = DockStyle.Fill };
    readonly System.Windows.Forms.Timer timer = new System.Windows.Forms.Timer { Interval = 750 };
    readonly Dictionary<string, string> versions = new Dictionary<string, string>();
    readonly string drafts = Path.GetFullPath(Path.Combine(Home, "../paper_layout/drafts"));
    Dictionary<string, object> session = new Dictionary<string, object>();
    string displayRequest, origin;
    DateTime heartbeat;
    bool ready;

    static Dictionary<string, object> Read(string name) {
        return Json.Deserialize<Dictionary<string, object>>(File.ReadAllText(Path.Combine(Home,name)));
    }

    static bool ValidId(string id) { return id != null && Regex.IsMatch(id, @"^[a-z][a-z0-9_]{0,23}$"); }

    string DisplayDraft() {
        if (!File.Exists(Path.Combine(Home,"display.json"))) return null;
        var command = Read("display.json");
        string id = (string)command["draft"];
        string request = (string)command["request"];
        if (request == displayRequest || !ValidId(id)) return null;
        displayRequest = request;
        return File.Exists(Path.Combine(drafts,id+".json")) ? id : null;
    }

    void PollDrafts(bool notify) {
        if (!Directory.Exists(drafts)) return;
        foreach (var file in new DirectoryInfo(drafts).EnumerateFiles("*.json")) {
            string id = Path.GetFileNameWithoutExtension(file.Name);
            if (!ValidId(id)) continue;
            string stamp = file.LastWriteTimeUtc.Ticks + "/" + file.Length;
            string before;
            if (!versions.TryGetValue(id,out before) || stamp != before) {
                versions[id] = stamp;
                if (notify) Send("changed",id);
            }
        }
    }

    void Send(string kind,string draft) {
        viewport.CoreWebView2.PostWebMessageAsJson(Json.Serialize(new {kind=kind,draft=draft}));
    }

    void SaveSession() {
        session["pid"] = Process.GetCurrentProcess().Id;
        session["project"] = config["project"];
        string path = Path.Combine(Home,"session.json"), pending = path+".tmp";
        File.WriteAllText(pending,Json.Serialize(session),new UTF8Encoding(false));
        if (File.Exists(path)) File.Replace(pending,path,null);
        else File.Move(pending,path);
        heartbeat = DateTime.UtcNow;
    }

    void Tick() {
        if (!ready) return;
        try {
            PollDrafts(true);
            string id = DisplayDraft();
            if (id != null) Send("show",id);
            if ((DateTime.UtcNow-heartbeat).TotalSeconds >= 4) SaveSession();
        } catch (IOException) { /* Another process may be completing an atomic save. */ }
    }

    string EnsureService() {
        var info = new ProcessStartInfo((string)config["python"],
            "-m alct_layout.desktop --service-only --project \"" + config["project"] +
            "\" --editor \"" + config["editor"] + "\" --port " + config["port"]);
        info.WorkingDirectory = (string)config["source"];
        info.UseShellExecute = false;
        info.CreateNoWindow = true;
        info.RedirectStandardOutput = info.RedirectStandardError = true;
        using (var process = Process.Start(info)) {
            string output = process.StandardOutput.ReadToEnd().Trim();
            string error = process.StandardError.ReadToEnd();
            process.WaitForExit();
            if (process.ExitCode != 0) throw new Exception(error);
            if (output != "http://127.0.0.1:"+config["port"]+"/") throw new Exception("工作台地址不匹配。");
            return output;
        }
    }

    Studio(bool minimized) {
        Text = "ALCT Studio · 正在连接工程";
        Width = 1520; Height = 940;
        WindowState = minimized ? FormWindowState.Minimized : FormWindowState.Maximized;
        Controls.Add(viewport);
        timer.Tick += (s,e) => Tick();
        Shown += async (s,e) => {
            try {
                origin = await Task.Run((Func<string>)EnsureService);
                var env = await CoreWebView2Environment.CreateAsync(null,Path.Combine(Home,"WindowProfile"));
                await viewport.EnsureCoreWebView2Async(env);
                var core = viewport.CoreWebView2;
                core.Settings.IsZoomControlEnabled = false;
                core.Settings.AreDefaultContextMenusEnabled = false;
                core.NavigationStarting += (v,n) => { if (!n.Uri.StartsWith(origin,StringComparison.Ordinal)) n.Cancel = true; };
                core.NewWindowRequested += (v,n) => { n.Handled = true; };
                core.WebMessageReceived += (v,m) => {
                    if (!m.Source.StartsWith(origin,StringComparison.Ordinal)) return;
                    var state = Json.Deserialize<Dictionary<string, object>>(m.WebMessageAsJson);
                    if (state == null || !state.ContainsKey("kind") || !Equals(state["kind"],"displayed")) return;
                    session = state;
                    ready = true;
                    Text = "ALCT Studio · "+state["title"];
                    SaveSession();
                };
                PollDrafts(false);
                string draft = DisplayDraft();
                if (draft == null && Directory.Exists(drafts))
                    draft = new DirectoryInfo(drafts).GetFiles("*.json").OrderByDescending(f=>f.LastWriteTimeUtc)
                        .Select(f=>Path.GetFileNameWithoutExtension(f.Name)).FirstOrDefault(ValidId);
                core.Navigate(origin+(draft==null ? "" : "?draft="+draft));
                timer.Start();
            } catch (Exception ex) {
                MessageBox.Show(this,ex.Message,"ALCT Studio 启动失败"); Close();
            }
        };
        FormClosed += (s,e) => {
            timer.Stop();
            string path=Path.Combine(Home,"session.json");
            if (File.Exists(path)) File.Delete(path);
        };
    }

    [DllImport("user32.dll")] static extern bool SetProcessDPIAware();
    [DllImport("user32.dll")] static extern bool SetForegroundWindow(IntPtr window);
    [DllImport("user32.dll")] static extern bool ShowWindowAsync(IntPtr window,int mode);

    [STAThread] static void Main(string[] args) {
        SetProcessDPIAware();
        bool first;
        string id = Convert.ToBase64String(System.Security.Cryptography.SHA256.Create().ComputeHash(
            Encoding.UTF8.GetBytes(Home.ToUpperInvariant()))).Replace('/','_');
        using (var owner = new Mutex(true,"Local\\ALCTStudio-"+id,out first)) {
            if (!first) {
                foreach (var p in Process.GetProcessesByName("ALCTStudio")) {
                    if (p.MainWindowHandle != IntPtr.Zero && p.MainModule.FileName == Application.ExecutablePath) {
                        ShowWindowAsync(p.MainWindowHandle,9); SetForegroundWindow(p.MainWindowHandle); break;
                    }
                }
                return;
            }
            Application.EnableVisualStyles();
            Application.Run(new Studio(args.Contains("--minimized")));
        }
    }
}
