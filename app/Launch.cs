using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Reflection;
using System.Runtime.CompilerServices;
using System.Runtime.InteropServices;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
using System.Threading.Tasks;
using System.Web.Script.Serialization;
using System.Windows.Forms;
using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.WinForms;

internal static class Launch
{
    internal static readonly string Root = AppDomain.CurrentDomain.BaseDirectory;
    internal static readonly string Native = Path.Combine(Root, @"app\native");

    internal static string Python(string executable)
    {
        string venv = Path.Combine(Root, @".venv\Scripts", executable);
        if (File.Exists(venv)) return venv;
        string portable = Path.Combine(Root, "runtime", executable);
        if (File.Exists(portable)) return portable;
        throw new FileNotFoundException(@"Execute scripts\setup.ps1 para instalar o Python do OutVoice.");
    }

    [STAThread]
    private static void Main()
    {
        AppDomain.CurrentDomain.AssemblyResolve += ResolveSdk;
        Application.EnableVisualStyles();
        Application.SetCompatibleTextRenderingDefault(false);
        try { RunHost(); }
        catch (Exception error) { Legacy(error); }
    }

    private static Assembly ResolveSdk(object sender, ResolveEventArgs args)
    {
        string name = new AssemblyName(args.Name).Name;
        if (name != "Microsoft.Web.WebView2.Core" && name != "Microsoft.Web.WebView2.WinForms")
            return null;
        string file = Path.Combine(Native, name + ".dll");
        return File.Exists(file) ? Assembly.LoadFrom(file) : null;
    }

    [MethodImpl(MethodImplOptions.NoInlining)]
    private static void RunHost()
    {
        CoreWebView2Environment.SetLoaderDllFolderPath(Native);
        using (var form = new Desktop()) Application.Run(form);
    }

    internal static void Legacy(Exception cause)
    {
        try
        {
            string python = Python("pythonw.exe");
            string script = Path.Combine(Root, @"app\main.py");
            if (!File.Exists(python) || !File.Exists(script))
                throw new IOException("Extraia a pasta OutVoice completa antes de abrir o aplicativo.");
            Process.Start(new ProcessStartInfo(python, "-E -s -X utf8 \"" + script + "\"") {
                WorkingDirectory = Root, UseShellExecute = false, CreateNoWindow = true
            });
        }
        catch (Exception error)
        {
            MessageBox.Show(error.Message + Environment.NewLine + cause.Message, "OutVoice",
                            MessageBoxButtons.OK, MessageBoxIcon.Error);
        }
    }
}

internal sealed class Desktop : Form
{
    private const string Ui = "app.outvoice.local";
    private const string Media = "media.outvoice.local";
    private readonly WebView2 browser = new WebView2();
    private readonly JavaScriptSerializer json = new JavaScriptSerializer { MaxJsonLength = 32 * 1024 * 1024 };
    private readonly Dictionary<string, TaskCompletionSource<object>> pending =
        new Dictionary<string, TaskCompletionSource<object>>();
    private readonly SemaphoreSlim writeLock = new SemaphoreSlim(1, 1);
    private Process service;
    private StreamWriter input;
    private string lastError;
    private bool backendClosed, askingClose, mayClose;
    private long serial;
    [DllImport("dwmapi.dll")]
    private static extern int DwmSetWindowAttribute(IntPtr window, int attribute, ref int value, int size);

    private void ApplyAppearance(bool dark)
    {
        var caption = dark ? Color.FromArgb(32,32,34) : Color.White;
        int immersive = dark ? 1 : 0;
        int color = ColorTranslator.ToWin32(caption);
        if (DwmSetWindowAttribute(Handle, 20, ref immersive, 4) != 0)
            DwmSetWindowAttribute(Handle, 19, ref immersive, 4);
        DwmSetWindowAttribute(Handle, 35, ref color, 4);
        BackColor = caption;
        browser.DefaultBackgroundColor = caption;
    }

    public Desktop()
    {
        Text = "OutVoice";
        BackColor = Color.FromArgb(32, 32, 34);
        Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath);
        StartPosition = FormStartPosition.CenterScreen;
        Size area = Screen.FromPoint(Cursor.Position).WorkingArea.Size;
        Size = new Size(Math.Min(1380, area.Width), Math.Min(900, area.Height));
        MinimumSize = new Size(740, 490);
        AutoScaleMode = AutoScaleMode.Dpi;
        browser.Dock = DockStyle.Fill;
        browser.DefaultBackgroundColor = BackColor;
        Controls.Add(browser);
        Shown += async delegate { ApplyAppearance(true); await Initialize(); };
        FormClosing += OnClosing;
    }

    private static bool Origin(Uri uri, string host)
    {
        return uri != null && uri.Scheme == Uri.UriSchemeHttps && uri.IsDefaultPort &&
               uri.UserInfo.Length == 0 && String.Equals(uri.Host, host, StringComparison.OrdinalIgnoreCase);
    }

    private static bool IsDocument(string url)
    {
        Uri uri;
        return Uri.TryCreate(url, UriKind.Absolute, out uri) && Origin(uri, Ui) &&
               (uri.AbsolutePath == "/index.html" || uri.AbsolutePath == "/");
    }

    private async Task Initialize()
    {
        try
        {
            string app = Path.Combine(Launch.Root, @"app\web");
            if (!File.Exists(Path.Combine(app, "index.html"))) throw new FileNotFoundException("Interface ausente.");
            string data = Environment.GetEnvironmentVariable("VOZES_DADOS");
            data = Path.GetFullPath(String.IsNullOrWhiteSpace(data) ? Path.Combine(Launch.Root, "dados")
                                                                    : Path.Combine(Launch.Root, data));
            string audio = Directory.CreateDirectory(Path.Combine(data, "audio")).FullName;
            var environment = await CoreWebView2Environment.CreateAsync(null, Path.Combine(data, "webview2"), null);
            if (IsDisposed) return;
            await browser.EnsureCoreWebView2Async(environment);
            if (IsDisposed) return;
            var core = browser.CoreWebView2;
            browser.AllowExternalDrop = false;
            core.Settings.AreHostObjectsAllowed = false;
            core.Settings.AreDevToolsEnabled = false;
            core.Settings.AreDefaultContextMenusEnabled = false;
            core.Settings.AreBrowserAcceleratorKeysEnabled = false;
            core.Settings.IsStatusBarEnabled = false;
            core.Settings.IsPasswordAutosaveEnabled = false;
            core.Settings.IsGeneralAutofillEnabled = false;
            core.SetVirtualHostNameToFolderMapping(Ui, app, CoreWebView2HostResourceAccessKind.Deny);
            core.NavigationStarting += (s, e) => { if (!IsDocument(e.Uri)) e.Cancel = true; };
            core.FrameNavigationStarting += (s, e) => { e.Cancel = true; };
            core.NewWindowRequested += (s, e) => { e.Handled = true; };
            core.DownloadStarting += (s, e) => { e.Cancel = true; };
            core.LaunchingExternalUriScheme += (s, e) => { e.Cancel = true; };
            core.PermissionRequested += (s, e) => { e.State = CoreWebView2PermissionState.Deny; };
            core.AddWebResourceRequestedFilter("*", CoreWebView2WebResourceContext.All);
            core.WebResourceRequested += (s, e) => {
                Uri uri;
                if (Uri.TryCreate(e.Request.Uri, UriKind.Absolute, out uri)) {
                    if (Origin(uri, Ui)) return;
                    if (Origin(uri, Media)) {
                        e.Response = AudioResponse(environment, audio, uri, e.Request);
                        return;
                    }
                    if ((uri.Scheme == "blob" || uri.Scheme == "data") &&
                        (e.ResourceContext == CoreWebView2WebResourceContext.Image ||
                         e.ResourceContext == CoreWebView2WebResourceContext.Media)) return;
                }
                e.Response = environment.CreateWebResourceResponse(null, 403, "Forbidden", "");
            };
            core.WebMessageReceived += OnMessage;
            StartBackend(data);
            core.Navigate("https://" + Ui + "/index.html");
        }
        catch (Exception error)
        {
            if (IsDisposed) return;
            // Initialization precedes capture and import. Close any idle backend before fallback.
            CloseInput();
            Launch.Legacy(error);
            mayClose = true;
            Close();
        }
    }

    private static CoreWebView2WebResourceResponse AudioResponse(CoreWebView2Environment env, string audio,
        Uri uri, CoreWebView2WebResourceRequest request)
    {
        // Virtual folder mapping takes precedence over WebResourceRequested. Route
        // the media host ourselves so only the three known WAV tracks are exposed.
        var route = Regex.Match(uri.AbsolutePath, @"\A/([a-f0-9]{32})/(chamada|microfone|arquivo)\.wav\z");
        if (!route.Success || (request.Method != "GET" && request.Method != "HEAD"))
            return env.CreateWebResourceResponse(null, 404, "Not Found", "");
        string folder = Path.Combine(audio, route.Groups[1].Value);
        string path = Path.Combine(folder, route.Groups[2].Value + ".wav");
        try {
            if (!File.Exists(path) || (File.GetAttributes(folder) & FileAttributes.ReparsePoint) != 0 ||
                (File.GetAttributes(path) & FileAttributes.ReparsePoint) != 0)
                return env.CreateWebResourceResponse(null, 404, "Not Found", "");
            long length = new FileInfo(path).Length;
            long first = 0, last = length - 1;
            bool partial = request.Headers.Contains("Range");
            string headers = "Content-Type: audio/wav\r\nAccept-Ranges: bytes\r\nCache-Control: no-store\r\n" +
                             "Access-Control-Allow-Origin: https://app.outvoice.local\r\n";
            if (partial) {
                var range = Regex.Match(request.Headers.GetHeader("Range"), @"\Abytes=(\d*)-(\d*)\z");
                string left = range.Groups[1].Value, right = range.Groups[2].Value;
                long n;
                bool valid = range.Success && (left.Length != 0 || right.Length != 0);
                if (left.Length == 0) {
                    valid = valid && Int64.TryParse(right, out n) && n > 0;
                    if (valid) first = Math.Max(0, length - Int64.Parse(right));
                } else {
                    valid = valid && Int64.TryParse(left, out first);
                    if (right.Length != 0) {
                        valid = valid && Int64.TryParse(right, out n);
                        if (valid) last = Math.Min(last, Int64.Parse(right));
                    }
                }
                if (!valid || first > last || first >= length)
                    return env.CreateWebResourceResponse(null, 416, "Range Not Satisfiable",
                                                         headers + "Content-Range: bytes */" + length + "\r\n");
                headers += "Content-Range: bytes " + first + "-" + last + "/" + length + "\r\n";
            }
            long count = last - first + 1;
            Stream body = request.Method == "HEAD" ? null : new AudioSlice(path, first, count);
            return env.CreateWebResourceResponse(body, partial ? 206 : 200, partial ? "Partial Content" : "OK",
                                                 headers + "Content-Length: " + count + "\r\n");
        } catch (IOException) { return env.CreateWebResourceResponse(null, 404, "Not Found", ""); }
        catch (UnauthorizedAccessException) { return env.CreateWebResourceResponse(null, 403, "Forbidden", ""); }
    }

    private void StartBackend(string data)
    {
        string script = Path.Combine(Launch.Root, @"app\desktop_service.py");
        if (!File.Exists(script)) throw new FileNotFoundException("Serviço local ausente.");
        var info = new ProcessStartInfo(Launch.Python("python.exe"),
                                        "-s -X utf8 -u \"" + script + "\"") {
            WorkingDirectory = Launch.Root, CreateNoWindow = true, UseShellExecute = false,
            RedirectStandardInput = true, RedirectStandardOutput = true, RedirectStandardError = true,
            StandardOutputEncoding = Encoding.UTF8, StandardErrorEncoding = Encoding.UTF8
        };
        info.EnvironmentVariables["VOZES_DADOS"] = data;
        info.EnvironmentVariables["PYTHONIOENCODING"] = "utf-8";
        service = Process.Start(info);
        input = new StreamWriter(service.StandardInput.BaseStream, new UTF8Encoding(false)) { AutoFlush = true };
        ReadErrors();
        ReadReplies();
    }

    private async void ReadErrors()
    {
        try {
            string line;
            while ((line = await service.StandardError.ReadLineAsync()) != null)
                if (!String.IsNullOrWhiteSpace(line)) lastError = line.Substring(0, Math.Min(line.Length, 350));
        } catch (Exception) { /* The form may already have closed the pipes. */ }
    }

    private async void ReadReplies()
    {
        try {
            string line;
            while ((line = await service.StandardOutput.ReadLineAsync()) != null)
            {
                var packet = json.Deserialize<Dictionary<string, object>>(line);
                object value;
                TaskCompletionSource<object> waiter;
                if (packet.TryGetValue("id", out value) && value is string &&
                    pending.TryGetValue((string)value, out waiter)) {
                    pending.Remove((string)value);
                    if (packet.TryGetValue("error", out value)) waiter.TrySetException(new IOException(Convert.ToString(value)));
                    else if (packet.TryGetValue("result", out value)) waiter.TrySetResult(value);
                    else waiter.TrySetException(new IOException("Resposta inválida do serviço local."));
                } else if (packet.ContainsKey("event")) Post(packet);
            }
        } catch (Exception e) { lastError = e.Message; }
        backendClosed = true;
        var failure = new IOException("O serviço local foi encerrado." + (String.IsNullOrEmpty(lastError) ? "" : " " + lastError));
        var remaining = new List<TaskCompletionSource<object>>(pending.Values);
        pending.Clear();
        foreach (var waiter in remaining) waiter.TrySetException(failure);
    }

    private async Task<object> Call(string method, IDictionary<string, object> args)
    {
        if (backendClosed || input == null) throw new IOException("O serviço local está indisponível. " + lastError);
        string token = (++serial).ToString(System.Globalization.CultureInfo.InvariantCulture);
        string request = json.Serialize(new { id = token, method = method, @params = args });
        var waiter = new TaskCompletionSource<object>(TaskCreationOptions.RunContinuationsAsynchronously);
        pending.Add(token, waiter);
        try {
            await writeLock.WaitAsync();
            try { await input.WriteLineAsync(request); }
            finally { writeLock.Release(); }
            return await waiter.Task;
        } finally { pending.Remove(token); }
    }

    private void Post(object message)
    {
        if (!IsDisposed && browser.CoreWebView2 != null && IsDocument(browser.CoreWebView2.Source))
            browser.CoreWebView2.PostWebMessageAsJson(json.Serialize(message));
    }

    private async void OnMessage(object sender, CoreWebView2WebMessageReceivedEventArgs e)
    {
        if (!IsDocument(e.Source) || !IsDocument(browser.CoreWebView2.Source)) return;
        object id = null;
        try {
            var req = json.Deserialize<Dictionary<string, object>>(e.WebMessageAsJson);
            object op, parameters;
            if (!req.TryGetValue("id", out id) || !(id is int || id is long || id is string) ||
                !req.TryGetValue("method", out op) || !(op is string)) return;
            var args = req.TryGetValue("params", out parameters) ? parameters as Dictionary<string, object>
                                                                 : new Dictionary<string, object>();
            if (args == null) throw new ArgumentException("Parâmetros inválidos.");
            string method = (string)op;
            object result;
            switch (method) {
                case "appearance":
                    object theme;
                    if (!args.TryGetValue("theme", out theme) || !(theme is string) ||
                        ((string)theme != "dark" && (string)theme != "light"))
                        throw new ArgumentException("Tema desconhecido.");
                    ApplyAppearance((string)theme == "dark");
                    result = true;
                    break;
                case "pickFile":
                    using (var picker = new OpenFileDialog { Title = "Importar áudio ou vídeo", CheckFileExists = true,
                        Filter = "Áudio e vídeo|*.wav;*.m4a;*.mp3;*.mp4;*.mkv;*.webm;*.ogg;*.flac;*.aac;*.avi|Todos os arquivos|*.*" })
                        result = picker.ShowDialog(this) == DialogResult.OK ? picker.FileName : null;
                    break;
                case "copy":
                    object text;
                    if (!args.TryGetValue("text", out text) || !(text is string) || ((string)text).Length == 0)
                        throw new ArgumentException("Não há texto para copiar.");
                    Clipboard.SetText((string)text);
                    result = true;
                    break;
                case "shutdown": throw new InvalidOperationException("Use o botão de fechar da janela.");
                default: result = await Call(method, args); break;
            }
            Post(new { id = id, result = result });
        } catch (Exception ex) {
            if (id != null) Post(new { id = id, error = ex.Message });
        }
    }

    private async void OnClosing(object sender, FormClosingEventArgs e)
    {
        if (mayClose || service == null || backendClosed) return;
        e.Cancel = true;
        if (askingClose) return;
        askingClose = true;
        try {
            var status = await Call("shutdown", new Dictionary<string, object> { {"confirm", false} }) as Dictionary<string, object>;
            object busy, prompt;
            if (status != null && status.TryGetValue("needsConfirmation", out busy) && Object.Equals(busy, true)) {
                string question = status.TryGetValue("message", out prompt) ? Convert.ToString(prompt) : "Há uma operação em andamento. Encerrar o OutVoice?";
                if (MessageBox.Show(this, question, "OutVoice", MessageBoxButtons.YesNo, MessageBoxIcon.Question,
                                    MessageBoxDefaultButton.Button2) != DialogResult.Yes) return;
                await Call("shutdown", new Dictionary<string, object> { {"confirm", true} });
            }
        } catch (Exception err) {
            if (!backendClosed && MessageBox.Show(this, err.Message + "\nFechar a janela?", "OutVoice",
                    MessageBoxButtons.YesNo, MessageBoxIcon.Question, MessageBoxDefaultButton.Button2) != DialogResult.Yes) return;
        } finally { askingClose = false; }
        mayClose = true;
        CloseInput();
        BeginInvoke(new Action(Close));
    }

    private void CloseInput()
    {
        if (input != null) { try { input.Dispose(); } catch (IOException) { } input = null; }
    }

    protected override void Dispose(bool disposing)
    {
        if (disposing) { CloseInput(); if (service != null) service.Dispose(); }
        base.Dispose(disposing);
    }
}

// Expose a seekable HTTP byte range without retaining a recording in RAM.
internal sealed class AudioSlice : Stream
{
    private readonly FileStream file;
    private readonly long start, size;
    internal AudioSlice(string path, long start, long size)
    {
        this.start = start; this.size = size;
        file = new FileStream(path, FileMode.Open, FileAccess.Read, FileShare.ReadWrite | FileShare.Delete);
        file.Position = start;
    }
    public override bool CanRead { get { return true; } }
    public override bool CanSeek { get { return true; } }
    public override bool CanWrite { get { return false; } }
    public override long Length { get { return size; } }
    public override long Position {
        get { return file.Position - start; }
        set { Seek(value, SeekOrigin.Begin); }
    }
    public override int Read(byte[] buffer, int offset, int count)
    {
        return file.Read(buffer, offset, (int)Math.Min(count, size - Position));
    }
    public override long Seek(long offset, SeekOrigin origin)
    {
        long basis = origin == SeekOrigin.Begin ? 0 : origin == SeekOrigin.Current ? Position : size;
        long target = checked(basis + offset);
        if (target < 0 || target > size) throw new IOException("Posição inválida no áudio.");
        file.Position = checked(start + target);
        return target;
    }
    public override void Flush() { }
    public override void Write(byte[] buffer, int offset, int count) { throw new NotSupportedException(); }
    public override void SetLength(long value) { throw new NotSupportedException(); }
    protected override void Dispose(bool disposing) { if (disposing) file.Dispose(); base.Dispose(disposing); }
}
