# 검증 결과

`sh tests/run_all.sh` 실행 로그 (Python 3.13.18, LLVM 18.1.3, unicorn 2.1.4)

## 0. 예제 어셈블

```
examples/asm_example1.s: text 680 B @0x00010000, data 28 B @0x000102B0, bss 0 B @0x000102D0
  -> examples/asm_example1.bin (716 바이트), examples/asm_example1.lst
examples/asm_example2.s: text 664 B @0x00010000, data 124 B @0x000102A0, bss 0 B @0x00010320
  -> examples/asm_example2.bin (796 바이트), examples/asm_example2.lst
examples/asm_example3.s: text 800 B @0x00010000, data 84 B @0x00010320, bss 0 B @0x00010380
  -> examples/asm_example3.bin (884 바이트), examples/asm_example3.lst
examples/asm_example4.s: text 1916 B @0x00010000, data 460 B @0x00010780, bss 0 B @0x00010950
  -> examples/asm_example4.bin (2380 바이트), examples/asm_example4.lst
coverage_all.s:83: 경고: .half 가 2의 배수가 아닌 주소에 놓임 (.align 1 필요)
      83 | period: .half 100, 250, -1, 0xFFFF  # 정렬 안 됨 (경고)
examples/coverage_all.s: text 328 B @0x00010000, data 80 B @0x00010150, bss 192 B @0x000101A0
  -> examples/coverage_all.bin (416 바이트), examples/coverage_all.lst
examples/example0_sw_led.s: text 64 B @0x00010000, data 4 B @0x00010040, bss 0 B @0x00010050
  -> examples/example0_sw_led.bin (68 바이트), examples/example0_sw_led.lst
examples/slide19_listing.s: text 44 B @0x00010000, data 4 B @0x00010030, bss 0 B @0x00010040
  -> examples/slide19_listing.bin (52 바이트), examples/slide19_listing.lst
```

## 1. 명령 56개 인코딩 vs llvm-mc

```
명령 종류 56개, 테스트 2045줄, 불일치 0줄
  add        40줄  OK
  addi       40줄  OK
  and        40줄  OK
  andi       40줄  OK
  auipc      40줄  OK
  beq        40줄  OK
  bge        40줄  OK
  bgeu       40줄  OK
  blt        40줄  OK
  bltu       40줄  OK
  bne        40줄  OK
  csrrc      40줄  OK
  csrrci     40줄  OK
  csrrs      40줄  OK
  csrrsi     40줄  OK
  csrrw      40줄  OK
  csrrwi     40줄  OK
  div        40줄  OK
  divu       40줄  OK
  ebreak      1줄  OK
  ecall       1줄  OK
  fence       1줄  OK
  jal        40줄  OK
  jalr       40줄  OK
  lb         40줄  OK
  lbu        40줄  OK
  lh         40줄  OK
  lhu        40줄  OK
  lui        40줄  OK
  lw         40줄  OK
  mret        1줄  OK
  mul        40줄  OK
  mulh       40줄  OK
  mulhsu     40줄  OK
  mulhu      40줄  OK
  or         40줄  OK
  ori        40줄  OK
  rem        40줄  OK
  remu       40줄  OK
  sb         40줄  OK
  sh         40줄  OK
  sll        40줄  OK
  slli       40줄  OK
  slt        40줄  OK
  slti       40줄  OK
  sltiu      40줄  OK
  sltu       40줄  OK
  sra        40줄  OK
  srai       40줄  OK
  srl        40줄  OK
  srli       40줄  OK
  sub        40줄  OK
  sw         40줄  OK
  wfi         1줄  OK
  xor        40줄  OK
  xori       40줄  OK
```

## 2. 프로그램 전체 바이트 비교 vs llvm-mc + ld.lld

```
[일치] asm_example1.s             716 바이트  (명령 170개, data 28 B)
[일치] asm_example2.s             796 바이트  (명령 166개, data 124 B)
[일치] asm_example3.s             884 바이트  (명령 200개, data 84 B)
[일치] asm_example4.s            2380 바이트  (명령 479개, data 460 B)
[일치] coverage_all.s             416 바이트  (명령 82개, data 80 B)
[일치] example0_sw_led.s           68 바이트  (명령 16개, data 4 B)
[일치] slide19_listing.s           52 바이트  (명령 11개, data 4 B)
```

## 3. 오류 검출

```
[통과] e01_undefined_label.s          오류: 정의되지 않은 심볼 'nowhere'
[통과] e02_duplicate_label.s          오류: 중복 정의된 심볼 'loop' (2번 줄에서 이미 정의됨)
[통과] e03_imm_range.s                오류: 12비트 즉시값 5000 이(가) 범위(-2048 ~ 2047)를 벗어남
[통과] e04_load_offset_range.s        오류: 12비트 즉시값 4096 이(가) 범위(-2048 ~ 2047)를 벗어남
[통과] e05_branch_range.s             오류: 분기 거리 4100 이(가) 범위(-4096 ~ +4094, ±4 KiB)를 벗어남
[통과] e06_bad_register.s             오류: 잘못된 레지스터 'x32'
[통과] e07_operand_count.s            오류: 'add' 의 피연산자 개수가 잘못됨 (3개 필요, 2개 받음)
[통과] e08_unknown_instr.s            오류: 알 수 없는(지원하지 않는) 명령 'fadd.s'
[통과] e09_unsupported_directive.s    오류: 지원하지 않는 지시어 '.section'
[통과] e10_bss_value.s                오류: .bss 영역에는 값을 넣는 지시어 '.word' 를 쓸 수 없음 (.space/.align 만 가능)
[통과] e11_shamt.s                    오류: shamt 32 이(가) 범위(0 ~ 31)를 벗어남
[통과] e12_equ_redefine.s             오류: 중복 정의된 심볼 'LEDR' (2번 줄에서 이미 정의됨)
[통과] e13_byte_range.s               오류: .byte 값 300 이(가) 범위(-128 ~ 255)를 벗어남
[통과] e14_local_label.s              오류: 라벨 '1' 는 숫자로 시작할 수 없음 (지역 라벨 1: 1b 1f 미지원)
[통과] e15_csr_uimm.s                 오류: CSR 즉시값 32 이(가) 범위(0 ~ 31)를 벗어남
[통과] e16_jal_range.s                오류: jal 거리 2031616 이(가) 범위(±1 MiB)를 벗어남
[통과] e17_misaligned_instr.s         오류: 명령어 주소 0x1 가 4의 배수가 아님 (.align 2 필요)
[통과] e18_li_range.s                 오류: li 값 4294967296 이(가) 32비트 범위를 벗어남
오류 테스트 18개 중 실패 0개
```

예: `python3 rvasm.py tests/errors/e05_branch_range.s`

```
e05_branch_range.s:2: 오류: 분기 거리 4100 이(가) 범위(-4096 ~ +4094, ±4 KiB)를 벗어남
       2 | _start: beq a0, a1, far
오류 1개 — tests/errors/e05_branch_range.bin 을(를) 만들지 않음
```

## 4. 에뮬레이터 실행

```
== 과제 21쪽 예제 (SW → LED, count++)
    [OK] SW=0x2AA → LEDR=0x2AA
    [OK] SW=0x155 → LEDR=0x155
    [OK] count 증가 (249 → 499)
== 예제 1: 스톱워치 (타이머·KEY 인터럽트, HEX)
    [OK] 시작 화면 00:00.00
    [OK] 정지 상태: 타이머 인터럽트 15회 와도 시간 안 흐름
    [OK] KEY0 → 동작 중 (LEDR0 = 1)
    [OK] 10 ms 인터럽트 123번 → 00:01.23 표시 (HEX3-0=0x3F065B4F)
    [OK] KEY0 다시 → 정지 (LEDR0 = 0)
    [OK] 정지 뒤 3000 명령(타이머 6회) 지나도 그대로
    [OK] 6000틱 더 → 01:01.23 (HEX5-4=0x3F06, HEX3-0=0x3F065B4F)
    [OK] KEY1 → 00:00.00 리셋
== 예제 2: 반응 속도 측정기 (mtime, KEY, HEX, JTAG UART)
    [OK] JTAG UART 배너 출력
    [OK] HEX3-0 = "----"
    [OK] 250 ms 뒤 누름 → "Reaction time: 250 ms"
    [OK] HEX3-0 에 0250 표시
    [OK] 측정 후 LEDR9 꺼짐
    [OK] LEDR9 전에 누름 → "FAIL: too early!"
    [OK] HEX3-0 = "FAIL" (0x71770638)
== 예제 3: 공 튀기기 (VGA 더블 버퍼링, 문자 버퍼, SW, KEY)
    [OK] 문자 버퍼 (1,1) = "BOUNCE:"
    [OK] 문자 버퍼 3행 도움말
    [OK] 앞 버퍼에 빨간 8x8 공 하나 (픽셀 64개)
    [OK] 151 프레임 뒤 공 위치 (113, 43) = 예상 (113, 43)
    [OK] 튕긴 횟수 표시 "0002" = 예상 2
    [OK] KEY0 → 초록 공 (색 ['0x7e0'])
    [OK] SW2-0=7 → 속도 표시 "8"
== 예제 4: 명령 해석기 (JTAG UART, 타이머 인터럽트, LEDR, HEX)
    [OK] 배너와 프롬프트 출력
    [OK] HELP → 명령 목록
    [OK] LED 0x155 → LEDR=0x155, "LEDR8-0 = 0x155"
    [OK] 소문자 led 300 (10진수) → LEDR=300
    [OK] HEX 1234 → HEX3-0=0x065B4F66
    [OK] HEX abcdef → HEX5-4=0x777C HEX3-0=0x395E7971
    [OK] SW (0x2A5) → "SW9-0 = 0x2A5 (677)"
    [OK] 백스페이스 처리: 'LEX⌫D 7' → LED 7
    [OK] TIMER 5 응답
    [OK] 타이머 인터럽트 40회, LEDR9 토글 39회
    [OK] TIMER 0 → 정지
    [OK] 정지 후 인터럽트 없음
    [OK] 모르는 명령 → 안내
    [OK] 인수 없는 LED → 사용법
    [OK] HEX 7자리 → 사용법

검사 40개 중 실패 0개
```

## 5. 과제 문서 19쪽 리스팅과 비교

`examples/slide19_listing.lst` — 문서의 기계어와 모든 줄이 같다.

```
00010000  00040137  lui sp, 0x40                   _start: li sp, _stack_top
00010004  00010113  addi sp, sp, 0                 
00010008  FF2002B7  lui t0, 0xff200                li t0, LEDR
0001000C  00028293  addi t0, t0, 0                 
00010010  00000317  auipc t1, 0x0                  la t1, count
00010014  02030313  addi t1, t1, 32                
00010018  00032383  lw t2, 0(t1)                   loop:   lw t2, 0(t1)
0001001C  00138393  addi t2, t2, 1                 addi t2, t2, 1
00010020  00732023  sw t2, 0(t1)                   sw t2, 0(t1)
00010024  0072A023  sw t2, 0(t0)                   sw t2, 0(t0)
00010028  FF1FF06F  jal zero, 0x10018              j loop
0001002C            (data 앞 0 패딩 4 바이트)           

00010030                                           .data
00010030  00000000                                 count:  .word 0
```

## 6. CPUlator

| 예제 | 로드·실행 | Disassembly 비교 | 동영상 |
|---|---|---|---|
| asm_example1 (스톱워치) | | | |
| asm_example4 (명령 해석기) | | | |

(CPUlator 에서 직접 확인한 뒤 채움)
