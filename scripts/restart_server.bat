@echo off
echo ========================================================
echo  Conway-01 - Reinicio Suave do Servidor FastAPI (:8000)
echo ========================================================
echo Localizando e finalizando processo na porta 8000...
powershell -NoProfile -Command "$p = (Get-NetTCPConnection -LocalPort 8000 -State Listen -ErrorAction SilentlyContinue).OwningProcess; if ($p) { Write-Host 'Finalizando PID:' $p; taskkill /F /PID $p } else { Write-Host 'Porta 8000 livre.' }"
echo.
echo ========================================================
echo Concluido! O conway_supervisor.ps1 reiniciara o servidor
echo automaticamente em ate 15 segundos com o codigo novo.
echo ========================================================
timeout /t 5
