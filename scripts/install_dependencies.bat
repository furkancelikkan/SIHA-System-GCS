@echo off
REM AQUILA: Tum requirements + pytest (PATH'te pytest yoksa: python -m pytest)
cd /d "%~dp0.."
python -m pip install --upgrade pip
if errorlevel 1 goto :err
python -m pip install -r requirements.txt
if errorlevel 1 goto :err
echo.
echo Tamam. Test:  python -m pytest tests -v
echo GCS GUI:      python gui_main.py
goto :eof
:err
echo HATA: pip basarisiz. python komutunun PATH'te oldugundan emin olun.
exit /b 1
