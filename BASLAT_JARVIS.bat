@echo off
chcp 65001 >nul
setlocal EnableExtensions
cd /d "%~dp0"

set "JARVIS_PYTHON=%~dp0venv\Scripts\python.exe"
if not exist "%JARVIS_PYTHON%" (
    where py >nul 2>&1
    if not errorlevel 1 (
        py -3 -m venv venv
    ) else (
        where python >nul 2>&1
        if errorlevel 1 (
            echo [HATA] Python 3.11 veya daha yeni bir Python bulunamadi.
            echo Python'u kurduktan sonra bu dosyayi tekrar calistirin.
            pause
            exit /b 1
        )
        python -m venv venv
    )
    if errorlevel 1 (
        echo [HATA] JARVIS sanal ortami olusturulamadi.
        pause
        exit /b 1
    )
)

"%JARVIS_PYTHON%" -c "import google.genai, pyaudiowpatch, psutil, requests" >nul 2>&1
if errorlevel 1 (
    echo [*] Gerekli Python paketleri kuruluyor...
    "%JARVIS_PYTHON%" -m pip install --only-binary=PyAudioWPatch -r requirements.txt
    if errorlevel 1 (
        echo [HATA] Paketler kurulamadi. Internet baglantisini kontrol edin.
        pause
        exit /b 1
    )
)

echo JARVIS V3.2 guncel Windows kaynak surumu baslatiliyor...
"%JARVIS_PYTHON%" main.py
if errorlevel 1 (
    echo.
    echo [HATA] JARVIS kapandi. Konsoldaki hata mesajini kontrol edin.
    pause
)

endlocal
