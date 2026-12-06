#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
검증 3: 잘못된 소스에서 어셈블러가 오류를 내고 .bin 을 만들지 않는지 확인한다.
tests/errors/*.s 의 첫 줄  '# EXPECT: <메시지 일부>'  가 오류 출력에 있어야 통과.

    python3 tests/test_errors.py
"""
import glob
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ASM = os.path.join(HERE, '..', 'rvasm.py')


def main():
    fail = 0
    files = sorted(glob.glob(os.path.join(HERE, 'errors', '*.s')))
    for path in files:
        with open(path, encoding='utf-8') as f:
            expect = f.readline().split('EXPECT:', 1)[1].strip()
        with tempfile.TemporaryDirectory() as d:
            out = os.path.join(d, 'out.bin')
            p = subprocess.run([sys.executable, ASM, path, '-o', out, '--no-lst'],
                               capture_output=True, text=True)
            made_bin = os.path.exists(out)
        ok = p.returncode == 1 and expect in p.stderr and not made_bin
        first = next((l for l in p.stderr.splitlines() if ': 오류:' in l), p.stderr.strip()[:100])
        print(f"[{'통과' if ok else '실패'}] {os.path.basename(path):30s} {first.split(': ', 1)[-1]}")
        if not ok:
            fail += 1
            print(p.stderr)
    print(f"오류 테스트 {len(files)}개 중 실패 {fail}개")
    return 1 if fail else 0


if __name__ == '__main__':
    sys.exit(main())
