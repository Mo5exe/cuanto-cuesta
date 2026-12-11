@echo off
rem Cuanto cuesta? - version para proyectar con camara web (la mano frente a la camara).
rem Para usar otra camara: iniciar_camara.bat --camara 1
cd /d "%~dp0"
start "Salar - servidor" /min python "%~dp0servidor_web.py"
start "Salar - camara" python "%~dp0camara_mano.py" %*
timeout /t 3 /nobreak >nul
start "" http://localhost:8775/salar.html
