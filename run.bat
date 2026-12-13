@echo off
chcp 65001 >nul
echo.
echo  =============================================
echo   Умный выезд — запуск сервера
echo  =============================================
echo.

if not exist venv\Scripts\python.exe (
    echo [ОШИБКА] Виртуальное окружение не найдено.
    echo Создайте его: python -m venv venv
    echo Установите зависимости: venv\Scripts\pip install -r requirements.txt
    pause
    exit /b 1
)

echo  Сервер запускается на http://127.0.0.1:8000
echo  Нажмите Ctrl+C для остановки
echo.

start "" http://127.0.0.1:8000
venv\Scripts\python.exe server.py
