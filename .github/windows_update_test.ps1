# Install an older published release, give it saved data, let it update itself, and check the data survived.
# Releases before the rename were called "Kairos Macro Terminal": the old installer, exe and data folder keep that name,
# and the updated app must find the same data in its own "Macro Terminal" folder (copied on its first start).
param([Parameter(Mandatory)][string]$FromVersion)
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'

$name = "KairosMacroTerminal-Setup-$FromVersion.exe"
Invoke-WebRequest "https://github.com/QuantraWorkspace/kairos-releases/releases/download/v$FromVersion/$name" -OutFile $name
Start-Process ".\$name" -ArgumentList '/S' -Wait
$exe = Get-ChildItem "$env:LOCALAPPDATA\Programs" -Recurse -Filter 'Kairos Macro Terminal.exe' | Select-Object -First 1
if (-not $exe) { throw 'The old version did not install.' }
$exePath = $exe.FullName
Write-Host "Installed $((Get-Item $exePath).VersionInfo.ProductVersion)"

# What must survive: a saved key and the journal
$data = "$env:APPDATA\Kairos Macro Terminal"
$newData = "$env:APPDATA\Macro Terminal"
New-Item -ItemType Directory -Force "$data\.local\workspace" | Out-Null
Set-Content "$data\.env" 'FRED_API_KEY=keep-this-key' -NoNewline
$journal = '{"version":1,"preferences":{"indicators":["cpi","jobs","treasury"],"goldTimeframe":"1h","releaseAlertMinutes":0,"marker":"keep-this-journal"},"trades":{}}'
Set-Content "$data\.local\workspace\journal.json" $journal -NoNewline

$app = Start-Process $exePath -PassThru
$log = "$data\.local\logs\app.log"
$deadline = (Get-Date).AddMinutes(5)
do {
  Start-Sleep -Seconds 5
  $text = if (Test-Path $log) { Get-Content $log -Raw } else { '' }
  if ($app.HasExited) { throw "The app quit before updating.`n$text" }
} until ($text -match 'downloaded v' -or (Get-Date) -gt $deadline)
if ($text -notmatch 'downloaded v') { throw "The update never finished downloading.`n$text" }
Write-Host $text

# Closing the window is what installs the update
$app.Refresh()
if (-not $app.CloseMainWindow()) { throw 'Could not close the app window.' }
$app.WaitForExit(30000) | Out-Null

$deadline = (Get-Date).AddMinutes(3)
do {
  Start-Sleep -Seconds 5
  $newExe = Get-ChildItem "$env:LOCALAPPDATA\Programs" -Recurse -Filter 'Macro Terminal.exe' -ErrorAction SilentlyContinue | Select-Object -First 1
  if ($newExe) { $exePath = $newExe.FullName }
  $version = if (Test-Path $exePath) { (Get-Item $exePath).VersionInfo.ProductVersion } else { '' }
} until (($version -and [version]$version -gt [version]$FromVersion) -or (Get-Date) -gt $deadline)
if (-not $version -or [version]$version -le [version]$FromVersion) { throw "Still on version '$version' after closing the app." }
Write-Host "Updated $FromVersion -> $version"
# The new exe lands before the installer has finished copying the bundled Python; wait for the installer to exit
$started = Get-Date
$deadline = $started.AddMinutes(3)
while ((Get-Process | Where-Object { $_.Path -like '*macro-terminal-updater*' }) -and (Get-Date) -lt $deadline) { Start-Sleep -Seconds 2 }
Write-Host "Installer finished $([int]((Get-Date) - $started).TotalSeconds)s after the new exe appeared"

Get-Process 'Kairos Macro Terminal', 'Macro Terminal' -ErrorAction SilentlyContinue | Stop-Process -Force
$app2 = Start-Process $exePath -PassThru
Start-Sleep -Seconds 20
if (-not (Test-Path "$newData\.env")) { throw "The updated app did not copy the old data folder to $newData." }
if ((Get-Content "$newData\.env" -Raw) -notmatch 'keep-this-key') { throw 'The saved key was lost.' }
if ((Get-Content "$newData\.local\workspace\journal.json" -Raw) -notmatch 'keep-this-journal') { throw 'The journal was lost.' }
Write-Host 'Saved key and journal survived the rename.'
Stop-Process -Id $app2.Id -Force
$data = $newData
$log = "$data\.local\logs\app.log"
$before = (Get-Content $log).Count
$app2 = Start-Process $exePath -PassThru
Start-Sleep -Seconds 20
if ($app2.HasExited) { throw "The updated app quit by itself with exit code $($app2.ExitCode)." }
Stop-Process -Id $app2.Id -Force
$after = (Get-Content $log | Select-Object -Skip $before) -join "`n"
Write-Host $after
if ($after -notmatch '"scope":"app"') { throw 'The updated app did not log its start.' }
if ($after -match '"level":"error"') { throw 'The updated app logged an error.' }
Write-Host 'Update test passed.'
