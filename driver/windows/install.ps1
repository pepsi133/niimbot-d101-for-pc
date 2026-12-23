# Installs the driver and adds the printer to Windows. Pair the printer in Settings first.
# Run it in the folder with niimbot-d101-app.exe, in a PowerShell window with "Run as administrator".
#Requires -RunAsAdministrator
param([string]$Name = 'NIIMBOT D101')

$ErrorActionPreference = 'Stop'
$target = "$env:ProgramFiles\niimbot-d101"
$app = "$target\niimbot-d101-app.exe"
$url = 'http://localhost:8101/ipp/print/label'

Get-Process niimbot-d101-service, niimbot-d101-app -ErrorAction SilentlyContinue | Stop-Process -Force
Start-Sleep 1
New-Item -ItemType Directory -Force $target | Out-Null
Copy-Item "$PSScriptRoot\*" $target -Recurse -Force -Exclude *-test.exe
# Without this, Windows asks at each logon if it may start a program from the internet.
Get-ChildItem $target -Recurse -File | Unblock-File

# The commands find the server through this key.
New-Item 'HKLM:\SOFTWARE\niimbot-d101-app' -Force | Out-Null
Set-ItemProperty 'HKLM:\SOFTWARE\niimbot-d101-app' port 8101 -Type DWord

# Start it at each logon, and now, as the logged-in user without administrator rights. A task starts at
# once. Windows starts the programs of the registry key Run later, and one after another.
Remove-ItemProperty 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Run' niimbot-d101 -ErrorAction SilentlyContinue	# version 0.1.0
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
    -ExecutionTimeLimit 0 -MultipleInstances Parallel -Priority 5
Register-ScheduledTask niimbot-d101 -Force -Settings $settings -Trigger (New-ScheduledTaskTrigger -AtLogOn) `
    -Action (New-ScheduledTaskAction "$target\niimbot-d101-service.exe") `
    -Principal (New-ScheduledTaskPrincipal -GroupId S-1-5-32-545 -RunLevel Limited) | Out-Null
Start-ScheduledTask niimbot-d101
$ready = $false
for ($i = 0; $i -lt 40 -and -not $ready; $i++) {
    Start-Sleep -Milliseconds 500
    try { $ready = (Invoke-WebRequest $url.Replace('/ipp/print/label', '/') -UseBasicParsing -TimeoutSec 5).StatusCode -eq 200 } catch { }
}
if (-not $ready) { throw 'The driver does not start. Are you logged in at the computer? Is another program using port 8101?' }

if ((& $app printers) -notcontains 'label') {
    $device = & $app devices | Where-Object { $_ -like 'd101://*' } | Select-Object -First 1
    if (-not $device) {
        throw 'No paired D101. Pair it in Settings > Bluetooth & devices, then run this script again.'
    }
    & $app add -d label -v $device -m niimbot_d101
    if ($LASTEXITCODE) { throw 'The driver cannot add the printer.' }
}

if (-not (Get-Printer -Name $Name -ErrorAction SilentlyContinue)) {
    $before = @(Get-Printer | ForEach-Object Name)
    Add-Printer -IppURL $url
    $new = Get-Printer | Where-Object Name -notin $before | Select-Object -First 1
    if ($new -and $new.Name -ne $Name) { Rename-Printer -Name $new.Name -NewName $Name }
}
"Done. Print to '$Name' from any program. Settings: http://localhost:8101/"
