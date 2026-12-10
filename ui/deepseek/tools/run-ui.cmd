@echo off
rem Aris 前端桥：起 HTTP/SSE 服务并打开浏览器。
rem 需要仓库根目录能跑 python（后端 main.py 自己用的那个 Python 就行）。
setlocal
cd /d "%~dp0..\..\.."
python "ui\deepseek\tools\bridge.py"
if errorlevel 1 (
  echo.
  echo [run-ui] 桥接没起来。确认已经装了 Python，并且用的是仓库根目录。
  pause
)
endlocal
