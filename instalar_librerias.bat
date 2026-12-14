@echo off
rem Instala una sola vez las librerias que usa la obra (numpy, pyserial, opencv-python, mediapipe)
rem en el Python de esta compu, desde PyPI. Guarda lo que hace en instalar_librerias_log.txt.
cd /d "%~dp0"
set "LOG=%~dp0instalar_librerias_log.txt"
echo Instalando librerias de Cuanto cuesta... (puede tardar unos minutos) 
echo ==== %date% %time% ==== > "%LOG%"
set "PY="
python -c "import sys" >nul 2>&1 && set "PY=python"
if not defined PY ( py -3 -c "import sys" >nul 2>&1 && set "PY=py -3" )
if not defined PY (
  echo No encuentro Python. Instalar Python 3.10 a 3.12 desde python.org y marcar "Add python.exe to PATH". >> "%LOG%"
  type "%LOG%"
  pause
  exit /b 1
)
%PY% -c "import sys; print('Python', sys.version, sys.executable)" >> "%LOG%" 2>&1
%PY% -m pip install -r "%~dp0requirements.txt" >> "%LOG%" 2>&1
echo ---- prueba ---- >> "%LOG%"
%PY% -c "import numpy, serial, cv2, mediapipe; print('OK: numpy', numpy.__version__, '| opencv', cv2.__version__, '| mediapipe', mediapipe.__version__)" >> "%LOG%" 2>&1
type "%LOG%"
echo.
echo Listo. Ya se puede cerrar esta ventana.
pause
