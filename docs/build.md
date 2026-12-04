# Build OutVoice on Windows

Use Windows 10 or 11 on x64, a writable checkout, and PowerShell 5.1 or later. Install 64-bit CPython 3.11 with pip, venv and Tcl/Tk. The launcher builds with the C# compiler provided by the 64-bit .NET Framework 4.8. The desktop interface uses Microsoft Edge WebView2 Evergreen Runtime. [Python for Windows](https://www.python.org/downloads/windows/) · [.NET Framework](https://dotnet.microsoft.com/en-us/download/dotnet-framework/net48) · [WebView2 Runtime](https://developer.microsoft.com/en-us/microsoft-edge/webview2/)

## Install and launch

In PowerShell, open the repository root and run the following commands. Setup installs the Python wheels into `.venv` and compiles `OutVoice.exe`. The separate model download supplies the local speech and speaker-processing assets.

```powershell
.\scripts\setup.ps1
.\.venv\Scripts\python.exe .\scripts\fetch-models.py
.\OutVoice.exe
```

Setup uses Python 3.11 on PATH or the Windows `py -3.11` launcher. To select an installed interpreter explicitly, pass its executable path with `-Python`. You can open the desktop and inspect an empty library before downloading the models. Audio processing needs the model files in `modelos\`. See the available model download options with the following command.

```powershell
.\.venv\Scripts\python.exe .\scripts\fetch-models.py --help
```

The checkout must stay together. The launcher reads `app\` and `.venv\` next to the executable. It starts the Tk interface if WebView2 fails to initialize. The default library lives in `dados\` next to the executable. Copy that directory when backing up your recordings and transcripts.

## Rebuild the host

Close OutVoice and run the build script after editing `app\Launch.cs` or its manifest.

```powershell
.\scripts\build-host.ps1
```

The script fetches Microsoft.Web.WebView2 1.0.3537.50 from NuGet, verifies its SHA-256, and caches the package in `.build\`. It extracts the x64 loader, .NET assemblies and license notices into `app\native\`. Later builds can reuse the verified package offline. [Microsoft.Web.WebView2 1.0.3537.50](https://www.nuget.org/packages/Microsoft.Web.WebView2/1.0.3537.50)

## Connect Codex or another MCP client

With Codex CLI on PATH, run the following command to register the `outvoice` stdio server in your Codex configuration. Run it again after moving or cloning the project into a different directory. A moved checkout also needs a newly created virtual environment.

```powershell
.\scripts\setup.ps1 -RegisterCodex
codex mcp get outvoice
```

For another MCP client, open OutVoice's connection dialog and copy the configuration for your library. The command points to the checkout's absolute `.venv\Scripts\python.exe` path and passes `-s -X utf8` followed by the absolute path to `app\mcp_server.py`. The MCP server can query an existing library with the desktop closed.
