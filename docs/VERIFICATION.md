# 검증 과정

목표: **예제 4개를 고치지 않고** 어셈블해서 실행되게 하고, 그 결과가 맞다는 것을 어셈블러와 독립된 도구로 확인한다.
"내 어셈블러가 내 어셈블러를 검사" 하지 않도록, 정답은 모두 **다른 구현**(LLVM, QEMU 기반 CPU)에서 얻었다.

| # | 무엇을 | 정답(기준) | 스크립트 |
|---|---|---|---|
| 1 | 명령 56개 각각의 비트 배치 | LLVM `llvm-mc` 의 인코딩 | `tests/test_encoding.py` |
| 2 | 라벨 주소, 분기/jal 오프셋, la 의 hi/lo, li 확장, 데이터 배치, 영역 정렬 — 프로그램 전체 | LLVM `llvm-mc` + `ld.lld` + `llvm-objcopy` 로 만든 .bin | `tests/crosscheck.py` |
| 3 | 오류 검출 | 과제 문서 20쪽 "반드시 잡아야 하는 오류" 목록 | `tests/test_errors.py` |
| 4 | 실제로 동작하는가 | Unicorn(QEMU) RISC-V CPU + DE10-Lite 장치 모델에서 실행 | `tests/emulate.py` |
| 5 | 실제 환경 | CPUlator rv32-de10-lite | 수동 (동영상) |

환경: Python 3.13, LLVM 18.1.3, unicorn 2.1.4. 한 번에 실행: `sh tests/run_all.sh`

---

## 1. 명령 인코딩 — llvm-mc 와 비교

- 명령 56개마다 레지스터(`x0~x31`, ABI 이름, `fp`)와 즉시값을 무작위로 고르되, 40% 확률로 **경계값**
  (최솟값, 최댓값, 0, 1, −1) 을 고른다. 56개 × 40회 ≈ 2045줄.
- 같은 줄을 우리 어셈블러와 `llvm-mc -triple=riscv32 -mattr=+m -show-encoding` 에 넣고 32비트 값을 비교.
- 분기/jal 은 llvm-mc 에는 오프셋 숫자를, 우리 쪽에는 `TEXT_START + 4*i + (오프셋)` 식을 줘서 같은 대상을 가리키게 함.
- 결과: **2045줄 불일치 0**. → S/B/J 의 즉시값 조각 배치, srai 의 funct7, CSR 명령 모두 확인.

## 2. 프로그램 전체 — LLVM 으로 따로 빌드해서 바이트 비교

LLVM 이 라벨 주소, `%pcrel_hi/%pcrel_lo`, 분기 오프셋, 데이터 배치를 **스스로** 계산하게 하고, 과제 규칙과 표준 동작이
다른 곳만 소스를 기계적으로 바꿨다.

| 다른 점 | GNU/LLVM 기본 | 과제 규칙 | crosscheck 에서의 처리 |
|---|---|---|---|
| `li` 12비트 밖, 하위 12비트 = 0 | `lui` 1개 | 항상 `lui+addi` | 과제 규칙을 LLVM 매크로(`.if` + `%hi/%lo`)로 정의. 값 계산은 LLVM 이 함 |
| `call` / `tail` | `auipc+jalr` | `jal ra` / `jal x0` | `jal` 로 바꿈 |
| 미리 정의된 심볼 | 없음 | 5개 | `.equ` 2개 + 링커 스크립트에서 `_data_start` 등 정의 |
| 메모리 배치 | 링커 | text 0x10000, data/bss 16 정렬 | 같은 배치의 링커 스크립트 |

결과: 예제 1~4, 21쪽 예제, 19쪽 예제, coverage_all — **7개 모두 바이트 단위로 같음**.

**비교가 제대로 동작하는지 확인 (mutation test)**: 어셈블러의 분기 인코더에서 imm[11] 비트 하나를 일부러 뒤집으면
`[불일치] asm_example2.s … 첫 차이 주소 0x00010060 (우리 fe050e63, LLVM fe050ee3)` 로 바로 잡힌다.

`coverage_all.s` 는 예제에 안 나오는 것까지 덮기 위해 만든 소스: `li` 의 경계(2047, −2048, 2048, 0x80000000,
0xFFFFFFFF, lo = −1 인 경우), 모든 가상 명령, 미리 정의된 심볼 5개를 `la` 로 읽기, `.word` 에 라벨(점프 테이블),
문자열 이스케이프(`\t \\ \" \0 \x41 \101`), `.space n, fill`, `.align`, `.bss`, `.text` 재진입.

## 3. 오류 검출

`tests/errors/*.s` 18개. 첫 줄의 `# EXPECT:` 문구가 오류 출력에 있고, 종료 코드가 1이고, `.bin` 이 만들어지지
않아야 통과. 과제 20쪽 목록(미정의/중복 라벨, `addi t0, t0, 5000`, `lw t0, 4096(sp)`, 분기 거리 초과,
`add t0, t1`, `lw x32, 0(sp)`, `fadd.s`, `.section`) + shamt, .equ 재정의, .byte 범위, 지역 라벨, CSR uimm, jal 거리,
정렬 안 된 명령, li 범위, .bss 의 .word. 결과: **18/18 통과**.

## 4. 에뮬레이터에서 실행

`.bin` 을 Unicorn(QEMU 기반) RV32 CPU 의 0x00010000 에 올리고 PC = 0x00010000 에서 실행한다.
DE10-Lite 장치는 파이썬으로 모델링: LEDR, HEX3-0/HEX5-4, SW, KEY(Interruptmask, Edgecapture — 1 을 쓰면 지움),
JTAG UART(수신 큐, RVALID, WSPACE), 인터벌 타이머(Status TO/RUN, Control ITO/CONT/START/STOP, Period),
mtime(0xFF202100), VGA 픽셀 버퍼 컨트롤러(Buffer/Backbuffer/Status.S, swap), 문자 버퍼.
인터럽트는 기계 모드 트랩 진입(mepc ← PC, mcause ← 0x80000000|IRQ, MPIE ← MIE, MIE ← 0, PC ← mtvec)을 직접 넣고,
복귀는 프로그램의 `mret` 을 CPU 가 그대로 실행한다. 시간은 명령 1개 = 1000틱(50 MHz 기준) 으로 빠르게 흐르게 했다.

| 예제 | 확인한 것 |
|---|---|
| 21쪽 | SW 를 바꾸면 LEDR 이 따라감, count 증가 |
| 1 스톱워치 | 시작 화면 00:00.00, 정지 상태에서는 타이머 인터럽트가 와도 그대로, KEY0 → 시작(LEDR0), 10 ms 인터럽트 123번 → **00:01.23**, 6000번 더 → **01:01.23** (초→분 올림), KEY1 → 리셋 |
| 2 반응 속도 | 배너, `----`, KEY0 → 임의 지연 후 LEDR9, 250 ms 뒤 KEY0 → **"Reaction time: 250 ms"** + HEX `0250`, 너무 일찍 누르면 **"FAIL: too early!"** + HEX `FAIL` |
| 3 공 튀기기 | 문자 버퍼 `BOUNCE:` / 도움말, 앞 버퍼에 8x8 빨간 공 하나(픽셀 64개), 151 프레임 뒤 공 위치와 튕긴 횟수가 파이썬으로 같은 규칙을 계산한 값과 같음, KEY0 → 초록, SW=7 → 속도 8 |
| 4 명령 해석기 | HELP, `LED 0x155`, 소문자 `led 300`(10진수), `HEX 1234`, `HEX abcdef`, `SW`(0x2A5 → "0x2A5 (677)"), 백스페이스, `TIMER 5` → 인터럽트 40회·LEDR9 토글 39회, `TIMER 0` → 정지, 모르는 명령, 사용법 안내 |

결과: **검사 40개 모두 통과**.

---

## 검증 중 생긴 문제와 수정

어셈블러의 인코딩 자체는 처음 작성한 버전에서 검증 1·2 를 모두 통과했다. 대신 **검증 도구** 쪽에서 문제가 여럿 나왔고,
각각 원인을 찾아 고쳤다. (어셈블러가 틀렸는지, 검사가 틀렸는지를 구분하는 것이 이 과정의 핵심이었다.)

| # | 증상 | 원인 | 수정 |
|---|---|---|---|
| 1 | 인코딩 테스트에서 `오류: 잘못된 숫자 '0x'` — `jal t6, 0x-41210` | 테스트 생성기가 음수 주소를 `0x-…` 로 출력. 어셈블러는 잘못된 숫자를 정확히 오류로 잡은 것 | 대상 주소를 10진수 / `TEXT_START + … + (오프셋)` 식으로 생성 (식 계산기도 함께 검증됨) |
| 2 | crosscheck: LLVM `error: too many positional arguments` (`LI__ a3, 100 * 4 / 3 - 7 % 4`) | GNU 매크로 인자는 공백으로도 나뉨 | 변환할 때 식의 공백을 지우고 괄호로 감쌈 |
| 3 | crosscheck: coverage_all 불일치, 첫 차이 0x000100CC (`06c000ef` vs `070000ef`) | `tail` 을 LLVM 은 `auipc+jalr`(8바이트), 우리는 과제 규칙대로 `jal x0`(4바이트) 로 확장 → 그 뒤 주소가 4씩 밀림 | crosscheck 변환에 `tail → jal x0` 추가. 어셈블러는 그대로 |
| 4 | coverage_all 의 `.half` 정렬 경고가 안 나옴 | 소스의 바이트 수를 잘못 세서 실제로는 정렬된 주소였음 | `.byte` 개수를 바꿔 홀수 주소에 놓이게 하고 경고 출력 확인 |
| 5 | 에뮬레이터: 예제 1 에서 타이머 인터럽트가 한 번도 안 들어감 | QEMU 의 `mie` 레지스터는 표준 비트(3, 7, 11)만 저장하고 DE10 플랫폼 IRQ 16·18 비트를 버림 (CPUlator 는 저장함) | 에뮬레이터에서 `mie` 를 바꾸는 CSR 명령에 훅을 걸어 그림자 레지스터로 관리 |
| 6 | 에뮬레이터: 예제 4 `list index out of range` | HELP 출력 `LED <value> | …` 안의 `"> "` 를 프롬프트로 오인해서 너무 일찍 멈춤 | 프롬프트 판정을 `"\n> "` 로 |
| 7 | 에뮬레이터: 예제 3 공 위치 (113, 43) ≠ 예상 (114, 44) | 프레임 수를 `swap 횟수 − 2` 로 셈. 초기화에서 swap 은 1번뿐 | `swap 횟수 − 1` 로 고침 → 위치·튕긴 횟수 일치 |
| 8 | 에뮬레이터: 예제 1 이 00:01.**24** 표시 (기대 .23) | 테스트가 KEY0 인터럽트 400 명령 **뒤**부터 틱을 셌음 → 그 사이 들어온 틱 1개가 빠짐 | KEY0 인터럽트 직후부터 세도록 수정 → 정확히 00:01.23, 01:01.23 |
| 9 | (개선) 리스팅에 `csrrw zero, 0x305, t0` | CSR 을 숫자로만 표시 | `csrrw zero, mtvec, t0` 처럼 이름 표시 |

---

## 5. CPUlator 확인

### 내 .bin 실행
1. <https://cpulator.01xz.net/?sys=rv32-de10-lite>
2. 상단 **File → Load/Save Memory...** → Format **Raw** → Start address `10000` → **Load from file ...** → `examples/asm_example1.bin`
3. **Registers** 창에서 `pc` = `00010000` → **Continue (F3)**
4. 예제 1: KEY0 을 눌렀다 떼면 HEX 가 흐름, 다시 누르면 정지, KEY1 리셋 / 예제 4: JTAG UART 창을 클릭하고 `HELP`, `LED 0x155`, `TIMER 500` 입력

### 기계어 비교
Disassembly 창(0x10000 부터)의 기계어를 `.lst` 의 두 번째 열과 비교한다. `.bin` 을 메모리에 올린 경우에는 완전히 같아야 한다.

같은 소스를 CPUlator 편집기에서 **Compile and Load** 하면 GNU as 가 어셈블하므로 아래 차이가 생긴다 (어셈블러 오류가 아님):
- `li rd, 0xFF200000` 처럼 하위 12비트가 0 이면 GNU 는 `lui` 1개 → 우리는 과제 규칙대로 `lui + addi 0` 2개
- `call` → GNU 는 `auipc + jalr` 2개, 우리는 `jal ra` 1개
- 그래서 그 뒤 주소가 밀린다. 차이 나는 곳이 이 두 경우뿐인지 확인하면 된다.
