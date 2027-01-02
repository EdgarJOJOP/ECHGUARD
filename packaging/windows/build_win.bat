@echo off
setlocal EnableExtensions
rem Build ECHGUARD for Windows with Nuitka (onefile) and pack as 7z.
rem Usage:
rem   set "PY=D:\envs\dns\python.exe"
rem   set "CC=D:\envs\dns\Lib\site-packages\ziglang\zig.exe"
rem   packaging\windows\build_win.bat
rem Notes:
rem   - Python 3.13 on Windows cannot use --mingw64; this script uses --zig.
rem   - Nuitka 4.4.x does not automatically find a globally pip-installed
rem     ziglang: set CC to zig.exe (as above), or install Zig and add zig to PATH.
rem   - --lto=yes with Zig 0.16/0.17 failed to link (lld-link undefined symbols),
rem     so this script uses --lto=auto (resolves to no LTO for Zig).
rem     With MSVC Build Tools, use --msvc=latest --lto=yes instead.

set "ROOT=%~dp0..\.."
for %%I in ("%ROOT%") do set "ROOT=%%~fI"
pushd "%ROOT%" || exit /b 1

if not defined PY set "PY=python"
set "VER=1.0.6"
set "NUITKA_CACHE_DIR=%ROOT%\.nuitka-cache"
set "TEMP=%ROOT%\.nuitka-tmp"
set "TMP=%ROOT%\.nuitka-tmp"
if not exist "%TEMP%" mkdir "%TEMP%"

echo [1/4] Python:
"%PY%" -V
if errorlevel 1 goto :err

echo [2/4] Check icon and compiler:
if not exist "assets\ECHGUARD.ico" (
    echo ERROR: assets\ECHGUARD.ico not found. Keep the prebuilt icon in assets\.
    goto :err
)

if not defined CC (
    "%PY%" -c "import pathlib,ziglang; p=pathlib.Path(ziglang.__file__).parent/'zig.exe'; print(p if p.is_file() else '', end='')" > "%TEMP%\echguard-zig.txt"
    if not errorlevel 1 set /p "CC="<"%TEMP%\echguard-zig.txt"
    del /q "%TEMP%\echguard-zig.txt" 2>nul
)
if not defined CC (
    echo ERROR: Zig not found. Install with: "%PY%" -m pip install ziglang
    goto :err
)
echo        CC=%CC%

rem 仓库不上传 rules/（本地规则可能含个人定制内容）。存在时打包，不存在时跳过，
rem 程序仍会按 config.yaml 中的 rules_urls 下载远程规则。
set "RULES_ARG="
if exist "rules\*" set "RULES_ARG=--include-data-dir=rules=rules"
if not defined RULES_ARG echo        提示：未找到 rules/，跳过打包本地规则；远程规则仍可下载。

echo [3/4] Nuitka onefile build:
"%PY%" -m nuitka ^
    --zig ^
    --assume-yes-for-downloads ^
    --onefile ^
    --lto=auto ^
    --jobs=-1 ^
    --include-package=crypto ^
    --include-package=resolvers ^
    %RULES_ARG% ^
    --include-data-dir=assets=assets ^
    --windows-console-mode=force ^
    --windows-icon-from-ico=assets/ECHGUARD.ico ^
    --product-name=ECHGUARD ^
    --product-version=%VER% ^
    --file-version=%VER% ^
    --output-dir=dist ^
    --output-filename=ECHGUARD.exe ^
    main.py
if errorlevel 1 goto :err
if not exist "dist\ECHGUARD.exe" (
    echo ERROR: Nuitka onefile exe not found.
    goto :err
)

echo [4/4] Stage and 7z:
rem Release layout: ECHGUARD.exe + config.yaml + logs only.
rem Certs are NOT bundled: they are generated in certs/ next to the exe at runtime.
rem Rules/assets are embedded in the exe; logs is created at runtime.
set "RELEASE=dist\ECHGUARD-windows-x64"
if exist "%RELEASE%" rmdir /s /q "%RELEASE%"
mkdir "%RELEASE%"
copy /Y "dist\ECHGUARD.exe" "%RELEASE%\ECHGUARD.exe" >nul
copy /Y "config.yaml" "%RELEASE%\config.yaml" >nul
if not exist "%RELEASE%\logs" mkdir "%RELEASE%\logs"

set "SEVENZIP="
if exist "C:\Program Files\7-Zip\7z.exe" set "SEVENZIP=C:\Program Files\7-Zip\7z.exe"
if not defined SEVENZIP (
    for %%Z in (7z.exe) do if not "%%~$PATH:Z"=="" set "SEVENZIP=%%~$PATH:Z"
)
if defined SEVENZIP (
    pushd "dist"
    if exist "..\ECHGUARD-windows-x64-%VER%.7z" del /q "..\ECHGUARD-windows-x64-%VER%.7z"
    "%SEVENZIP%" a -t7z -mx=9 -mmt=on "..\ECHGUARD-windows-x64-%VER%.7z" "ECHGUARD-windows-x64" >nul
    popd
    if errorlevel 1 goto :err
    echo        archive: %ROOT%\ECHGUARD-windows-x64-%VER%.7z
) else (
    echo WARNING: 7-Zip not found; release folder is: %ROOT%\%RELEASE%
)
popd
echo BUILD OK
exit /b 0

:err
popd
echo BUILD FAILED
exit /b 1
