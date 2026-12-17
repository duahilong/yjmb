@echo off
rem ============================================================
rem  HWInfo 打包脚本 - 生成单文件 EXE (dist/HWInfo.exe)
rem  依赖: pip install pyinstaller
rem
rem  **每次重新编译前必须先更新版本号**（Coke 2026-12-17 要求）：
rem    1) pyproject.toml 的 [project].version
rem    2) core/constants.py 里 VERSION 的硬编码回退值（EXE 里没有 pyproject.toml，
rem       一定走回退值；两处不一致会导致「属性面板」和「左下角版本号」对不上）
rem  版本号用三段：X.Y.Z
rem ============================================================
cd /d %~dp0..
if not exist .venv\Scripts\python.exe (
    echo [INFO] 使用系统 Python
    set PY=python
) else (
    echo [INFO] 使用虚拟环境 .venv
    set PY=.venv\Scripts\python.exe
)

%PY% -m pip install -r requirements.txt pyinstaller
if errorlevel 1 exit /b 1

rem 默认用 .NET Framework 4.x（Windows 自带），不需要打包任何运行时。
rem 只有在设置 HWINFO_BUNDLE_DOTNET=1 时才准备并内嵌 .NET 10（+40MB）
if "%HWINFO_BUNDLE_DOTNET%"=="1" (
    if not exist build\dotnet-bundle\host\fxr (
        echo [INFO] 准备自带 .NET 运行时...
        %PY% tools\make_dotnet_bundle.py
        if errorlevel 1 exit /b 1
    )
)

%PY% -m PyInstaller --clean --noconfirm build\hwinfo.spec
if errorlevel 1 exit /b 1

echo.
echo [OK] 打包完成: dist\HWInfo.exe
pause
