# Builds the driver for Windows x64 into driver\windows\out. Needs Visual Studio 2022 (or its Build Tools)
# with "Desktop development with C++" and its CMake tools, and Git.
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
Expand-Archive "$work\pappl.zip" $work -Force
# Without this, Git takes the paths from the top of our own repository, and skips the files silently.
$env:GIT_CEILING_DIRECTORIES = $work
Push-Location $source
Invoke-Tool git apply "$PSScriptRoot\pappl.patch"
Pop-Location
if (Select-String 'process it directly' "$source\pappl\job-ipp.c" -Quiet) { throw 'The PAPPL patch did not apply.' }
$vcnet = "$source\vcnet"
Invoke-Tool "$work\nuget.exe" restore "$vcnet\packages.config" -PackagesDirectory "$vcnet\packages" `
    -Source https://api.nuget.org/v3/index.json -NonInteractive
# NuGet has only old versions of zlib, libpng and libjpeg-turbo, with known security bugs. Build the
# current ones, and put them in the place of the old ones.
$new = "$work\new"
Get-Checked 'https://github.com/madler/zlib/archive/refs/tags/v1.3.2.zip' `
    "$work\zlib.zip" '31fd9fee98812abcf147d0e103bc4d2f983c35a8d7a807a328a299f3a74e0050'
Get-Checked 'https://github.com/pnggroup/libpng/archive/refs/tags/v1.6.59.zip' `
    "$work\libpng.zip" '6fd97a1e5e2ac55cec0a538a9800a351eb3844086736291844ebd12db72ba433'
Get-Checked 'https://github.com/libjpeg-turbo/libjpeg-turbo/archive/refs/tags/3.2.2.zip' `
    "$work\libjpeg.zip" 'fc8a5f329110052a1661528541e96dc4d77fcd9b0d02df32d679433b7a077ffa'
$zlib = "$work\zlib-1.3.2"
$libpng = "$work\libpng-1.6.59"
$libjpeg = "$work\libjpeg-turbo-3.2.2"
foreach ($name in 'zlib', 'libpng', 'libjpeg') {
    if (-not (Test-Path (Get-Variable $name -ValueOnly))) { Expand-Archive "$work\$name.zip" $work }
}
New-Item -ItemType Directory -Force "$new\bin", "$new\lib", "$new\include" | Out-Null
Push-Location $zlib
Invoke-Tool nmake /nologo /f win32\Makefile.msc SHAREDLIB=zlib.dll IMPLIB=zdll.lib zlib.dll
Copy-Item zlib.dll "$new\bin"
Copy-Item zdll.lib "$new\lib\zlib.lib"
Copy-Item zlib.h, zconf.h "$new\include"
Pop-Location

function Build-Library($folder) {
    Invoke-Tool cmake -S $folder -B "$folder\out" -G 'NMake Makefiles' -DCMAKE_BUILD_TYPE=Release "-DCMAKE_INSTALL_PREFIX=$new" @args
    Invoke-Tool cmake --build "$folder\out"
    Invoke-Tool cmake --install "$folder\out"
}
Build-Library $libpng -DPNG_STATIC=OFF -DPNG_TESTS=OFF -DPNG_TOOLS=OFF `
    "-DZLIB_INCLUDE_DIR=$new\include" "-DZLIB_LIBRARY=$new\lib\zlib.lib"
Build-Library $libjpeg -DENABLE_STATIC=OFF -DWITH_SIMD=OFF -DWITH_TURBOJPEG=OFF -DWITH_TOOLS=OFF

$old = Get-ChildItem "$vcnet\packages" -Recurse -File |
    Where-Object { $_.Extension -eq '.h' -or $_.FullName -match '\\x64\\(v142\\)?Release\\' }
foreach ($file in 'zlib.dll', 'zlib.lib', 'zlib.h', 'zconf.h', 'libpng16.dll', 'libpng16.lib', 'png.h', 'pngconf.h',
    'pnglibconf.h', 'jpeg62.dll', 'jpeg.lib', 'jpeglib.h', 'jmorecfg.h', 'jconfig.h', 'jerror.h') {
    $source_file = Get-ChildItem $new -Recurse -File -Filter $file | Select-Object -First 1
    $targets = @($old | Where-Object Name -eq $file)
    if (-not $source_file -or -not $targets) { throw "Cannot replace $file" }
    $targets | ForEach-Object { Copy-Item $source_file.FullName $_.FullName -Force }
}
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
Copy-Item "$zlib\LICENSE" "$out\licenses\zlib.txt"
Copy-Item "$libpng\LICENSE" "$out\licenses\libpng.txt"
Copy-Item "$libjpeg\LICENSE.md" "$out\licenses\libjpeg-turbo.txt"
Copy-Item "$libjpeg\README.ijg" "$out\licenses\libjpeg-turbo-ijg.txt"
Get-Checked 'https://raw.githubusercontent.com/libressl/openbsd/957b416fcc0cd2f7270c0e5bd46531fc0cf752aa/src/lib/libssl/LICENSE' `
    "$out\licenses\libressl.txt" '9853507b8821c3f277aa60bf554eade41441ef06b2df538d247183ad28789b7f'
Get-ChildItem $out | Select-Object Name, Length
