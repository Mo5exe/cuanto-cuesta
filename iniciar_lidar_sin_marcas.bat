@echo off
rem VERSION SIN MARCAS: sin las esquinas 1 2 3, sin el circulo amarillo de la mano y sin la barra de estado.
rem El estado del sensor (y donde ve la mano) se abre en una ventana negra aparte (estado.html), que se puede dejar detras de la obra.
rem Calibrar antes con iniciar_lidar.bat (tecla S muestra las marcas); despues usar este para exponer.
rem Cuanto cuesta? - version para proyectar en la pared con LIDAR (una persona a la vez).
rem Abre el servidor de la obra, el LIDAR con su pantalla de calibracion (http://localhost:8767)
rem y la obra (http://localhost:8775/cuanto_cuesta_sin_marcas.html). Llevar la ventana al proyector y apretar F.
rem   Sin LIDAR, para probar:   iniciar_lidar.bat --simular
cd /d "%~dp0"
start "Salar - servidor" /min python "%~dp0servidor_web.py"
start "Salar - LIDAR" python "%~dp0lidar_app.py" %*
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
