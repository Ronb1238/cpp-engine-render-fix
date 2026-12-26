@echo off
rem Builds empire_probe.cpp into a 32-bit dinput8.dll (needs VS 2022 "Desktop development with C++").
setlocal
set VSDIR=C:\Program Files\Microsoft Visual Studio\2022\Community
call "%VSDIR%\VC\Auxiliary\Build\vcvars32.bat" >nul || (echo vcvars32.bat not found - is the C++ workload installed? & exit /b 1)
cd /d "%~dp0"
cl /nologo /O2 /MT /LD /EHsc empire_probe.cpp /link /OUT:dinput8.dll /MACHINE:X86 || exit /b 1
echo Built %~dp0dinput8.dll
