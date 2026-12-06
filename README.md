# rv32asm — 최소 기능 RV32IM 어셈블러

20252384 냠툴가 · 개인 과제 · **AI(Claude) 사용** (사용한 프롬프트: [docs/PROMPTS.md](docs/PROMPTS.md))

텍스트 어셈블리 소스(`.s`)를 읽어 CPUlator **rv32-de10-lite** 에서 그대로 실행되는
raw 바이너리 이미지(`.bin`)와 리스팅(`.lst`)을 만드는 two-pass 어셈블러다.
파이썬 파일 하나(`rvasm.py`)이고 표준 라이브러리만 사용한다.

```
python3 rvasm.py examples/asm_example1.s        # → asm_example1.bin, asm_example1.lst
python3 rvasm.py prog.s -o out.bin --no-lst
```

## 결과 요약

| 검증 | 방법 | 결과 |
|---|---|---|
| 1. 명령 인코딩 | CPU 명령 56개 × 무작위·경계값 2045줄을 LLVM `llvm-mc` 와 비교 | 불일치 **0** |
| 2. 프로그램 전체 | 예제 7개를 LLVM(`llvm-mc`+`ld.lld`)으로 따로 빌드해 `.bin` 바이트 비교 | **7/7 일치** |
| 3. 오류 검출 | 잘못된 소스 18종 → 오류 메시지 + `.bin` 미생성 확인 | **18/18 통과** |
| 4. 실행 | `.bin` 을 Unicorn CPU 에뮬레이터 + DE10-Lite 장치 모델에서 실행 (예제 4개 + 21쪽 예제) | 검사 **40/40 통과** |
| 5. CPUlator | 예제 1(스톱워치)·예제 4(명령 해석기)의 `.bin` 을 CPUlator 에 로드해 실행 | [동영상](demo/rv32asm_demo.mp4) |

과제 문서 19쪽 리스팅의 기계어(`00040137 00010113 FF2002B7 …`)와도 한 줄씩 같다
(`examples/slide19_listing.lst`). 자세한 내용: [검증 과정](docs/VERIFICATION.md) · [검증 결과](docs/RESULTS.md).

## 파일 구성

| 경로 | 내용 |
|---|---|
| `rvasm.py` | 어셈블러 본체 |
| `examples/asm_example1~4.s` | 과제 예제 4개 (스톱워치, 반응 속도, 공 튀기기, 명령 해석기) — **원본 그대로, 수정 없음** |
| `examples/example0_sw_led.s` | 과제 문서 21쪽 예제 (SW → LED) |
| `examples/slide19_listing.s` | 과제 문서 19쪽 리스팅 예시 |
| `examples/coverage_all.s` | 지시어 11개, 가상 명령 전부, 미리 정의된 심볼 5개를 모두 쓰는 검증용 소스 |
| `examples/*.bin`, `*.lst` | 어셈블 결과 (CPUlator 에 로드하는 파일) |
| `tests/test_encoding.py` | 검증 1 |
| `tests/crosscheck.py` | 검증 2 |
| `tests/test_errors.py`, `tests/errors/*.s` | 검증 3 |
| `tests/emulate.py` | 검증 4 |
| `tests/run_all.sh` | 전부 실행 |
| `assemble_demo.bat` | (Windows) 예제 1·4 를 어셈블하는 배치 파일 (동영상에서 사용) |
| `demo/rv32asm_demo.mp4` | 동작 동영상 |
| `docs/DESIGN.md` | 어셈블러 동작 상세 |
| `docs/VERIFICATION.md` | 검증 과정, 발견한 문제와 수정 내역, CPUlator 확인 방법 |
| `docs/RESULTS.md` | 검증 결과 (실행 로그) |
| `docs/PROMPTS.md` | AI 에 준 프롬프트 |

## 구현 범위

- **CPU 명령 56개**: RV32I 40 (R 10 · I 15 · S 3 · B 6 · U 2 · J 1 · ecall/ebreak/fence), M 8, Zicsr 6 + mret + wfi
- **가상 명령**: `li la mv nop not neg j jr call ret beqz bnez bgt ble bgtu bleu csrr csrw csrsi csrci`
  + 예제에서 쓰는 `csrs bgtz bltz jal(피연산자 1개)` + 표준 `csrc csrwi tail seqz snez sltz sgtz blez bgez jalr(1·2·3개)`
- **지시어 11개**: `.text .data .bss .globl(.global) .equ .byte .half .word .ascii .asciz .space .align`
- **미리 정의된 심볼 5개**: `TEXT_START _data_start _bss_start _bss_end _stack_top`
- **식**: `+ - * / % << >> & | ^ ~ ( )`, 문자 상수 `'A' '\n'`, `%hi() %lo()` — 예제 4개가 `(1 << IRQ_TIMER) | (1 << IRQ_KEY)`,
  `0x80000000 | IRQ_TIMER`, `SCREEN_H * 512 / 4`, `-'a' + 10` 같은 식을 쓰므로 지원 (과제상 선택 사항)
- **CSR 이름 9개** (`mstatus mie mtvec mscratch mepc mcause mtval mip mhartid`) + 숫자 + 몇 개 더
- **출력**: `prog.bin` (text ‖ 0 패딩 ‖ data, 0x00010000 기준), `prog.lst` (주소 · 기계어 · 실제 명령 · 원본 소스 · 심볼 표)
- **오류**: 미정의/중복 라벨, 즉시값·분기·jal 범위 초과, 홀수 오프셋, 잘못된 레지스터·피연산자 개수,
  알 수 없는 명령/지시어, .bss 의 값 지시어 등. **오류가 하나라도 있으면 `.bin` 을 만들지 않는다.**

## 동작 동영상

[demo/rv32asm_demo.mp4](demo/rv32asm_demo.mp4) (3분 47초)
1. `assemble_demo.bat` 실행 — `python rvasm.py examples\asm_example1.s`, `python rvasm.py examples\asm_example4.s` 로
   `asm_example1.bin` (716 B), `asm_example4.bin` (2380 B) 생성
2. 예제 1 (스톱워치): `.bin` 을 CPUlator 에 로드 → pc=0x10000 → 실행, KEY0 시작/정지, KEY1 리셋
3. 예제 4 (명령 해석기): `.bin` 로드 → 실행, `HELP`, `LED 0x155`, `HEX 123456`, `SW`, `TIMER 500`

## CPUlator 에서 실행하기

1. <https://cpulator.01xz.net/?sys=rv32-de10-lite> 접속
2. 상단 **File → Load/Save Memory...** → Format **Raw** (기본값 Text 가 아님에 주의) → Start address `10000` → **Load from file ...** → `examples/asm_exampleN.bin` 선택
3. **Registers** 창에서 `pc` 를 `0x00010000` 으로 설정 → **Continue**
4. Disassembly 창의 기계어를 `examples/asm_exampleN.lst` 와 비교

(CPUlator 의 *Compile and Load* 는 GNU as 를 쓰므로 `li` 를 `lui` 1개로 줄이거나 `call` 을 `auipc+jalr` 로 늘리는 등
가상 명령 확장이 과제 규칙과 달라 주소가 어긋날 수 있다. 자세한 비교 방법은 [docs/VERIFICATION.md](docs/VERIFICATION.md#5-cpulator-확인).)

## 테스트 실행

```
pip install unicorn          # 검증 4 에만 필요
sh tests/run_all.sh          # 검증 1, 2 에는 llvm-mc / ld.lld / llvm-objcopy 필요 (LLVM 18 에서 확인)
```
