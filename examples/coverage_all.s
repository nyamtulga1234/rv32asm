# 지시어 11개 + 가상 명령 전부 + 미리 정의된 심볼 5개를 한 번씩 쓰는 검증용 소스
# (실행용이 아니라 인코딩 비교용. tests/crosscheck.py 로 LLVM 결과와 바이트 비교)
.equ LEDR, 0xFF200000
.equ SMALL, -2048
.equ BIG, 0x12345FFF
.equ NEG, -0x800001
.equ CH, 'A'
.global _start
.globl task_a
        nop                         # 첫 줄에 .text 가 없어도 text 로 시작
_start:
        li   sp, _stack_top
        li   t0, 2047               # addi 1개
        li   t0, SMALL              # addi 1개 (-2048)
        li   t1, 2048               # lui+addi
        li   t2, BIG                # hi = 0x12346, lo = -1
        li   t3, NEG
        li   t4, 0x80000000         # lo == 0 이어도 addi 생략 안 함
        li   t5, 0xFFFFFFFF
        li   t6, 0b1010101010
        li   a0, CH
        li   a1, '\n'
        li   a2, (1 << 16) | (1 << 18)
        li   a3, 100 * 4 / 3 - 7 % 4
        li   a4, ~0x0F & 0xFF ^ 0x3
        la   a0, msg
        la   a1, table
        la   a2, buf
        la   a3, _start
        la   a4, _data_start
        la   a5, _bss_start
        la   a6, _bss_end
        mv   s0, a0
        not  s1, s0
        neg  s2, s1
        seqz s3, s2
        snez s4, s3
        sltz s5, s4
        sgtz s6, s5
        lw   t0, (a0)
        lw   t0, LEDR & 0xF(a0)
        sw   t0, -4(sp)
        jalr t0
        jalr ra, 8(t0)
        jalr ra, t0, 12
        jr   t0
        jr   4(t0)
        call task_a
        tail task_b
        jal  task_c
        jal  x0, task_c
back:   beqz a0, back
        bnez a0, fwd
        blez a0, back
        bgez a0, fwd
        bltz a0, back
        bgtz a0, fwd
        bgt  a0, a1, back
        ble  a0, a1, fwd
        bgtu a0, a1, back
        bleu a0, a1, fwd
fwd:    csrr  t0, mcause
        csrw  mtvec, t0
        csrs  mie, t0
        csrc  mie, t0
        csrwi mscratch, 5
        csrsi mstatus, 8
        csrci mstatus, 8
        csrrw t1, 0x7C0, t2         # 숫자 CSR
        fence
        ecall
        ebreak
        wfi
        mret
task_a: ret
task_b: ret
task_c: ret
        .align 2
.data
table:  .word task_a, task_b, task_c # 점프 테이블 (라벨 주소)
ntask:  .word 3
flags:  .byte 1, 0, 1, -1, 'x'
period: .half 100, 250, -1, 0xFFFF  # 정렬 안 됨 (경고)
name:   .asciz "rtos"
esc:    .ascii "a\tb\\c\"d\0", "\x41\101"
msg:    .asciz "hello\n"
        .align 2
vals:   .word -1, 0xFFFFFFFF, LEDR, _stack_top, _bss_end
        .space 5
        .space 3, 0xAA
        .align 4
.bss
buf:    .space 128
        .align 4
tcb:    .space 64
.text                               # 다시 text 로 (이어 붙음)
tail_code:
        j tail_code
