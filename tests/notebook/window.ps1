# window.ps1 DIR: opens a notebook with the iceblood.exe and iceblood-notebook.exe in DIR, runs its cell, edits it by keys and fails if
# the window closes or the file doesn't have the edit. Needs a desktop. A screenshot goes to DIR\window.png.
param([Parameter(Mandatory)][string]$Dir)
$ErrorActionPreference = 'Stop'
$at = Join-Path ([IO.Path]::GetTempPath()) "notebook $PID"
New-Item -ItemType Directory $at | Out-Null
$file = "$at\numbers.sql"
[IO.File]::WriteAllText($file, "-- @numbers`nselect x, x % 7 as y from generate_series(1, 20000) t(x);`n")
$run = Start-Process "$Dir\iceblood.exe" -ArgumentList 'notebook', '--no-init', '--folder', "`"$at`"", "`"$file`"" -PassThru `
  -RedirectStandardOutput "$at\out.txt" -RedirectStandardError "$at\err.txt"
function Fail($why) { Get-Content "$at\err.txt", "$at\out.txt"; throw $why }

$window = $null
foreach ($i in 1..20) {
  Start-Sleep 1
  if ($run.HasExited) { Fail "closed with status $($run.ExitCode)" }
  $window = Get-Process iceblood-notebook -ErrorAction SilentlyContinue | Where-Object MainWindowTitle -like 'numbers.sql*'
  if ($window) { break }
}
if (-not $window) { Fail 'no window with the title numbers.sql' }

try {
  Add-Type -AssemblyName System.Windows.Forms, System.Drawing
  Start-Sleep 2
  if (-not (New-Object -ComObject WScript.Shell).AppActivate($window.Id)) { Fail "can't activate the window" }
  foreach ($keys in '^{ENTER}', '{ENTER}', '{END}', ' limit 5', '^{ENTER}') {
    [System.Windows.Forms.SendKeys]::SendWait($keys)
    Start-Sleep 2
  }
  $all = [System.Windows.Forms.Screen]::PrimaryScreen.Bounds
  $shot = New-Object System.Drawing.Bitmap $all.Width, $all.Height
  [System.Drawing.Graphics]::FromImage($shot).CopyFromScreen(0, 0, 0, 0, $shot.Size)
  $shot.Save("$Dir\window.png")
  if ($run.HasExited) { Fail "closed with status $($run.ExitCode)" }
  if ([IO.File]::ReadAllText($file) -notlike '*limit 5;*') { Fail "the edit wasn't saved" }
} finally {
  Stop-Process $window -ErrorAction SilentlyContinue
}
'the window opened, ran a cell and saved an edit'
