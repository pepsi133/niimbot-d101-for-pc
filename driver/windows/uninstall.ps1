# Removes the printer and the driver. Run it in a PowerShell window with "Run as administrator".
#Requires -RunAsAdministrator
param([string]$Name = 'NIIMBOT D101')

Remove-Printer -Name $Name -ErrorAction SilentlyContinue
Get-Process niimbot-d101-service, niimbot-d101-app -ErrorAction SilentlyContinue | Stop-Process -Force
Start-Sleep 1
Unregister-ScheduledTask niimbot-d101 -Confirm:$false -ErrorAction SilentlyContinue
Remove-ItemProperty 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Run' niimbot-d101 -ErrorAction SilentlyContinue
Remove-Item 'HKLM:\SOFTWARE\niimbot-d101-app' -ErrorAction SilentlyContinue
Remove-Item "$env:LOCALAPPDATA\niimbot-d101-app.state", "$env:ProgramFiles\niimbot-d101" -Recurse -Force -ErrorAction SilentlyContinue
'Removed.'
