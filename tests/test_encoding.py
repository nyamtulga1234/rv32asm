#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
검증 1: CPU 명령 56개의 인코딩을 LLVM(llvm-mc) 과 한 줄씩 비교한다.

  - 각 명령마다 레지스터·즉시값을 무작위 + 경계값(최솟값/최댓값/0/-1)으로 여러 줄 만든다
  - 같은 줄들을 우리 어셈블러와 `llvm-mc -triple=riscv32 -mattr=+m -show-encoding` 로 각각 인코딩
  - 32비트 기계어가 모두 같아야 통과
분기/jal 은 llvm-mc 에는 오프셋 숫자를, 우리 어셈블러에는 '현재 PC + 오프셋' 주소를 준다.

    python3 tests/test_encoding.py [반복 횟수=40]
"""
import os
import random
import re
import subprocess
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
import rvasm  # noqa: E402

random.seed(2026)
REGS = [f'x{i}' for i in range(32)] + rvasm.ABI_NAMES + ['fp']


def r():
    return random.choice(REGS)


def pick(lo, hi, extra=()):
    edges = [lo, hi, 0, 1, -1] + list(extra)
    edges = [e for e in edges if lo <= e <= hi]
    return random.choice(edges) if random.random() < 0.4 else random.randint(lo, hi)


def gen_cases(reps):
    """(우리용 줄, llvm 용 줄) — 분기는 PC 가 줄 번호에 따라 정해지므로 나중에 채움."""
    cases = []
    for _ in range(reps):
        for op in rvasm.R_OPS:
            cases.append((f"{op} {r()}, {r()}, {r()}", None))
        for op in rvasm.I_ALU:
            cases.append((f"{op} {r()}, {r()}, {pick(-2048, 2047)}", None))
        for op in rvasm.I_SHIFT:
            cases.append((f"{op} {r()}, {r()}, {pick(0, 31)}", None))
        for op in rvasm.LOADS:
            cases.append((f"{op} {r()}, {pick(-2048, 2047)}({r()})", None))
        for op in rvasm.STORES:
            cases.append((f"{op} {r()}, {pick(-2048, 2047)}({r()})", None))
        for op in rvasm.BRANCHES:
            cases.append((op, ('B', r(), r(), 2 * pick(-2048, 2047))))
        cases.append(('jal', ('J', r(), None, 2 * pick(-(1 << 19), (1 << 19) - 1))))
        cases.append((f"jalr {r()}, {pick(-2048, 2047)}({r()})", None))
        cases.append((f"lui {r()}, {pick(0, 0xFFFFF, (0x80000, 0xFFFFF))}", None))
        cases.append((f"auipc {r()}, {pick(0, 0xFFFFF, (0x80000,))}", None))
        csr = random.choice(list(rvasm.CSR_NAMES)[:9] + [str(pick(0, 0xFFF))])
        for op in rvasm.CSR_REG:
            cases.append((f"{op} {r()}, {csr}, {r()}", None))
        for op in rvasm.CSR_IMM:
            cases.append((f"{op} {r()}, {csr}, {pick(0, 31)}", None))
    for op in ('ecall', 'ebreak', 'fence', 'mret', 'wfi'):
        cases.append((op, None))
    return cases


def main():
    reps = int(sys.argv[1]) if len(sys.argv) > 1 else 40
    cases = gen_cases(reps)
    mine, theirs = [], []
    for i, (text, br) in enumerate(cases):
        pc = rvasm.TEXT_START + 4 * i
        if br is None:
            mine.append(text)
            theirs.append(text)
        elif br[0] == 'B':
            _, a, b, off = br
            mine.append(f"{text} {a}, {b}, TEXT_START + {4 * i} + ({off})")
            theirs.append(f"{text} {a}, {b}, {off}")
        else:
            _, rd, _, off = br
            mine.append(f"jal {rd}, {pc + off}")
            theirs.append(f"jal {rd}, {off}")

    asm = rvasm.Assembler('\n'.join(mine) + '\n', 'encoding_test.s')
    if not asm.assemble():
        for ln, msg in asm.errors[:20]:
            print(asm.format_diag('오류', ln, msg))
        return 1
    our_words = [int.from_bytes(asm.out['text'][i:i + 4], 'little') for i in range(0, len(asm.out['text']), 4)]

    p = subprocess.run(['llvm-mc', '-triple=riscv32', '-mattr=+m', '-show-encoding', '-riscv-no-aliases'],
                       input='\n'.join(theirs) + '\n', capture_output=True, text=True)
    if p.returncode != 0:
        print(p.stderr[:3000])
        return 1
    llvm_words = []
    for line in p.stdout.splitlines():
        m = re.search(r'encoding: \[(.*?)\]', line)
        if m:
            bs = [int(x, 16) for x in m.group(1).split(',')]
            llvm_words.append(int.from_bytes(bytes(bs), 'little'))

    assert len(llvm_words) == len(cases) == len(our_words), (len(llvm_words), len(cases), len(our_words))
    bad = 0
    per_op = {}
    for text, ours, ref in zip(theirs, our_words, llvm_words):
        op = text.split()[0]
        per_op.setdefault(op, [0, 0])
        per_op[op][0] += 1
        if ours != ref:
            bad += 1
            per_op[op][1] += 1
            if bad <= 20:
                print(f"불일치: {text:40s} 우리 {ours:08X}  LLVM {ref:08X}")
    print(f"명령 종류 {len(per_op)}개, 테스트 {len(cases)}줄, 불일치 {bad}줄")
    for op in sorted(per_op):
        n, b = per_op[op]
        print(f"  {op:8s} {n:4d}줄  {'OK' if b == 0 else f'불일치 {b}'}")
    return 1 if bad or len(per_op) != 56 else 0


if __name__ == '__main__':
    sys.exit(main())
