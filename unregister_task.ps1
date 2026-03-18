# ============================================================
# テック速報 自動投稿スケジューラー — タスクスケジューラ解除
# ============================================================

$TaskName = "TechSokuho_Scheduler"

$task = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
if (-not $task) {
    Write-Host "タスク '$TaskName' は登録されていません"
    exit 0
}

# 実行中なら停止
if ($task.State -eq "Running") {
    Stop-ScheduledTask -TaskName $TaskName
    Write-Host "実行中のタスクを停止しました"
}

Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
Write-Host "タスク '$TaskName' を削除しました"
