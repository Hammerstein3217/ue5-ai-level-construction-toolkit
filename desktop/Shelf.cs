using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Linq;
using System.Runtime.InteropServices;
using System.Threading;
using System.Threading.Tasks;
using System.Web.Script.Serialization;
using System.Windows.Forms;
using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.WinForms;

sealed class AssetShelf : Form {
    static readonly string Folder=AppDomain.CurrentDomain.BaseDirectory;
    readonly WebView2 web=new WebView2 {Dock=DockStyle.Fill};
    readonly System.Windows.Forms.Timer timer=new System.Windows.Forms.Timer {Interval=500};
    readonly EventWaitHandle focusEvent;
    readonly Process studio;
    protected override bool ShowWithoutActivation {get{return true;}}

    [DllImport("user32.dll",EntryPoint="SetWindowLongPtrW")]
    static extern IntPtr SetOwner(IntPtr window,int index,IntPtr owner);
    [DllImport("user32.dll")] static extern bool SetProcessDPIAware();

    AssetShelf(EventWaitHandle focus,Process main) {
        studio=main; focusEvent=focus; Text="工程资产库 · ALCT Studio";
        var area=Screen.PrimaryScreen.WorkingArea;
        Size=new Size(Math.Min(465,area.Width),Math.Min(750,area.Height-32));
        MinimumSize=new Size(310,320);StartPosition=FormStartPosition.Manual;
        Location=new Point(area.Right-Width-12,area.Top+24);
        Controls.Add(web);
        timer.Tick+=(s,e)=>{
            if(studio.HasExited){Close();return;}
            if(focusEvent.WaitOne(0)){if(WindowState==FormWindowState.Minimized)WindowState=FormWindowState.Normal; Activate();}
        };
        Shown+=async (s,e)=>{
            try {
                var config=new JavaScriptSerializer().Deserialize<Dictionary<string,object>>(File.ReadAllText(Path.Combine(Folder,"studio.json")));
                string origin="http://127.0.0.1:"+config["port"];
                var env=await CoreWebView2Environment.CreateAsync(null,Path.Combine(Folder,"WindowProfile"));
                await web.EnsureCoreWebView2Async(env);
                web.CoreWebView2.NavigationStarting+=(v,n)=>{if(n.Uri!=origin+"/assets")n.Cancel=true;};
                web.CoreWebView2.NewWindowRequested+=(v,n)=>{n.Handled=true;};
                for(int i=0;i<80;i++){
                    if(studio.HasExited){Close();return;}
                    using(var client=new System.Net.WebClient()){
                        try{await client.DownloadStringTaskAsync(origin+"/api/workbench");break;}
                        catch(System.Net.WebException){}
                    }
                    await Task.Delay(250);
                }
                studio.Refresh();
                if(studio.MainWindowHandle!=IntPtr.Zero)SetOwner(Handle,-8,studio.MainWindowHandle);
                web.CoreWebView2.Navigate(origin+"/assets");timer.Start();
            } catch(Exception ex){MessageBox.Show(this,ex.Message,"ALCT 资产库");Close();}
        };
        FormClosed+=(s,e)=>{timer.Dispose();web.Dispose();studio.Dispose();};
    }

    [STAThread] static void Main(string[] args) {
        SetProcessDPIAware();
        string id=Convert.ToBase64String(System.Security.Cryptography.SHA256.Create().ComputeHash(
            System.Text.Encoding.UTF8.GetBytes(Folder.ToUpperInvariant()))).Replace('/','_');
        bool first;
        using(var mutex=new Mutex(true,"Local\\ALCTAssets-"+id,out first))
        using(var focus=new EventWaitHandle(false,EventResetMode.AutoReset,"Local\\ALCTAssetsFocus-"+id)){
            if(!first){focus.Set();return;}
            string exe=Path.Combine(Folder,"ALCTStudio.exe");
            var studio=Process.GetProcessesByName("ALCTStudio").FirstOrDefault(p=>{
                try{return String.Equals(p.MainModule.FileName,exe,StringComparison.OrdinalIgnoreCase);}catch{return false;}
            });
            if(studio==null)studio=Process.Start(new ProcessStartInfo(exe){WorkingDirectory=Folder});
            Application.EnableVisualStyles();Application.SetCompatibleTextRenderingDefault(false);
            Application.Run(new AssetShelf(focus,studio));
        }
    }
}
