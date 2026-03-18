# TechSokuho Task Scheduler Registration
# 05:00 Full pipeline (main video + Shorts)
# 12:00 Shorts only
# 18:00 Shorts only

[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
$OutputEncoding = [System.Text.UTF8Encoding]::new($false)

# Admin check
if (-not ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    Start-Process powershell -Verb RunAs -ArgumentList ('-ExecutionPolicy Bypass -File "' + $PSCommandPath + '"')
    exit
}

$PythonExe        = 'C:\Python313\python.exe'
$ScriptPath       = 'd:\D_Playprograming\radio\scheduler.py'
$ReportScriptPath = 'd:\D_Playprograming\radio\daily_report.py'
$WorkDir          = 'd:\D_Playprograming\radio'

$Tasks = @(
    @{ Name = 'TechSokuho_0500_Full';   Script = $ScriptPath;        Time = '05:00'; Arg = '--now full';   Desc = 'TechSokuho 05:00 Full (main video + Shorts)' },
    @{ Name = 'TechSokuho_1200_Shorts'; Script = $ScriptPath;        Time = '12:00'; Arg = '--now shorts'; Desc = 'TechSokuho 12:00 Shorts only' },
    @{ Name = 'TechSokuho_1800_Shorts'; Script = $ScriptPath;        Time = '18:00'; Arg = '--now shorts'; Desc = 'TechSokuho 18:00 Shorts only' },
    @{ Name = 'TechSokuho_0900_Report'; Script = $ReportScriptPath;  Time = '09:00'; Arg = '';             Desc = 'TechSokuho 09:00 Daily LINE Report' }
)

foreach ($t in $Tasks) {
    # Remove existing
    if (Get-ScheduledTask -TaskName $t.Name -ErrorAction SilentlyContinue) {
        Unregister-ScheduledTask -TaskName $t.Name -Confirm:$false
    }

    $argStr  = if ($t.Arg) { '"' + $t.Script + '" ' + $t.Arg } else { '"' + $t.Script + '"' }
    $Action  = New-ScheduledTaskAction -Execute $PythonExe -Argument $argStr -WorkingDirectory $WorkDir
    $Trigger = New-ScheduledTaskTrigger -Daily -At $t.Time

    $SettingsParams = @{
        StartWhenAvailable        = $true
        RunOnlyIfNetworkAvailable = $true
        DontStopIfGoingOnBatteries = $true
        AllowStartIfOnBatteries   = $true
        ExecutionTimeLimit        = (New-TimeSpan -Hours 2)
    }
    $Settings = New-ScheduledTaskSettingsSet @SettingsParams

    $RegParams = @{
        TaskName    = $t.Name
        Action      = $Action
        Trigger     = $Trigger
        Settings    = $Settings
        RunLevel    = 'Highest'
        Description = $t.Desc
        Force       = $true
    }
    Register-ScheduledTask @RegParams | Out-Null

    Write-Host (' Registered: ' + $t.Name + '  ->  ' + $t.Time + '  [' + $t.Arg + ']')
}

Write-Host ''
Write-Host '=============================='
Write-Host ' All tasks registered!'
Write-Host '  05:00  Full (main + Shorts)'
Write-Host '  09:00  Daily LINE Report'
Write-Host '  12:00  Shorts only'
Write-Host '  18:00  Shorts only'
Write-Host '=============================='
Write-Host ''
