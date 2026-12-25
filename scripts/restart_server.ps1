# scripts/restart_server.ps1
# Finaliza o processo na porta 8000 para que o supervisor o recarregue com o novo código.
Write-Host "========================================================" -ForegroundColor Cyan
Write-Host " Conway-01 - Reinicio do Servidor FastAPI (:8000)" -ForegroundColor Cyan
Write-Host "========================================================" -ForegroundColor Cyan

$conns = Get-NetTCPConnection -LocalPort 8000 -State Listen -ErrorAction SilentlyContinue
if ($conns) {
    foreach ($c in $conns) {
        $pidToKill = $c.OwningProcess
        Write-Host "Localizado processo na porta 8000 (PID: $pidToKill)..." -ForegroundColor Yellow
        try {
            & taskkill /F /PID $pidToKill
            Write-Host "Processo $pidToKill finalizado com sucesso!" -ForegroundColor Green
        } catch {
            Write-Host "Erro ao finalizar: $_" -ForegroundColor Red
        }
    }
    Write-Host "`nO conway_supervisor.ps1 detectara a queda da porta 8000 e reiniciara o servidor automaticamente em ate 15 segundos." -ForegroundColor Green
} else {
    Write-Host "Nenhum processo escutando na porta 8000." -ForegroundColor Yellow
}
