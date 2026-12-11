# ClaySim PC setup: creates Documents\ClaySim, copies the tracker in, records PC specs.
# Run from this folder:  powershell -ExecutionPolicy Bypass -File setup-pc.ps1
$ErrorActionPreference = 'SilentlyContinue'
$root = Join-Path ([Environment]::GetFolderPath('MyDocuments')) 'ClaySim'
New-Item -ItemType Directory -Force -Path $root, "$root\tracker", "$root\unreal", "$root\courses" | Out-Null
Copy-Item "$PSScriptRoot\..\tracker\*" "$root\tracker" -Force

$o = @()
$cpu = Get-CimInstance Win32_Processor | Select-Object -First 1
$o += "CPU:  $($cpu.Name.Trim()) ($($cpu.NumberOfCores) cores / $($cpu.NumberOfLogicalProcessors) threads)"
$o += "RAM:  {0:N0} GB" -f ((Get-CimInstance Win32_ComputerSystem).TotalPhysicalMemory / 1GB)
# Real VRAM (Win32_VideoController caps at 4 GB, so read the driver registry)
Get-ItemProperty 'HKLM:\SYSTEM\ControlSet001\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}\0*' |
  Where-Object DriverDesc | ForEach-Object {
    $o += "GPU:  $($_.DriverDesc)  {0:N0} GB VRAM  driver $($_.DriverVersion)" -f ($_.'HardwareInformation.qwMemorySize' / 1GB) }
if (Get-Command nvidia-smi) { $o += "nvidia-smi: " + (nvidia-smi --query-gpu=name,memory.total,driver_version --format=csv,noheader) }
Get-CimInstance Win32_LogicalDisk -Filter 'DriveType=3' | ForEach-Object {
  $o += "Disk {0} {1:N0} GB free of {2:N0} GB" -f $_.DeviceID, ($_.FreeSpace / 1GB), ($_.Size / 1GB) }
Get-PhysicalDisk | ForEach-Object { $o += "  Drive: $($_.FriendlyName) $($_.MediaType) $($_.BusType)" }
Get-CimInstance Win32_VideoController | ForEach-Object {
  $o += "Display: $($_.CurrentHorizontalResolution)x$($_.CurrentVerticalResolution) @ $($_.CurrentRefreshRate) Hz" }
$o += "Windows: " + (Get-CimInstance Win32_OperatingSystem).Caption
# Unreal Engine installs (Epic launcher list + registry)
$dat = 'C:\ProgramData\Epic\UnrealEngineLauncher\LauncherInstalled.dat'
if (Test-Path $dat) { (Get-Content $dat | ConvertFrom-Json).InstallationList |
  Where-Object AppName -like 'UE_*' | ForEach-Object { $o += "Unreal: $($_.AppName) at $($_.InstallLocation)" } }
Get-ChildItem 'HKLM:\SOFTWARE\EpicGames\Unreal Engine' | ForEach-Object {
  $o += "Unreal (registry): $($_.PSChildName) at $((Get-ItemProperty $_.PSPath).InstalledDirectory)" }
$py = (python --version) 2>&1; $o += "Python: $py"
$o += "Cameras: " + ((Get-CimInstance Win32_PnPEntity | Where-Object { $_.PNPClass -in 'Camera','Image' }).Name -join '; ')

$o | Set-Content "$root\pc-specs.txt"
$o | Set-Clipboard
$o
Write-Host "`nCreated $root. Specs saved to pc-specs.txt and copied to the clipboard - paste them into the chat." -ForegroundColor Green
