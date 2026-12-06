#!/bin/sh
# 모든 예제를 어셈블하고 검증 4종을 차례로 실행한다.
#   필요: python3 (어셈블러 자체는 표준 라이브러리만 사용)
#         검증 1,2: llvm-mc, ld.lld, llvm-objcopy (LLVM 18 에서 확인)
#         검증 4  : pip install unicorn
set -e
cd "$(dirname "$0")/.."
echo "### 0. 예제 어셈블"
for f in examples/*.s; do python3 rvasm.py "$f"; done
echo; echo "### 1. 명령 56개 인코딩 vs llvm-mc"
python3 tests/test_encoding.py 40 | head -1
echo; echo "### 2. 프로그램 전체 바이트 비교 vs llvm-mc + ld.lld"
python3 tests/crosscheck.py
echo; echo "### 3. 오류 검출"
python3 tests/test_errors.py | tail -1
echo; echo "### 4. 에뮬레이터 실행 (Unicorn + DE10-Lite 장치 모델)"
python3 tests/emulate.py | tail -1
