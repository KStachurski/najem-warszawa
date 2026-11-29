# Tworzy zadania w Harmonogramie zadań: szybki skan co godzinę (7-23) i pełny skan codziennie o 6:00.
$dir = $PSScriptRoot
$py = (Get-Command python).Source
$env_ = '$env:PYTHONIOENCODING=''utf-8'';'

$quick = New-ScheduledTaskAction -Execute 'powershell.exe' -WorkingDirectory $dir `
  -Argument "-NoProfile -WindowStyle Hidden -Command `"$env_ & '$py' tracker.py --quick *>> log.txt`""
$full = New-ScheduledTaskAction -Execute 'powershell.exe' -WorkingDirectory $dir `
  -Argument "-NoProfile -WindowStyle Hidden -Command `"$env_ & '$py' tracker.py *>> log.txt`""

$hourly = New-ScheduledTaskTrigger -Once -At '07:00' -RepetitionInterval (New-TimeSpan -Hours 1) -RepetitionDuration (New-TimeSpan -Hours 16)
$daily6 = New-ScheduledTaskTrigger -Daily -At '06:00'
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -DontStopIfGoingOnBatteries

# zadanie godzinowe powtarzane codziennie
$hourlyDaily = New-ScheduledTaskTrigger -Daily -At '07:00'
$hourlyDaily.Repetition = $hourly.Repetition

Register-ScheduledTask -TaskName 'Najem WAW - szybki' -Action $quick -Trigger $hourlyDaily -Settings $settings -Force | Out-Null
Register-ScheduledTask -TaskName 'Najem WAW - pelny' -Action $full -Trigger $daily6 -Settings $settings -Force | Out-Null
Write-Host "Gotowe. Zadania: 'Najem WAW - szybki' (co godzinę 7-23) i 'Najem WAW - pelny' (6:00)."
