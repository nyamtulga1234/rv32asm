@echo off
chcp 65001 > nul
cd /d "%~dp0"
title rv32asm - assemble examples
echo on
python --version
python rvasm.py examples\asm_example1.s
python rvasm.py examples\asm_example4.s
dir examples\asm_example1.* examples\asm_example4.*
@echo off
echo.
pause
