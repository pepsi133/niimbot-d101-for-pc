# Builds the driver for Windows x64 into driver\windows\out. Needs Visual Studio 2022 (or its Build Tools)
# with "Desktop development with C++".
param([switch]$Test)	# also build niimbot-d101-app-test.exe, which accepts a fake printer

$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
# PAPPL 1.4.13 plus later fixes of the branch v1.4.x: 1.4.13 itself answers every second request only
# after 30 seconds. Use a release again when there is a newer one.
$pappl = 'fb915069aba5beb64c3cf2df895cad766dc02e0e'
$driver = Split-Path $PSScriptRoot
$work = Join-Path $PSScriptRoot 'build'
$out = Join-Path $PSScriptRoot 'out'
if (Test-Path $out) { Remove-Item $out -Recurse -Force }
New-Item -ItemType Directory -Force $work, "$out\licenses" | Out-Null

function Get-Checked($url, $file, $sha256) {
    if (-not (Test-Path $file)) { Invoke-WebRequest $url -OutFile $file -UseBasicParsing }
    if ((Get-FileHash $file -Algorithm SHA256).Hash -ne $sha256) { throw "Wrong checksum: $file" }
}

function Invoke-Tool {
    & $args[0] $args[1..($args.Count - 1)]
    if ($LASTEXITCODE) { throw "$($args[0]) failed with code $LASTEXITCODE" }
}

$vswhere = "${env:ProgramFiles(x86)}\Microsoft Visual Studio\Installer\vswhere.exe"
$vs = & $vswhere -latest -products * -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath
if (-not $vs) { throw 'Visual Studio with the C++ tools is not installed.' }
cmd /c "`"$vs\VC\Auxiliary\Build\vcvars64.bat`" >nul && set" | ForEach-Object {
    $name, $value = $_ -split '=', 2
    Set-Item "env:$name" $value
}

# PAPPL and its libraries
Get-Checked "https://github.com/michaelrsweet/pappl/archive/$pappl.zip" `
    "$work\pappl.zip" 'fd44c470553671e522fc7b03e2fea698247e5d83a9d6a5e626df801906c991f3'
Get-Checked 'https://dist.nuget.org/win-x86-commandline/v6.14.0/nuget.exe' `
    "$work\nuget.exe" '92dbed160ddee0f64b901e907439e021211b428e57c089ecc12fc38dcc4bd9a5'
$source = "$work\pappl-$pappl"
if (-not (Test-Path $source)) { Expand-Archive "$work\pappl.zip" $work }
$vcnet = "$source\vcnet"
Invoke-Tool "$work\nuget.exe" restore "$vcnet\packages.config" -PackagesDirectory "$vcnet\packages" `
    -Source https://api.nuget.org/v3/index.json -NonInteractive
Invoke-Tool msbuild "$vcnet\libpappl1.vcxproj" /m /nologo /v:minimal /p:Configuration=Release /p:Platform=x64 `
    /p:PlatformToolset=v143

# The driver
$packages = Get-ChildItem "$vcnet\packages" -Directory
$cups = ($packages | Where-Object Name -match '^libcups2_native\.\d').FullName
$library = (Get-ChildItem $vcnet -Recurse -Filter libpappl1.lib | Where-Object FullName -match 'Release' | Select-Object -First 1).FullName
$includes = "/I$source", "/I$cups\build\native\include"
$libraries = $library, "$cups\build\native\lib\x64\Release\libcups2.lib", 'ws2_32.lib', 'advapi32.lib'
$options = '/nologo', '/std:c11', '/O2', '/W3', '/MD', '/D_CRT_SECURE_NO_WARNINGS', '/D_WINSOCK_DEPRECATED_NO_WARNINGS'

function Build-App($name, $subsystem, $extra) {
    Push-Location $work
    Invoke-Tool cl @options @extra @includes "/Fe:$out\$name.exe" "$driver\app.c" "$driver\d101.c" /link @libraries @subsystem
    Pop-Location
}
Build-App niimbot-d101-app @() @()
# The same program without a console window, for the start at logon.
Build-App niimbot-d101-service @('/SUBSYSTEM:WINDOWS', '/ENTRY:mainCRTStartup') @('/DD101_SERVICE')
if ($Test) { Build-App niimbot-d101-app-test @() @('/DD101_TEST_TRANSPORT') }

Copy-Item (Join-Path (Split-Path $library) 'libpappl1.dll') $out
$packages | Where-Object Name -match 'redist|libjpeg' | ForEach-Object {
    Get-ChildItem $_.FullName -Recurse -Filter *.dll |
        Where-Object { $_.FullName -match '\\x64\\(v142\\)?Release\\' -and $_.Name -ne 'turbojpeg.dll' } |
        Copy-Item -Destination $out
}
# The C runtime, for computers without the Visual C++ Redistributable
Copy-Item "$env:VCToolsRedistDir\x64\Microsoft.VC*.CRT\vcruntime140*.dll" $out
Copy-Item "$PSScriptRoot\install.ps1", "$PSScriptRoot\uninstall.ps1" $out

# Licenses
$repo = Split-Path $driver
Copy-Item "$repo\LICENSE", "$repo\NOTICE", "$PSScriptRoot\THIRD-PARTY.txt" $out
Copy-Item "$source\LICENSE" "$out\licenses\pappl-and-cups.txt"
Copy-Item "$source\NOTICE" "$out\licenses\pappl-notice.txt"
Copy-Item (Get-ChildItem "$vcnet\packages\libjpeg*\build\native\LICENSE.md") "$out\licenses\libjpeg-turbo.txt"
Get-Checked 'https://raw.githubusercontent.com/pnggroup/libpng/v1.6.30/LICENSE' `
    "$out\licenses\libpng.txt" '970a16966696bc6032e43b528c9953e8a90e1471f26494e13cc9c8995297a102'
Get-Checked 'https://raw.githubusercontent.com/madler/zlib/v1.2.11/README' `
    "$out\licenses\zlib.txt" '7960b6b1cc63e619abb77acaea5427159605afee8c8b362664f4effc7d7f7d15'
Get-Checked 'https://raw.githubusercontent.com/libressl/openbsd/957b416fcc0cd2f7270c0e5bd46531fc0cf752aa/src/lib/libssl/LICENSE' `
    "$out\licenses\libressl.txt" '9853507b8821c3f277aa60bf554eade41441ef06b2df538d247183ad28789b7f'
Get-ChildItem $out | Select-Object Name, Length
