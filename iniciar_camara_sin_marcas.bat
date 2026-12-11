@echo off
rem VERSION SIN MARCAS: sin las esquinas 1 2 3, sin el circulo amarillo de la mano y sin la barra de estado.
rem El estado del sensor (y donde ve la mano) se abre en una ventana negra aparte (estado.html), que se puede dejar detras de la obra.
rem Cuanto cuesta? - version para proyectar con camara web (la mano frente a la camara).
rem Para usar otra camara: iniciar_camara_sin_marcas.bat --camara 1
cd /d "%~dp0"
start "Salar - servidor" /min python "%~dp0servidor_web.py"
start "Salar - camara" python "%~dp0camara_mano.py" %*
timeout /t 3 /nobreak >nul
set "EDGE=%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe"
if exist "%EDGE%" (
  start "" "%EDGE%" --app=http://localhost:8775/cuanto_cuesta_sin_marcas.html --autoplay-policy=no-user-gesture-required --user-data-dir="%~dp0web\_perfil"
  timeout /t 2 /nobreak >nul
  start "" "%EDGE%" --app=http://localhost:8775/estado.html --window-size=480,330 --window-position=40,40 --user-data-dir="%~dp0web\_perfil"
) else (
  start "" http://localhost:8775/cuanto_cuesta_sin_marcas.html
  start "" http://localhost:8775/estado.html
)
