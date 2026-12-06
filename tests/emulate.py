#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
검증 4: 우리가 만든 .bin 을 실제로 '실행' 해 본다.

Unicorn(QEMU 기반 RISC-V CPU 에뮬레이터) 에 .bin 을 0x00010000 에 올리고 PC = 0x00010000 에서
시작한다. DE10-Lite 장치(LEDR, HEX, SW, KEY, JTAG UART, 인터벌 타이머, mtime, VGA 픽셀/문자 버퍼)는
이 파일의 파이썬 모델로 흉내 낸다. 인터럽트는 기계 모드 트랩 진입(mepc, mcause, mstatus.MPIE/MIE,
PC = mtvec) 을 직접 만들어 넣고, 복귀는 프로그램의 mret 을 CPU 가 그대로 실행한다.

시간: 명령 1개 = 50 MHz 클럭 SCALE 틱 으로 본다 (실제보다 빨리 흐르게 해서 테스트 시간 단축).

    python3 tests/emulate.py            # 예제 5개 시나리오 모두
    python3 tests/emulate.py ex4        # 하나만
"""
import os
import sys

from unicorn import Uc, UC_ARCH_RISCV, UC_MODE_RISCV32, UC_HOOK_CODE, UcError
from unicorn import riscv_const as RV

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
import rvasm  # noqa: E402

SCALE = 1000                   # 명령 1개당 타이머/mtime 틱
CHUNK = 20                     # 이 명령 수마다 장치 상태·인터럽트 확인
SEG = [0x3F, 0x06, 0x5B, 0x4F, 0x66, 0x6D, 0x7D, 0x07, 0x7F, 0x6F]


def seg_digits(s):
    w = 0
    for ch in s:
        w = (w << 8) | SEG[int(ch)]
    return w


class DE10:
    """CPUlator rv32-de10-lite 의 장치 일부를 흉내 내는 모델 + Unicorn CPU."""

    def __init__(self, image, name):
        self.name = name
        self.uc = Uc(UC_ARCH_RISCV, UC_MODE_RISCV32)
        self.uc.mem_map(0x00000000, 0x04000000)        # SDRAM 64 MiB
        self.uc.mem_map(0x08000000, 0x00010000)        # VGA 픽셀 버퍼 (on-chip)
        self.uc.mem_map(0x09000000, 0x00002000)        # 문자 버퍼
        self.uc.mmio_map(0xFF200000, 0x10000, self.mmio_read, None, self.mmio_write, None)
        self.uc.mem_write(rvasm.TEXT_START, image)
        self.pc = rvasm.TEXT_START
        self.icount = 0
        # 장치 상태
        self.ledr = 0
        self.hex30 = 0
        self.hex54 = 0
        self.sw = 0
        self.key_edge = 0
        self.key_mask = 0
        self.rx = []
        self.tx = bytearray()
        self.t_status = 0          # TO=bit0, RUN=bit1
        self.t_ctrl = 0            # ITO=bit0, CONT=bit1, START=bit2, STOP=bit3
        self.t_period = [0, 0]
        self.t_count = 0
        self.irq_taken = {16: 0, 18: 0}
        self.pix_front = 0x08000000
        self.pix_back = 0x08000000
        self.swap_at = None
        self.swaps = 0
        self.ledr_log = []
        # QEMU 의 mie 는 플랫폼 IRQ 16~31 비트를 저장하지 않으므로, mie 를 바꾸는 CSR 명령에
        # 훅을 걸어 그림자 레지스터(self.mie)에 같은 연산을 해 둔다.
        self.mie = 0
        for off in range(0, len(image) - 3, 4):
            w = int.from_bytes(image[off:off + 4], 'little')
            if w & 0x7F == 0x73 and (w >> 12) & 7 in (1, 2, 3, 5, 6, 7) and (w >> 20) == 0x304:
                a = rvasm.TEXT_START + off
                self.uc.hook_add(UC_HOOK_CODE, self.mie_hook, w, a, a)

    # ---- 장치 레지스터 -------------------------------------------------
    def mmio_read(self, uc, off, size, _):
        a = 0xFF200000 + off
        if a == 0xFF200000:
            return self.ledr
        if a == 0xFF200040:
            return self.sw
        if a == 0xFF200050:
            return 0
        if a == 0xFF200058:
            return self.key_mask
        if a == 0xFF20005C:
            return self.key_edge
        if a == 0xFF201000:                              # JTAG UART data
            if self.rx:
                c = self.rx.pop(0)
                return (len(self.rx) << 16) | 0x8000 | c
            return 0
        if a == 0xFF201004:
            return 64 << 16                              # WSPACE
        if a == 0xFF202000:
            return self.t_status
        if a == 0xFF202004:
            return self.t_ctrl
        if a == 0xFF202100:                              # mtime 하위 32비트
            return (self.icount * SCALE) & 0xFFFFFFFF
        if a == 0xFF202104:
            return (self.icount * SCALE) >> 32
        if a == 0xFF203020:
            return self.pix_front
        if a == 0xFF203024:
            return self.pix_back
        if a == 0xFF203028:
            return (120 << 16) | 160
        if a == 0xFF20302C:
            return 1 if self.swap_at is not None else 0  # Status.S
        return 0

    def mmio_write(self, uc, off, size, value, _):
        a = 0xFF200000 + off
        if a == 0xFF200000:
            self.ledr = value & 0x3FF
            self.ledr_log.append((self.icount, self.ledr))
        elif a == 0xFF200020:
            self.hex30 = value
        elif a == 0xFF200030:
            self.hex54 = value
        elif a == 0xFF200058:
            self.key_mask = value & 0xF
        elif a == 0xFF20005C:
            self.key_edge &= ~value & 0xF                # 1 을 쓴 비트를 지운다
        elif a == 0xFF201000:
            self.tx.append(value & 0xFF)
        elif a == 0xFF202000:
            self.t_status &= ~1                          # TO 지우기
        elif a == 0xFF202004:
            self.t_ctrl = value & 0xF
            if value & 0x8:
                self.t_status &= ~2
            if value & 0x4:
                self.t_status |= 2
                self.t_count = self.period()
        elif a == 0xFF202008:
            self.t_period[0] = value & 0xFFFF
        elif a == 0xFF20200C:
            self.t_period[1] = value & 0xFFFF
        elif a == 0xFF203020:
            self.swap_at = self.icount + 300             # 다음 수직 동기 때 swap
        elif a == 0xFF203024:
            self.pix_back = value

    def mie_hook(self, uc, addr, size, w):
        f3, rs1 = (w >> 12) & 7, (w >> 15) & 31
        v = rs1 if f3 >= 5 else (uc.reg_read(RV.UC_RISCV_REG_X0 + rs1) if rs1 else 0)
        if f3 & 3 == 1:
            self.mie = v
        elif f3 & 3 == 2:
            self.mie |= v
        else:
            self.mie &= ~v

    def period(self):
        return ((self.t_period[1] << 16) | self.t_period[0]) + 1

    # ---- 시간 진행 / 인터럽트 ------------------------------------------
    def tick(self, n):
        if self.t_status & 2:
            self.t_count -= n * SCALE
            while self.t_count <= 0:
                self.t_status |= 1
                if self.t_ctrl & 2:
                    self.t_count += self.period()
                else:
                    self.t_status &= ~2
                    break
        if self.swap_at is not None and self.icount >= self.swap_at:
            self.pix_front, self.pix_back = self.pix_back, self.pix_front
            self.swap_at = None
            self.swaps += 1

    def pending(self):
        p = 0
        if (self.t_status & 1) and (self.t_ctrl & 1):
            p |= 1 << 16
        if self.key_edge & self.key_mask:
            p |= 1 << 18
        return p

    def maybe_interrupt(self):
        uc = self.uc
        mstatus = uc.reg_read(RV.UC_RISCV_REG_MSTATUS)
        if not mstatus & 0x8:
            return
        p = self.pending() & self.mie
        if not p:
            return
        irq = 18 if p & (1 << 18) else 16
        uc.reg_write(RV.UC_RISCV_REG_MEPC, self.pc)
        uc.reg_write(RV.UC_RISCV_REG_MCAUSE, 0x80000000 | irq)
        mstatus = (mstatus & ~0x88) | 0x80 | (3 << 11)   # MPIE = MIE, MIE = 0, MPP = M
        uc.reg_write(RV.UC_RISCV_REG_MSTATUS, mstatus)
        self.pc = uc.reg_read(RV.UC_RISCV_REG_MTVEC) & ~3
        self.irq_taken[irq] += 1

    def run(self, n_instr):
        end = self.icount + n_instr
        while self.icount < end:
            n = min(CHUNK, end - self.icount)
            try:
                self.uc.emu_start(self.pc, 0xFFFFFFFF, count=n)
            except UcError as e:
                raise RuntimeError(f"{self.name}: CPU 예외 {e} (PC=0x{self.uc.reg_read(RV.UC_RISCV_REG_PC):08X})")
            self.pc = self.uc.reg_read(RV.UC_RISCV_REG_PC)
            self.icount += n
            self.tick(n)
            self.maybe_interrupt()

    def run_until(self, cond, limit=5_000_000, what=''):
        start = self.icount
        while not cond():
            if self.icount - start > limit:
                raise AssertionError(f"{self.name}: 시간 초과 — {what}")
            self.run(CHUNK)

    def read_word(self, addr):
        return int.from_bytes(self.uc.mem_read(addr, 4), 'little')

    def out(self):
        return self.tx.decode('latin-1')


def build(name):
    path = os.path.join(ROOT, 'examples', name)
    with open(path, encoding='utf-8') as f:
        asm = rvasm.Assembler(f.read(), name)
    assert asm.assemble(), asm.errors
    return asm.image(), asm


# --------------------------------------------------------------------------
# 시나리오
# --------------------------------------------------------------------------
class Check:
    def __init__(self, title):
        self.title, self.n, self.fail = title, 0, 0

    def __call__(self, cond, msg):
        self.n += 1
        if not cond:
            self.fail += 1
        print(f"    [{'OK' if cond else '실패'}] {msg}")


def ex0(ck):
    img, asm = build('example0_sw_led.s')
    m = DE10(img, 'ex0')
    count = asm.symbols['count'].value
    m.sw = 0x2AA
    m.run(2000)
    ck(m.ledr == 0x2AA, f"SW=0x2AA → LEDR=0x{m.ledr:03X}")
    c1 = m.read_word(count)
    m.sw = 0x155
    m.run(2000)
    c2 = m.read_word(count)
    ck(m.ledr == 0x155, f"SW=0x155 → LEDR=0x{m.ledr:03X}")
    ck(c2 > c1 > 0, f"count 증가 ({c1} → {c2})")


def ex1(ck):
    img, _ = build('asm_example1.s')
    m = DE10(img, 'ex1')
    m.run(3000)
    ck(m.hex30 == seg_digits('0000') and m.hex54 == seg_digits('00'), "시작 화면 00:00.00")
    m.run(5000)
    ck(m.irq_taken[16] > 0 and m.hex30 == seg_digits('0000'), f"정지 상태: 타이머 인터럽트 {m.irq_taken[16]}회 와도 시간 안 흐름")

    def press(bit, settle=400):
        """KEY 를 눌렀다 뗌(에지) → KEY 인터럽트가 실제로 들어갈 때까지 실행."""
        m.key_edge |= bit
        k = m.irq_taken[18]
        m.run_until(lambda: m.irq_taken[18] > k, what='KEY 인터럽트')
        m.run(settle)

    def run_ticks(n, t0):
        """t0(시작 KEY 인터럽트 직후의 타이머 인터럽트 수)부터 정확히 n 번 더 들어갈 때까지 실행."""
        m.run_until(lambda: m.irq_taken[16] >= t0 + n, limit=n * 1000 + 10000, what='타이머 틱')

    press(1, settle=0)                   # KEY0: 시작
    t0 = m.irq_taken[16]
    m.run(100)
    ck(m.ledr & 1 == 1, "KEY0 → 동작 중 (LEDR0 = 1)")
    run_ticks(123, t0)
    press(1)                             # KEY0: 정지 (KEY ISR 은 진행 중인 타이머 ISR 다음에 실행)
    ck(m.hex54 == seg_digits('00') and m.hex30 == seg_digits('0123'),
       f"10 ms 인터럽트 123번 → 00:01.23 표시 (HEX3-0=0x{m.hex30:08X})")
    ck(m.ledr & 1 == 0, "KEY0 다시 → 정지 (LEDR0 = 0)")
    m.run(3000)
    ck(m.hex30 == seg_digits('0123'), "정지 뒤 3000 명령(타이머 6회) 지나도 그대로")
    press(1, settle=0)
    run_ticks(6000, m.irq_taken[16])     # 60 초 더
    press(1)
    ck(m.hex54 == seg_digits('01') and m.hex30 == seg_digits('0123'),
       f"6000틱 더 → 01:01.23 (HEX5-4=0x{m.hex54:04X}, HEX3-0=0x{m.hex30:08X})")
    press(2)                             # KEY1: 리셋
    ck(m.hex54 == seg_digits('00') and m.hex30 == seg_digits('0000'), "KEY1 → 00:00.00 리셋")


def ex2(ck):
    img, _ = build('asm_example2.s')
    m = DE10(img, 'ex2')
    m.run_until(lambda: 'Press KEY0' in m.out(), what='시작 안내')
    ck('=== Reaction time tester ===' in m.out(), "JTAG UART 배너 출력")
    ck(m.hex30 == 0x40404040, "HEX3-0 = \"----\"")
    # 정상 측정: 250 ms 뒤에 누름
    m.key_edge |= 1
    m.run_until(lambda: m.ledr & 0x200, what='LEDR9 켜짐')
    on_at = m.icount
    ticks_per_ms = 50000 // SCALE
    m.run(250 * ticks_per_ms)
    m.key_edge |= 1
    m.run_until(lambda: m.out().endswith(' ms\n'), what='결과 출력')
    line = m.out().strip().splitlines()[-1]
    ms = int(line.split(':')[1].split()[0])
    ck(248 <= ms <= 252, f"250 ms 뒤 누름 → \"{line}\"")
    ck(m.hex30 == seg_digits(f"{ms:04d}"), f"HEX3-0 에 {ms:04d} 표시")
    ck(m.ledr & 0x200 == 0, "측정 후 LEDR9 꺼짐")
    # 너무 일찍 누름
    m.run_until(lambda: m.out().endswith('Press KEY0 to start.\n'), what='다음 라운드')
    m.key_edge |= 1
    m.run_until(lambda: 'Wait for LEDR9' in m.out().split('Press KEY0')[-1], what='대기 시작')
    m.run(50 * ticks_per_ms)
    m.key_edge |= 1
    m.run_until(lambda: 'FAIL' in m.out(), what='FAIL')
    m.run(500)
    ck('FAIL: too early!' in m.out(), "LEDR9 전에 누름 → \"FAIL: too early!\"")
    ck(m.hex30 == 0x71770638, "HEX3-0 = \"FAIL\" (0x71770638)")


def ex3(ck):
    img, asm = build('asm_example3.s')
    m = DE10(img, 'ex3')
    m.sw = 0
    m.run_until(lambda: m.swaps >= 3, what='첫 프레임')

    def text(row, col, n):
        return bytes(m.uc.mem_read(0x09000000 + (row << 7) + col, n)).decode('latin-1')

    ck(text(1, 1, 7) == 'BOUNCE:', f"문자 버퍼 (1,1) = \"{text(1, 1, 7)}\"")
    ck(text(3, 1, 35) == 'KEY0 color  KEY1 reset  SW2-0 speed', "문자 버퍼 3행 도움말")

    def pixels(base):
        data = bytes(m.uc.mem_read(base, 120 * 512))
        found = {}
        for y in range(120):
            for x in range(160):
                c = int.from_bytes(data[y * 512 + 2 * x: y * 512 + 2 * x + 2], 'little')
                if c:
                    found[(x, y)] = c
        return found

    def ball():
        px = pixels(m.pix_front)
        if not px:
            return None, None, 0
        xs = [p[0] for p in px]
        ys = [p[1] for p in px]
        return (min(xs), min(ys)), set(px.values()), len(px)

    # 파이썬으로 같은 규칙을 흉내 내어 예상 위치 계산 (속도 1)
    def model(frames, speed=1):
        x, y, dx, dy, b = 40, 30, 1, 1, 0
        for _ in range(frames):
            x += dx * speed
            y += dy * speed
            if x <= 0:
                x, dx, b = 0, 1, b + 1
            if x >= 152:
                x, dx, b = 152, -1, b + 1
            if y <= 0:
                y, dy, b = 0, 1, b + 1
            if y >= 112:
                y, dy, b = 112, -1, b + 1
        return x, y, b

    m.run_until(lambda: m.swaps >= 2 + 150, limit=20_000_000, what='150 프레임')
    m.run(5)
    frames = m.swaps - 1                    # 처음 1번 swap 은 화면 지우기용
    pos, colors, n = ball()
    ex, ey, eb = model(frames)
    ck(n == 64 and colors == {0xF800}, f"앞 버퍼에 빨간 8x8 공 하나 (픽셀 {n}개)")
    ck(pos == (ex, ey), f"{frames} 프레임 뒤 공 위치 {pos} = 예상 ({ex}, {ey})")
    bounce_txt = text(1, 9, 4)
    ck(int(bounce_txt) == eb, f"튕긴 횟수 표시 \"{bounce_txt}\" = 예상 {eb}")
    m.key_edge |= 1                         # KEY0: 색 바꾸기
    m.sw = 7                                # 속도 8
    s0 = m.swaps
    m.run_until(lambda: m.swaps >= s0 + 4, limit=5_000_000, what='색 변경')
    m.run(5)
    pos2, colors2, n2 = ball()
    ck(colors2 == {0x07E0} and n2 == 64, f"KEY0 → 초록 공 (색 {[hex(c) for c in colors2]})")
    ck(text(2, 9, 1) == '8', f"SW2-0=7 → 속도 표시 \"{text(2, 9, 1)}\"")


def ex4(ck):
    img, _ = build('asm_example4.s')
    m = DE10(img, 'ex4')
    m.run_until(lambda: m.out().endswith('> '), what='프롬프트')
    ck('command shell' in m.out(), "배너와 프롬프트 출력")

    def cmd(line):
        before = len(m.tx)
        m.rx += list(line.encode()) + [13]
        m.run_until(lambda: m.out().endswith('\n> ') and len(m.tx) > before + len(line) + 1, what=line)
        return m.tx[before:].decode('latin-1')

    r = cmd('HELP')
    ck('commands: HELP | LED' in r, "HELP → 명령 목록")
    r = cmd('LED 0x155')
    ck(m.ledr == 0x155 and 'LEDR8-0 = 0x155' in r, f"LED 0x155 → LEDR=0x{m.ledr:03X}, \"{r.splitlines()[1]}\"")
    r = cmd('led 300')
    ck(m.ledr == 300 and '0x12C' in r, f"소문자 led 300 (10진수) → LEDR={m.ledr}")
    r = cmd('HEX 1234')
    ck(m.hex30 == 0x065B4F66 and m.hex54 == 0, f"HEX 1234 → HEX3-0=0x{m.hex30:08X}")
    r = cmd('HEX abcdef')
    ck(m.hex54 == 0x777C and m.hex30 == 0x395E7971, f"HEX abcdef → HEX5-4=0x{m.hex54:04X} HEX3-0=0x{m.hex30:08X}")
    m.sw = 0x2A5
    r = cmd('SW')
    ck('SW9-0 = 0x2A5 (677)' in r, f"SW (0x2A5) → \"{r.splitlines()[1]}\"")
    r = cmd('LEX\x7fD 7')
    ck(m.ledr & 0x1FF == 7 and '\b \b' in r, "백스페이스 처리: 'LEX⌫D 7' → LED 7")
    r = cmd('TIMER 5')
    ck('LEDR9 toggles every 5 ms' in r, "TIMER 5 응답")
    t0 = m.irq_taken[16]
    log0 = len(m.ledr_log)
    m.run(250 * 40)                         # 5 ms = 250 명령 → 약 40 주기
    toggles = sum(1 for i in range(log0 + 1, len(m.ledr_log))
                  if (m.ledr_log[i][1] ^ m.ledr_log[i - 1][1]) & 0x200)
    ck(m.irq_taken[16] - t0 >= 35 and toggles >= 35, f"타이머 인터럽트 {m.irq_taken[16] - t0}회, LEDR9 토글 {toggles}회")
    r = cmd('TIMER 0')
    ck('timer stopped' in r, "TIMER 0 → 정지")
    t1 = m.irq_taken[16]
    m.run(5000)
    ck(m.irq_taken[16] == t1, "정지 후 인터럽트 없음")
    r = cmd('FOO')
    ck('unknown command: FOO' in r, "모르는 명령 → 안내")
    r = cmd('LED')
    ck('usage: LED' in r, "인수 없는 LED → 사용법")
    r = cmd('HEX 1234567')
    ck('usage: HEX' in r, "HEX 7자리 → 사용법")


SCENARIOS = [
    ('ex0', '과제 21쪽 예제 (SW → LED, count++)', ex0),
    ('ex1', '예제 1: 스톱워치 (타이머·KEY 인터럽트, HEX)', ex1),
    ('ex2', '예제 2: 반응 속도 측정기 (mtime, KEY, HEX, JTAG UART)', ex2),
    ('ex3', '예제 3: 공 튀기기 (VGA 더블 버퍼링, 문자 버퍼, SW, KEY)', ex3),
    ('ex4', '예제 4: 명령 해석기 (JTAG UART, 타이머 인터럽트, LEDR, HEX)', ex4),
]


def main(which):
    total = fail = 0
    for key, title, fn in SCENARIOS:
        if which and key not in which:
            continue
        print(f"== {title}")
        ck = Check(title)
        try:
            fn(ck)
        except Exception as e:                   # noqa: BLE001
            ck(False, f"예외: {e}")
        total += ck.n
        fail += ck.fail
    print(f"\n검사 {total}개 중 실패 {fail}개")
    return 1 if fail else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
