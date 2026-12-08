param(
    [Parameter(Mandatory)][string]$Project,
    [Parameter(Mandatory)][string]$Editor,
    [int]$Port = 8768
)
$ErrorActionPreference = 'Stop'
$projectPath = (Resolve-Path -LiteralPath $Project).Path
$editorPath = (Resolve-Path -LiteralPath $Editor).Path
$binaries = Split-Path (Split-Path $editorPath)
$python = (Resolve-Path -LiteralPath (Join-Path $binaries 'ThirdParty\Python3\Win64\python.exe')).Path
$studioDir = Join-Path (Split-Path $projectPath) 'Saved/ALCT/Desktop'
New-Item -ItemType Directory -Force $studioDir | Out-Null
$version = '1.0.2903.40'
$sdk = Join-Path $env:LOCALAPPDATA "ALCT/SDK/WebView2-$version"
$assemblyDir = Join-Path $sdk 'lib/net462'
if (!(Test-Path (Join-Path $assemblyDir 'Microsoft.Web.WebView2.WinForms.dll'))) {
    $archive = Join-Path $env:TEMP "alct-webview2-$version.zip"
    $suffix = "microsoft.web.webview2/$version/microsoft.web.webview2.$version.nupkg"
    try { Invoke-WebRequest "https://api.nuget.org/v3-flatcontainer/$suffix" -OutFile $archive -ErrorAction Stop }
    catch { Invoke-WebRequest "https://pkgs.dev.azure.com/dnceng/public/_packaging/dotnet-public/nuget/v3/flat2/$suffix" -OutFile $archive }
    if ((Get-FileHash $archive).Hash -ne 'EF128016DD1E51C59178C827ED5B8AA3322C57AFA8675D930F8109505542AD74') {
        throw 'WebView2 SDK SHA-256 mismatch.'
    }
    Expand-Archive -LiteralPath $archive -DestinationPath $sdk -Force
}
$core = Join-Path $assemblyDir 'Microsoft.Web.WebView2.Core.dll'
$forms = Join-Path $assemblyDir 'Microsoft.Web.WebView2.WinForms.dll'
$exe = Join-Path $studioDir 'ALCTStudio.exe'
$compiler = Join-Path $env:WINDIR 'Microsoft.NET/Framework64/v4.0.30319/csc.exe'
& $compiler /nologo /target:winexe /platform:x64 /optimize+ "/out:$exe" "/r:$core" "/r:$forms" /r:System.Web.Extensions.dll /r:System.Windows.Forms.dll /r:System.Drawing.dll (Join-Path $PSScriptRoot 'desktop/Studio.cs')
if ($LASTEXITCODE) { throw 'ALCT Studio build failed.' }
$shelf = Join-Path $studioDir 'ALCTAssets.exe'
& $compiler /nologo /target:winexe /platform:x64 /optimize+ "/out:$shelf" "/r:$core" "/r:$forms" /r:System.Web.Extensions.dll /r:System.Windows.Forms.dll /r:System.Drawing.dll (Join-Path $PSScriptRoot 'desktop/Shelf.cs')
if ($LASTEXITCODE) { throw 'ALCT asset window build failed.' }
Copy-Item -LiteralPath $core,$forms,(Join-Path $sdk 'runtimes/win-x64/native/WebView2Loader.dll'),(Join-Path $sdk 'LICENSE.txt'),(Join-Path $sdk 'NOTICE.txt') -Destination $studioDir -Force
@{project=$projectPath;editor=$editorPath;python=$python;source=$PSScriptRoot;port=$Port} |
    ConvertTo-Json | Set-Content -LiteralPath (Join-Path $studioDir 'studio.json') -Encoding UTF8
@('@echo off','setlocal','set PYTHONUTF8=1',('set "PYTHONPATH={0};%PYTHONPATH%"' -f $PSScriptRoot),
    ('"{0}" -m alct_layout.live --config "%~dp0studio.json" %*' -f $python),'exit /b %errorlevel%') |
    Set-Content -LiteralPath (Join-Path $studioDir 'alct-cli.cmd') -Encoding Default
$desktop = [Environment]::GetFolderPath('DesktopDirectory')
$shortcutPath = Join-Path $desktop 'ALCT Paper Layout.lnk'
$shell = New-Object -ComObject WScript.Shell
$shortcut = $shell.CreateShortcut($shortcutPath)
$shortcut.TargetPath = $shelf
$shortcut.Arguments = ''
$shortcut.WorkingDirectory = $studioDir
$shortcut.Description = 'ALCT Paper Layout - ' + [IO.Path]::GetFileNameWithoutExtension($projectPath)
$shortcut.Save()
Write-Output $shortcutPath
