#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
검증 2: 프로그램 전체를 LLVM 툴체인(llvm-mc + ld.lld + llvm-objcopy) 으로 따로 만들어
        우리 .bin 과 바이트 단위로 비교한다.

LLVM 쪽은 라벨 주소, la 의 %pcrel_hi/%pcrel_lo, 분기 오프셋, 데이터 배치를 모두 스스로 계산한다.
과제 규칙과 GNU/LLVM 의 기본 동작이 다른 곳만 원본 소스를 기계적으로 바꿔 맞춘다.
  - li  : 과제 규칙 (12비트면 addi 1개, 아니면 항상 lui+addi) 을 매크로로 정의
          → 값 계산과 %hi/%lo 는 LLVM 이 한다
  - call/tail: 과제 규칙은 jal ra / jal x0 (1 명령). LLVM 은 auipc+jalr 이므로 jal 로 바꿈
  - 미리 정의된 심볼: _stack_top/TEXT_START 는 .equ, _data_start 등은 링커 스크립트에서 정의
  - 링커 스크립트: .text 0x10000, .data 는 16 정렬, .bss 는 그 뒤 16 정렬 (과제 배치와 동일)

    python3 tests/crosscheck.py examples/*.s
"""
import os
import re
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
import rvasm  # noqa: E402

PRELUDE = """
.equ _stack_top, 0x00040000
.equ TEXT_START, 0x00010000
.macro LI__ rd, val
.if ((\\val) >= -2048) && ((\\val) <= 2047)
    addi \\rd, zero, \\val
.else
    lui  \\rd, %hi(\\val)
    addi \\rd, \\rd, %lo(\\val)
.endif
.endm
"""

LDSCRIPT = """
ENTRY(_start)
SECTIONS {
  . = 0x00010000;
  .text : { *(.text) }
  . = ALIGN(16);
  _data_start = .;
  .data : { *(.data) }
  . = ALIGN(16);
  _bss_start = .;
  .bss : { *(.bss) }
  _bss_end = .;
  /DISCARD/ : { *(.riscv.attributes) *(.comment) }
}
"""


def transform(src):
    out = [PRELUDE]
    for line in src.splitlines():
        code = rvasm.strip_comment(line)
        m = re.match(r'^(\s*(?:[A-Za-z_.$][\w.$]*\s*:\s*)*)(\w+)\b(.*)$', code)
        if m:
            lab, op, rest = m.groups()
            if op.lower() == 'li':
                rd, val = rest.split(',', 1)
                val = re.sub(r"\s+(?=(?:[^']*'[^']*')*[^']*$)", '', val)   # 매크로 인자: 공백 제거
                code = f"{lab}LI__ {rd.strip()}, ({val})"
            elif op.lower() == 'call':
                code = f"{lab}jal ra, {rest.strip()}"
            elif op.lower() == 'tail':                  # LLVM: auipc+jalr, 과제 규칙: jal x0
                code = f"{lab}jal x0, {rest.strip()}"
        out.append(code)
    return '\n'.join(out) + '\n'


def llvm_build(src_path, work):
    with open(src_path, encoding='utf-8') as f:
        src = f.read()
    s = os.path.join(work, 'ref.s')
    o = os.path.join(work, 'ref.o')
    elf = os.path.join(work, 'ref.elf')
    b = os.path.join(work, 'ref.bin')
    ld = os.path.join(work, 'link.ld')
    with open(s, 'w') as f:
        f.write(transform(src))
    with open(ld, 'w') as f:
        f.write(LDSCRIPT)
    run = lambda *c: subprocess.run(c, check=True, capture_output=True, text=True)
    run('llvm-mc', '-triple=riscv32', '-mattr=+m,-relax,-c', '-filetype=obj', s, '-o', o)
    run('ld.lld', '-m', 'elf32lriscv', '--no-relax', '-T', ld, o, '-o', elf)
    run('llvm-objcopy', '-O', 'binary', '--only-section=.text', '--only-section=.data', elf, b)
    with open(b, 'rb') as f:
        return f.read()


def ours(src_path):
    with open(src_path, encoding='utf-8') as f:
        asm = rvasm.Assembler(f.read(), os.path.basename(src_path))
    if not asm.assemble():
        raise SystemExit('\n'.join(asm.format_diag('오류', l, m) for l, m in asm.errors))
    return asm.image(), asm


def main(paths):
    fail = 0
    for p in paths:
        with tempfile.TemporaryDirectory() as work:
            try:
                ref = llvm_build(p, work)
            except subprocess.CalledProcessError as e:
                print(f"[LLVM 실패] {p}\n{e.stderr[:2000]}")
                fail += 1
                continue
        img, asm = ours(p)
        if img == ref:
            print(f"[일치] {os.path.basename(p):24s} {len(img):5d} 바이트  "
                  f"(명령 {asm.size['text'] // 4}개, data {asm.size['data']} B)")
        else:
            fail += 1
            n = min(len(img), len(ref))
            first = next((i for i in range(n) if img[i] != ref[i]), n)
            print(f"[불일치] {p}: 우리 {len(img)} B, LLVM {len(ref)} B, 첫 차이 오프셋 0x{first:X} "
                  f"(주소 0x{rvasm.TEXT_START + first:08X})")
            for k in range(max(0, first - 8) & ~3, min(n, first + 16), 4):
                print(f"   {rvasm.TEXT_START + k:08X}: 우리 {img[k:k+4][::-1].hex()}  LLVM {ref[k:k+4][::-1].hex()}")
    return 1 if fail else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:] or sorted(
        os.path.join(ROOT, 'examples', f) for f in os.listdir(os.path.join(ROOT, 'examples')) if f.endswith('.s'))))
