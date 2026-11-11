@echo off
chcp 65001 >nul
setlocal EnableExtensions
cd /d "%~dp0"

rem JARVIS_LAUNCH_CHECK=1 -> yalnizca kontrol: venv/paket durumunu dogrular, hicbir sey olusturmaz/kurmaz, uygulamayi baslatmaz.
set "JARVIS_VENV=%LOCALAPPDATA%\JARVIS\venv314"
set "JARVIS_PYTHON=%JARVIS_VENV%\Scripts\python.exe"

if not exist "%JARVIS_PYTHON%" (
    if "%JARVIS_LAUNCH_CHECK%"=="1" (
        goto :no_venv
    )
    where py >nul 2>&1
    if not errorlevel 1 (
        py -3.14 -m venv "%JARVIS_VENV%"
        if errorlevel 1 py -3 -m venv "%JARVIS_VENV%"
    ) else (
        where python >nul 2>&1
        if errorlevel 1 (
            echo [HATA] Python 3.11 veya daha yeni bir Python bulunamadi.
            echo Python'u kurduktan sonra bu dosyayi tekrar calistirin.
            pause
            exit /b 1
        )
        python -m venv "%JARVIS_VENV%"
    )
    if errorlevel 1 (
        echo [HATA] JARVIS sanal ortami olusturulamadi.
        pause
        exit /b 1
    )
)

rem tzdata: Windows'ta saat dilimi veritabani yok (zoneinfo icin gerekli)
"%JARVIS_PYTHON%" -c "import google.genai, pyaudiowpatch, psutil, requests, tzdata" >nul 2>&1
if errorlevel 1 (
    if "%JARVIS_LAUNCH_CHECK%"=="1" (
        goto :no_pkgs
    )
    echo [*] Gerekli Python paketleri kuruluyor...
    "%JARVIS_PYTHON%" -m pip install --only-binary=PyAudioWPatch -r requirements.txt
    if errorlevel 1 (
        echo [HATA] Paketler kurulamadi. Internet baglantisini kontrol edin.
        pause
        exit /b 1
    )
)

if "%JARVIS_LAUNCH_CHECK%"=="1" (
    goto :check_ok
)

echo JARVIS V3.2 guncel Windows kaynak surumu baslatiliyor...
"%JARVIS_PYTHON%" main.py
if errorlevel 1 (
    echo.
    echo [HATA] JARVIS kapandi. Konsoldaki hata mesajini kontrol edin.
    pause
)

endlocal
exit /b 0

:no_venv
echo [HATA] Sanal ortam yok: %JARVIS_VENV%
exit /b 2

:no_pkgs
echo [HATA] Eksik paket: google-genai, pyaudiowpatch, psutil, requests veya tzdata
exit /b 3

:check_ok
echo KONTROL TAMAM: %JARVIS_VENV%
exit /b 0
