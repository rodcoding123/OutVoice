#Requires -Version 5.1
[CmdletBinding()]
param()

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$app = Join-Path $root 'app'
$build = Join-Path $root '.build'
$native = Join-Path $app 'native'
$compiler = Join-Path $env:WINDIR 'Microsoft.NET\Framework64\v4.0.30319\csc.exe'
if (-not (Test-Path -LiteralPath $compiler -PathType Leaf)) {
    throw 'Install the 64-bit .NET Framework 4.8 on Windows before building OutVoice.'
}

$version = '1.0.3537.50'
$expectedHash = '5EA526BBD728ADDA0DA4D31219267E96460494A427E4894C4E09D9F320F4B9AA'
$filename = "microsoft.web.webview2.$version.nupkg"
$package = Join-Path $build $filename
New-Item -ItemType Directory -Path $build, $native -Force | Out-Null
if (-not (Test-Path -LiteralPath $package -PathType Leaf) -or
    (Get-FileHash -LiteralPath $package -Algorithm SHA256).Hash -ne $expectedHash) {
    $download = Join-Path $build ("$filename." + [guid]::NewGuid().ToString('N') + '.download')
    try {
        $uri = "https://api.nuget.org/v3-flatcontainer/microsoft.web.webview2/$version/$filename"
        Invoke-WebRequest -UseBasicParsing -Uri $uri -OutFile $download
        if ((Get-FileHash -LiteralPath $download -Algorithm SHA256).Hash -ne $expectedHash) {
            throw "The SHA-256 of Microsoft.Web.WebView2 $version differs from the pinned package."
        }
        Move-Item -LiteralPath $download -Destination $package -Force
    } finally {
        if (Test-Path -LiteralPath $download) { Remove-Item -LiteralPath $download }
    }
}

Add-Type -AssemblyName System.IO.Compression.FileSystem
$archive = [IO.Compression.ZipFile]::OpenRead($package)
try {
    foreach ($name in @(
        'lib/net462/Microsoft.Web.WebView2.Core.dll',
        'lib/net462/Microsoft.Web.WebView2.WinForms.dll',
        'build/native/x64/WebView2Loader.dll',
        'LICENSE.txt',
        'NOTICE.txt'
    )) {
        $entry = $archive.GetEntry($name)
        $destination = Join-Path $native $entry.Name
        [IO.Compression.ZipFileExtensions]::ExtractToFile($entry, $destination, $true)
    }
} finally {
    $archive.Dispose()
}

$binary = Join-Path $build 'OutVoice.exe'
$arguments = @(
    '/nologo', '/target:winexe', '/optimize+', '/platform:x64', '/utf8output', '/codepage:65001',
    "/out:$binary", "/win32manifest:$app\Launch.manifest", "/win32icon:$app\web\vozes.ico",
    '/reference:System.dll', '/reference:System.Core.dll', '/reference:System.Web.Extensions.dll',
    '/reference:System.Drawing.dll', '/reference:System.Windows.Forms.dll',
    "/reference:$native\Microsoft.Web.WebView2.Core.dll", "/reference:$native\Microsoft.Web.WebView2.WinForms.dll",
    "$app\Launch.cs"
)
& $compiler @arguments
if ($LASTEXITCODE -ne 0) { throw 'OutVoice host compilation failed.' }
Copy-Item -LiteralPath $binary -Destination (Join-Path $root 'OutVoice.exe') -Force
Write-Host 'Built OutVoice.exe.'
