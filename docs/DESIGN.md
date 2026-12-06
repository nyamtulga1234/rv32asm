# 어셈블러 동작 상세

`rvasm.py` 는 `Assembler` 클래스 하나가 소스 전체를 받아 **Pass 0 → Pass 1 → 배치 → Pass 2 → 출력** 순서로 처리한다.

```
prog.s ──► Pass 0 (줄 해석, .equ 계산) ──► Pass 1 (크기·주소) ──► 영역 배치 ──► Pass 2 (인코딩) ──► prog.bin / prog.lst
```

## 1. 줄 해석 (Pass 0)

한 줄 = `[라벨:]… [명령 또는 지시어 피연산자…] [# 주석]`

| 단계 | 처리 |
|---|---|
| 주석 제거 | `#` 부터 줄 끝까지. 단, `"…"` 문자열과 `'#'` 문자 상수 안의 `#` 는 주석이 아님 (`strip_comment`) |
| 라벨 | 줄 앞의 `이름:` 를 반복해서 떼어 냄 (`a: b: nop` 도 가능). 이름 = 영문자·`_`·`.` 로 시작, 영문자·숫자·`_`·`.`. 숫자로 시작하면 오류 (지역 라벨 미지원) |
| 명령/지시어 | 첫 단어. 소문자로 바꿔 비교 (대소문자 무시) |
| 피연산자 | **최상위** 쉼표로 나눔 — 괄호 `( )`, 문자열, 문자 상수 안의 쉼표는 나누지 않음 (`split_operands`) |

라벨 이름은 대소문자를 구분한다. 레지스터와 명령 이름은 구분하지 않는다.

### .equ 처리
모든 `.equ` 를 먼저 모아 심볼 표에 넣고, 값을 반복해서 계산한다. 그래서 `.equ A, B+1` 이 `.equ B, …` 보다
먼저 나와도 된다. 순환 참조, 라벨 주소를 값으로 쓰는 경우, 재정의는 오류.

## 2. 식 계산기

`ExprParser` — 재귀 하강 파서. 우선순위는 C 언어와 같다 (낮은 것 → 높은 것).

```
|   ^   &   << >>   + -   * / %   단항(- + ~)   괄호·숫자·심볼·%hi()·%lo()
```

- 숫자: 10진수, `0x` 16진수, `0b` 2진수, `0o`/앞자리 `0` 8진수 (GNU as 와 같음), 문자 상수 `'A'` `'\n'` `'\0'` `'\x41'`
- `/` `%` 는 C 처럼 0 방향 절사
- 심볼: `.equ` 상수, 라벨, 미리 정의된 심볼 5개
- `%hi(x) = ((x + 0x800) >> 12) & 0xFFFFF`, `%lo(x) = x − (hi << 12)` (부호 있는 12비트)
- 레지스터 이름을 즉시값 자리에 쓰면 오류

과제에서 식은 선택 사항이지만, 주어진 예제 4개가 `(1 << IRQ_TIMER) | (1 << IRQ_KEY)`, `0x80000000 | IRQ_TIMER`,
`SCREEN_H * 512 / 4`, `-'a' + 10` 을 쓰므로 "예제를 수정하지 않고" 돌리기 위해 구현했다.

## 3. Pass 1 — 크기와 주소

영역마다 위치 카운터(`lc['text'|'data'|'bss']`)를 두고, 줄마다

1. 라벨 → `(영역, 현재 오프셋)` 으로 심볼 등록 (중복이면 오류)
2. `.text/.data/.bss` → 현재 영역 변경 (같은 영역이 여러 번 나오면 이어 붙음, 첫 줄에 없으면 `.text`)
3. 명령/지시어 크기만큼 카운터 증가

| 항목 | 크기 |
|---|---|
| 실제 명령, 대부분의 가상 명령 (`call`, `j`, `bgt` …) | 4 |
| `la` | 항상 8 (auipc + addi) |
| `li` | 값이 Pass 1 에서 알려져 있고 −2048~2047 이면 4, 아니면 8 |
| `.byte/.half/.word` | 1/2/4 × 값 개수 |
| `.ascii/.asciz` | 문자열 바이트 수 (+1) |
| `.space n` | n (Pass 1 에서 계산 가능한 상수여야 함) |
| `.align k` | `pad = (2^k − lc % 2^k) % 2^k` |

**li 크기를 Pass 1 에서 정하는 규칙**: 값이 숫자·`.equ`·`_stack_top`·`TEXT_START` 로만 이루어지면 그 자리에서 계산해
범위를 본다. 라벨이나 `_data_start` 같이 주소가 정해지지 않은 심볼이 들어가면 항상 8바이트로 잡는다.
결정한 크기는 `st.li_long` 에 저장해 두고 Pass 2 는 반드시 그대로 따른다 (두 Pass 의 크기가 달라지면 내부 오류로 잡음).

그 밖의 검사: `.bss` 안의 명령·값 지시어는 오류, 명령 주소가 4의 배수가 아니면 오류,
`.half/.word` 가 정렬되지 않은 주소에 오면 경고.

## 4. 영역 배치

```
text_base  = 0x00010000
data_base  = align16(text_base + text 크기)    = _data_start
bss_base   = align16(data_base + data 크기)    = _bss_start
_bss_end   = bss_base + bss 크기
_stack_top = 0x00040000 (상수),  TEXT_START = 0x00010000 (상수)
```
라벨 값 = 영역 시작 + 오프셋. 이 시점에 모든 심볼 값이 정해진다.

## 5. Pass 2 — 인코딩

### 포맷 6종
```
R  funct7 | rs2 | rs1 | funct3 | rd | opcode
I  imm[11:0]      | rs1 | funct3 | rd | opcode
S  imm[11:5] | rs2 | rs1 | funct3 | imm[4:0] | opcode
B  imm[12|10:5] | rs2 | rs1 | funct3 | imm[4:1|11] | opcode
U  imm[31:12] | rd | opcode
J  imm[20|10:1|11|19:12] | rd | opcode
```
`enc_b` / `enc_j` 는 오프셋을 정수로 먼저 구하고(`target − pc`), 짝수·범위(B ±4 KiB, J ±1 MiB)를 검사한 뒤
마스크와 시프트로 조각을 뽑아 배치한다.

| 명령 | 범위 검사 |
|---|---|
| I 즉시값, 로드/스토어 오프셋, jalr | −2048 ~ 2047 |
| slli/srli/srai shamt | 0 ~ 31 (`srai` 는 imm[11:5] = 0100000) |
| lui/auipc | 0 ~ 0xFFFFF (음수 −0x80000 까지 허용 후 마스크) |
| 분기 | 짝수, −4096 ~ +4094 |
| jal | 짝수, −2^20 ~ 2^20−2 |
| CSR 번호 / uimm5 | 0 ~ 0xFFF / 0 ~ 31 |
| li | −2^31 ~ 2^32−1 |
| `.byte/.half/.word` | −128~255 / −32768~65535 / −2^31~2^32−1 |

고정 인코딩: `ecall 0x00000073`, `ebreak 0x00100073`, `fence 0x0FF0000F` (`fence iorw, iorw` 도 허용),
`mret 0x30200073`, `wfi 0x10500073`.

### li / la 확장
```
li rd, imm   (12비트 밖)            la rd, symbol
  hi = (imm + 0x800) >> 12           delta = symbol − PC(auipc)
  lo = imm − (hi << 12)              hi = (delta + 0x800) >> 12,  lo = delta − (hi << 12)
  lui  rd, hi                        auipc rd, hi
  addi rd, rd, lo   (lo==0 이어도)    addi  rd, rd, lo
```
`0x80000000` 이상 값은 32비트 부호 있는 수로 바꿔서 계산한다 (`to_signed32`). 예: `li t0, 0x12345FFF` → `lui t0, 0x12346`, `addi t0, t0, -1`.

### 가상 명령 치환
| 가상 명령 | 실제 명령 |
|---|---|
| `nop` | `addi x0, x0, 0` |
| `mv rd, rs` / `not` / `neg` | `addi rd, rs, 0` / `xori rd, rs, -1` / `sub rd, x0, rs` |
| `seqz` / `snez` / `sltz` / `sgtz` | `sltiu rd, rs, 1` / `sltu rd, x0, rs` / `slt rd, rs, x0` / `slt rd, x0, rs` |
| `j L` / `jal L` / `call L` / `tail L` | `jal x0, L` / `jal ra, L` / `jal ra, L` / `jal x0, L` |
| `jr rs` / `ret` / `jalr rs` | `jalr x0, 0(rs)` / `jalr x0, 0(ra)` / `jalr ra, 0(rs)` |
| `beqz bnez bltz bgez` | `beq/bne/blt/bge rs, x0, L` |
| `blez bgtz` | `bge/blt x0, rs, L` |
| `bgt ble bgtu bleu a, b, L` | `blt bge bltu bgeu b, a, L` (순서 바꿈) |
| `csrr rd, c` / `csrw c, rs` / `csrs` / `csrc` | `csrrs rd, c, x0` / `csrrw x0, c, rs` / `csrrs x0, c, rs` / `csrrc x0, c, rs` |
| `csrwi` / `csrsi` / `csrci c, imm` | `csrrwi` / `csrrsi` / `csrrci x0, c, imm` |

### 과제 문서와 다르게 정한 부분 (이유)
| 항목 | 과제 문서 | 구현 | 이유 |
|---|---|---|---|
| `jal label` (피연산자 1개) | `jal a0, label` 로 표기 | `jal ra, label` | RISC-V 표준(GNU as, LLVM)이 `ra`. 예제 1~4 가 모두 `jal SUB` → `ret` 으로 돌아오므로 `a0` 이면 동작하지 않음. 문서의 오타로 판단 |
| 식 | 지원하지 않아도 됨 | 지원 | 예제를 고치지 않고 돌리기 위해 |
| 추가 가상 명령 | 20개 | `csrs bgtz bltz` 등 추가 | 예제 1·3·4 가 사용 (문서 11쪽 "몇 개 더 있으니 매뉴얼을 참고" 에 해당) |
| `.text` 안의 `.align` 패딩 | 0 | 0 | 문서대로. (GNU/LLVM 은 nop 으로 채움 — 명령 사이에 `.byte` 를 쓰지 않으면 패딩이 생기지 않으므로 차이 없음) |

## 6. 출력

- **prog.bin**: `text ‖ 0 패딩(data 시작까지) ‖ data`. 파일 오프셋 = 주소 − 0x00010000. `.bss` 는 넣지 않는다. 바이너리 모드로 기록.
  data 가 없으면 text 만.
- **prog.lst**: 각 줄 `주소  기계어(8자리)  실제 명령  원본 소스`. 가상 명령은 확장된 명령을 모두 보여 준다.
  데이터는 4바이트씩 (`.word` 는 워드 값, 나머지는 바이트 열). 끝에 심볼 표 (이름, 값, `T/D/B` 영역 / `=` .equ / `A` 미리 정의 / `G` .globl).
- **오류**: 모든 오류를 모아 `파일:줄: 오류: 메시지` + 원본 줄을 출력하고 종료 코드 1. **`.bin` 은 만들지 않고, 예전 `.bin` 이 있으면 지운다.**

## 7. 지원하지 않는 것
F/D/A/C/H 확장, `fence.i`, `sret`, `.section` 등 문서 18쪽 목록의 지시어, 지역 라벨 `1: 1b 1f`, 매크로,
한 줄에 여러 명령(`;`), `%pcrel_hi()`, ELF/HEX 출력 — 만나면 "지원하지 않는 명령/지시어" 오류.
