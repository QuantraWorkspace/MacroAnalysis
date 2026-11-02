# Install the freshly built installer on this Windows runner and prove the app really runs. A failure stops the release.
$ErrorActionPreference = 'Stop'

$installer = Get-ChildItem dist\KairosMacroTerminal-Setup-*.exe | Select-Object -First 1
Write-Host "Installing $($installer.Name)"
Start-Process $installer.FullName -ArgumentList '/S' -Wait

$exe = Get-ChildItem "$env:LOCALAPPDATA\Programs" -Recurse -Filter 'Kairos Macro Terminal.exe' | Select-Object -First 1
if (-not $exe) { throw 'The installer did not put the app under LOCALAPPDATA\Programs.' }
$resources = Join-Path $exe.DirectoryName 'resources'

$env:PYTHONUTF8 = '1'
& "$resources\python\python.exe" .github\windows_smoke.py "$resources\kairos"
if ($LASTEXITCODE -ne 0) { throw 'The Python checks failed.' }
Remove-Item Env:PYTHONUTF8

$app = Start-Process $exe.FullName -PassThru
Start-Sleep -Seconds 45
if ($app.HasExited) { throw "The app quit by itself with exit code $($app.ExitCode)." }

$data = "$env:APPDATA\Kairos Macro Terminal"
$log = "$data\.local\logs\app.log"
if (-not (Test-Path $log)) { throw "No app log at $log." }
$text = Get-Content $log -Raw
Write-Host $text
if ($text -notmatch '"scope":"app"') { throw 'The app log has no start line.' }
if ($text -match 'main\.uncaught|"scope":"crash"|render-process-gone') { throw 'The app log shows a crash.' }
if (-not (Test-Path "$data\data\quantra.db")) { throw 'The database was not created in the app data folder.' }
if (Test-Path "$resources\kairos\.local") { throw 'User data was written inside the install folder.' }

Stop-Process -Id $app.Id -Force
Write-Host 'Windows install test passed.'
