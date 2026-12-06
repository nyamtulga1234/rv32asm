#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
rvasm.py — 최소 기능 RV32IM + Zicsr 어셈블러 (단일 파일, 파이썬 표준 라이브러리만 사용)

    python3 rvasm.py prog.s              # prog.bin, prog.lst 생성
    python3 rvasm.py prog.s -o out.bin   # 출력 이름 지정
    python3 rvasm.py prog.s --no-lst     # 리스팅 생략

메모리 배치 (링커 없음, 고정 주소)
    .text  : 0x00010000 부터 (첫 명령 = 진입점)
    .data  : text 끝을 16바이트로 올린 주소 (_data_start)
    .bss   : data 끝을 16바이트로 올린 주소 (_bss_start ~ _bss_end), 파일에는 기록하지 않음
    출력 .bin = text ‖ 0 패딩 ‖ data  (raw binary, 0x00010000 에 로드)
"""
import argparse
import os
import sys

TEXT_START = 0x00010000
STACK_TOP = 0x00040000

# --------------------------------------------------------------------------
# 레지스터 / CSR
# --------------------------------------------------------------------------
ABI_NAMES = ['zero', 'ra', 'sp', 'gp', 'tp', 't0', 't1', 't2', 's0', 's1',
             'a0', 'a1', 'a2', 'a3', 'a4', 'a5', 'a6', 'a7',
             's2', 's3', 's4', 's5', 's6', 's7', 's8', 's9', 's10', 's11',
             't3', 't4', 't5', 't6']
REGS = {f'x{i}': i for i in range(32)}
REGS.update({name: i for i, name in enumerate(ABI_NAMES)})
REGS['fp'] = 8

CSR_NAMES = {
    # 과제에서 요구한 9개
    'mstatus': 0x300, 'mie': 0x304, 'mtvec': 0x305, 'mscratch': 0x340,
    'mepc': 0x341, 'mcause': 0x342, 'mtval': 0x343, 'mip': 0x344, 'mhartid': 0xF14,
    # 추가로 받아 주는 이름 (숫자로 써도 됨)
    'misa': 0x301, 'mvendorid': 0xF11, 'marchid': 0xF12, 'mimpid': 0xF13,
    'mcycle': 0xB00, 'minstret': 0xB02, 'mcycleh': 0xB80, 'minstreth': 0xB82,
    'cycle': 0xC00, 'time': 0xC01, 'instret': 0xC02,
    'cycleh': 0xC80, 'timeh': 0xC81, 'instreth': 0xC82,
}

# --------------------------------------------------------------------------
# 명령 표 (CPU 명령 56개)
# --------------------------------------------------------------------------
OP_R, OP_IMM, OP_LOAD, OP_STORE = 0b0110011, 0b0010011, 0b0000011, 0b0100011
OP_BRANCH, OP_JAL, OP_JALR = 0b1100011, 0b1101111, 0b1100111
OP_LUI, OP_AUIPC, OP_SYSTEM = 0b0110111, 0b0010111, 0b1110011

R_OPS = {   # 이름: (funct7, funct3)   — RV32I 10 + M 8
    'add': (0x00, 0), 'sub': (0x20, 0), 'sll': (0x00, 1), 'slt': (0x00, 2),
    'sltu': (0x00, 3), 'xor': (0x00, 4), 'srl': (0x00, 5), 'sra': (0x20, 5),
    'or': (0x00, 6), 'and': (0x00, 7),
    'mul': (0x01, 0), 'mulh': (0x01, 1), 'mulhsu': (0x01, 2), 'mulhu': (0x01, 3),
    'div': (0x01, 4), 'divu': (0x01, 5), 'rem': (0x01, 6), 'remu': (0x01, 7),
}
I_ALU = {'addi': 0, 'slti': 2, 'sltiu': 3, 'xori': 4, 'ori': 6, 'andi': 7}
I_SHIFT = {'slli': (0x00, 1), 'srli': (0x00, 5), 'srai': (0x20, 5)}
LOADS = {'lb': 0, 'lh': 1, 'lw': 2, 'lbu': 4, 'lhu': 5}
STORES = {'sb': 0, 'sh': 1, 'sw': 2}
BRANCHES = {'beq': 0, 'bne': 1, 'blt': 4, 'bge': 5, 'bltu': 6, 'bgeu': 7}
CSR_REG = {'csrrw': 1, 'csrrs': 2, 'csrrc': 3}
CSR_IMM = {'csrrwi': 5, 'csrrsi': 6, 'csrrci': 7}
FIXED = {'ecall': 0x00000073, 'ebreak': 0x00100073, 'fence': 0x0FF0000F,
         'mret': 0x30200073, 'wfi': 0x10500073}
REAL_OPS = (set(R_OPS) | set(I_ALU) | set(I_SHIFT) | set(LOADS) | set(STORES) |
            set(BRANCHES) | set(CSR_REG) | set(CSR_IMM) | set(FIXED) |
            {'lui', 'auipc', 'jal', 'jalr'})
assert len(REAL_OPS) == 56, len(REAL_OPS)

# 가상 명령 → 몇 개의 실제 명령이 되는지 (li 는 값에 따라 1 또는 2)
PSEUDO_OPS = {
    'nop', 'li', 'la', 'mv', 'not', 'neg', 'seqz', 'snez', 'sltz', 'sgtz',
    'j', 'jr', 'call', 'tail', 'ret',
    'beqz', 'bnez', 'blez', 'bgez', 'bltz', 'bgtz', 'bgt', 'ble', 'bgtu', 'bleu',
    'csrr', 'csrw', 'csrs', 'csrc', 'csrwi', 'csrsi', 'csrci',
}

DIRECTIVES = {'.text', '.data', '.bss', '.globl', '.global', '.equ', '.byte', '.half',
              '.word', '.ascii', '.asciz', '.space', '.align'}
UNSUPPORTED_DIRECTIVES = {'.section', '.rodata', '.string', '.dword', '.float', '.double',
                          '.balign', '.p2align', '.org', '.macro', '.endm', '.include',
                          '.option', '.attribute', '.comm', '.lcomm', '.size', '.type',
                          '.set', '.file', '.ident', '.skip', '.zero', '.short', '.long',
                          '.quad', '.2byte', '.4byte', '.8byte', '.weak', '.local'}


# --------------------------------------------------------------------------
# 오류
# --------------------------------------------------------------------------
class AsmError(Exception):
    pass


class Undefined(AsmError):
    def __init__(self, name):
        super().__init__(f"정의되지 않은 심볼 '{name}'")
        self.name = name


class NotYet(AsmError):
    """Pass 1 에서는 아직 값을 모르는 심볼(라벨 주소 등)."""
    def __init__(self, name):
        super().__init__(f"'{name}' 의 값은 Pass 1 에서 알 수 없음")
        self.name = name


# --------------------------------------------------------------------------
# 문자/문자열 리터럴
# --------------------------------------------------------------------------
SIMPLE_ESC = {'n': 10, 't': 9, 'r': 13, '\\': 92, '"': 34, "'": 39,
              'a': 7, 'b': 8, 'f': 12, 'v': 11, 'e': 27}


def read_escape(s, i):
    """s[i] == '\\' 다음 문자부터 읽어 (값, 다음 위치)."""
    i += 1
    if i >= len(s):
        raise AsmError("문자열이 '\\' 로 끝남")
    c = s[i]
    if c in SIMPLE_ESC:
        return SIMPLE_ESC[c], i + 1
    if c in '01234567':                       # \0, \123 (8진수 최대 3자리)
        j = i
        while j < len(s) and j < i + 3 and s[j] in '01234567':
            j += 1
        return int(s[i:j], 8) & 0xFF, j
    if c == 'x':
        j = i + 1
        while j < len(s) and s[j] in '0123456789abcdefABCDEF':
            j += 1
        if j == i + 1:
            raise AsmError("'\\x' 뒤에 16진수가 없음")
        return int(s[i + 1:j], 16) & 0xFF, j
    raise AsmError(f"알 수 없는 이스케이프 '\\{c}'")


def read_char_literal(s, i):
    """s[i] == "'" — 'A', '\\n' 형식. (값, 다음 위치)."""
    i += 1
    if i >= len(s):
        raise AsmError("문자 상수가 끝나지 않음")
    if s[i] == '\\':
        val, i = read_escape(s, i)
    else:
        val, i = ord(s[i]), i + 1
    if i >= len(s) or s[i] != "'":
        raise AsmError("문자 상수는 '한 글자' 형식이어야 함")
    if val > 0xFF:
        raise AsmError("문자 상수는 ASCII(1바이트) 만 가능")
    return val, i + 1


def parse_string(s):
    """'"..."' 하나를 bytes 로."""
    s = s.strip()
    if len(s) < 2 or s[0] != '"' or s[-1] != '"':
        raise AsmError(f'문자열은 "..." 형식이어야 함: {s}')
    out = bytearray()
    i, end = 1, len(s) - 1
    while i < end:
        c = s[i]
        if c == '\\':
            v, i = read_escape(s, i)
            out.append(v)
        elif c == '"':
            raise AsmError('문자열 안의 " 는 \\" 로 써야 함')
        else:
            out += c.encode('utf-8')
            i += 1
    return bytes(out)


# --------------------------------------------------------------------------
# 식 계산기  (숫자, 문자 상수, 심볼, + - * / % << >> & | ^ ~, 괄호, %hi() %lo())
#   우선순위는 C 언어와 같다.
# --------------------------------------------------------------------------
def parse_int_literal(txt):
    t = txt.lower().replace('_', '')
    try:
        if t.startswith('0x'):
            return int(t[2:], 16)
        if t.startswith('0b'):
            return int(t[2:], 2)
        if t.startswith('0o'):
            return int(t[2:], 8)
        if len(t) > 1 and t[0] == '0':     # GNU as 와 같이 0 으로 시작하면 8진수
            return int(t[1:], 8)
        return int(t, 10)
    except ValueError:
        raise AsmError(f"잘못된 숫자 '{txt}'") from None


def tokenize(expr):
    toks, i, n = [], 0, len(expr)
    while i < n:
        c = expr[i]
        if c.isspace():
            i += 1
        elif c.isdigit():
            j = i
            while j < n and (expr[j].isalnum() or expr[j] == '_'):
                j += 1
            toks.append(('num', parse_int_literal(expr[i:j])))
            i = j
        elif c == "'":
            v, i = read_char_literal(expr, i)
            toks.append(('num', v))
        elif c.isalpha() or c in '_.$':
            j = i
            while j < n and (expr[j].isalnum() or expr[j] in '_.$'):
                j += 1
            toks.append(('id', expr[i:j]))
            i = j
        elif c == '%' and expr[i + 1:i + 3].lower() in ('hi', 'lo') and \
                expr[i + 3:].lstrip().startswith('('):
            toks.append(('func', expr[i + 1:i + 3].lower()))
            i += 3
        elif expr[i:i + 2] in ('<<', '>>'):
            toks.append(('op', expr[i:i + 2]))
            i += 2
        elif c in '+-*/%&|^~()':
            toks.append(('op', c))
            i += 1
        else:
            raise AsmError(f"식에 쓸 수 없는 문자 '{c}': {expr}")
    return toks


def hi20(v):
    return ((v + 0x800) >> 12) & 0xFFFFF


def lo12(v):
    v = to_signed32(v)
    return v - (((v + 0x800) >> 12) << 12)


def to_signed32(v):
    v &= 0xFFFFFFFF
    return v - (1 << 32) if v & 0x80000000 else v


class ExprParser:
    BINARY = [('|',), ('^',), ('&',), ('<<', '>>'), ('+', '-'), ('*', '/', '%')]

    def __init__(self, text, resolve):
        self.text = text
        self.toks = tokenize(text)
        self.pos = 0
        self.resolve = resolve

    def peek(self):
        return self.toks[self.pos] if self.pos < len(self.toks) else (None, None)

    def take(self):
        t = self.peek()
        self.pos += 1
        return t

    def parse(self):
        if not self.toks:
            raise AsmError("값(식)이 비어 있음")
        v = self.binary(0)
        if self.pos != len(self.toks):
            raise AsmError(f"식을 해석할 수 없음: {self.text}")
        return v

    def binary(self, level):
        if level == len(self.BINARY):
            return self.unary()
        v = self.binary(level + 1)
        while True:
            kind, op = self.peek()
            if kind != 'op' or op not in self.BINARY[level]:
                return v
            self.take()
            r = self.binary(level + 1)
            if op == '|':
                v |= r
            elif op == '^':
                v ^= r
            elif op == '&':
                v &= r
            elif op == '<<':
                v <<= r
            elif op == '>>':
                v >>= r
            elif op == '+':
                v += r
            elif op == '-':
                v -= r
            elif op == '*':
                v *= r
            else:
                if r == 0:
                    raise AsmError(f"0 으로 나눔: {self.text}")
                q = abs(v) // abs(r)                # C 와 같이 0 방향 절사
                q = q if (v >= 0) == (r >= 0) else -q
                v = q if op == '/' else v - q * r

    def unary(self):
        kind, op = self.peek()
        if kind == 'op' and op in '-+~':
            self.take()
            v = self.unary()
            return -v if op == '-' else (~v if op == '~' else v)
        return self.primary()

    def primary(self):
        kind, val = self.take()
        if kind == 'num':
            return val
        if kind == 'id':
            return self.resolve(val)
        if kind == 'func':
            k2, v2 = self.take()
            if (k2, v2) != ('op', '('):
                raise AsmError(f"%{val} 뒤에 '(' 필요")
            v = self.binary(0)
            if self.take() != ('op', ')'):
                raise AsmError("')' 가 빠짐")
            return hi20(v) if val == 'hi' else lo12(v)
        if (kind, val) == ('op', '('):
            v = self.binary(0)
            if self.take() != ('op', ')'):
                raise AsmError(f"')' 가 빠짐: {self.text}")
            return v
        raise AsmError(f"식을 해석할 수 없음: {self.text}")


# --------------------------------------------------------------------------
# 소스 줄 해석
# --------------------------------------------------------------------------
def strip_comment(line):
    """# 부터 줄 끝까지 제거. 문자열/문자 상수 안의 # 는 무시."""
    i, n = 0, len(line)
    while i < n:
        c = line[i]
        if c == '"':
            i += 1
            while i < n and line[i] != '"':
                i += 2 if line[i] == '\\' else 1
            i += 1
        elif c == "'":
            i += 1
            if i < n and line[i] == '\\':
                i += 1
            i += 2                                   # 글자 + 닫는 '
        elif c == '#':
            return line[:i]
        else:
            i += 1
    return line


def split_operands(s):
    """최상위 쉼표로 나눈다 (괄호, 문자열, 문자 상수 안의 쉼표는 무시)."""
    out, depth, cur, i, n = [], 0, '', 0, len(s)
    while i < n:
        c = s[i]
        if c == '"':
            j = i + 1
            while j < n and s[j] != '"':
                j += 2 if s[j] == '\\' else 1
            cur += s[i:j + 1]
            i = j + 1
            continue
        if c == "'":
            j = i + 1
            if j < n and s[j] == '\\':
                j += 1
            cur += s[i:j + 2]
            i = j + 2
            continue
        if c == '(':
            depth += 1
        elif c == ')':
            depth -= 1
        if c == ',' and depth == 0:
            out.append(cur.strip())
            cur = ''
        else:
            cur += c
        i += 1
    if cur.strip() or out:
        out.append(cur.strip())
    return out


def is_ident_start(c):
    return c.isalpha() or c in '_.$'


def is_ident_char(c):
    return c.isalnum() or c in '_.$'


class Stmt:
    def __init__(self, lineno, raw):
        self.lineno = lineno
        self.raw = raw.rstrip('\n')
        self.labels = []
        self.op = None
        self.args = []
        self.section = None
        self.offset = 0
        self.size = 0
        self.li_long = False
        self.cache = None          # .ascii/.asciz 바이트 등


def parse_line(lineno, raw):
    st = Stmt(lineno, raw)
    body = strip_comment(raw).strip()
    # 라벨들 (한 줄에 여러 개 가능: a: b: insn)
    while body:
        if body[0].isdigit():
            j = 0
            while j < len(body) and is_ident_char(body[j]):
                j += 1
            if body[j:].lstrip().startswith(':'):
                raise AsmError(f"라벨 '{body[:j]}' 는 숫자로 시작할 수 없음 (지역 라벨 1: 1b 1f 미지원)")
            break
        if not is_ident_start(body[0]):
            break
        j = 0
        while j < len(body) and is_ident_char(body[j]):
            j += 1
        rest = body[j:].lstrip()
        if rest.startswith(':'):
            st.labels.append(body[:j])
            body = rest[1:].strip()
        else:
            break
    if body:
        parts = body.split(None, 1)
        st.op = parts[0].lower()
        st.args = split_operands(parts[1]) if len(parts) > 1 else []
    return st


# --------------------------------------------------------------------------
# 심볼
# --------------------------------------------------------------------------
class Symbol:
    def __init__(self, name, kind, lineno=0, section=None, offset=0, value=None):
        self.name, self.kind, self.lineno = name, kind, lineno   # kind: label / equ / builtin
        self.section, self.offset, self.value = section, offset, value
        self.globl = False


def reg_name(r):
    return ABI_NAMES[r]


CSR_BY_NUM = {v: k for k, v in list(CSR_NAMES.items())[::-1]}


def csr_name(n):
    return CSR_BY_NUM.get(n, f"0x{n:x}")


# --------------------------------------------------------------------------
# 어셈블러
# --------------------------------------------------------------------------
class Assembler:
    def __init__(self, source, filename='prog.s'):
        self.filename = filename
        self.lines = source.splitlines()
        self.errors = []
        self.warnings = []
        self._seen = set()
        self.symbols = {}
        self.stmts = []
        self.globl_req = []          # (이름, 줄 번호)
        self.base = {}
        self.size = {}
        self.out = {'text': bytearray(), 'data': bytearray()}
        self.listing = {'text': [], 'data': [], 'bss': []}
        self.pass2 = False

    # ---- 진단 -----------------------------------------------------------
    def error(self, lineno, msg):
        key = (lineno, msg)
        if key not in self._seen:
            self._seen.add(key)
            self.errors.append((lineno, msg))

    def warn(self, lineno, msg):
        self.warnings.append((lineno, msg))

    def format_diag(self, kind, lineno, msg):
        src = self.lines[lineno - 1].strip() if 0 < lineno <= len(self.lines) else ''
        s = f"{self.filename}:{lineno}: {kind}: {msg}"
        return s + (f"\n    {lineno:4d} | {src}" if src else '')

    # ---- 심볼 값 --------------------------------------------------------
    def define(self, sym):
        old = self.symbols.get(sym.name)
        if old is not None:
            where = '미리 정의된 심볼' if old.kind == 'builtin' else f'{old.lineno}번 줄에서 이미 정의됨'
            raise AsmError(f"중복 정의된 심볼 '{sym.name}' ({where})")
        self.symbols[sym.name] = sym

    def resolve(self, name):
        sym = self.symbols.get(name)
        if sym is None:
            if not self.pass2 and name in self.label_names:
                raise NotYet(name)
            raise Undefined(name)
        if sym.value is None:
            if self.pass2:
                raise Undefined(name)
            raise NotYet(name)
        return sym.value

    def eval(self, text):
        if text.strip().lower() in REGS:
            raise AsmError(f"값(즉시값) 자리에 레지스터 '{text.strip()}' 를 쓸 수 없음")
        return ExprParser(text, self.resolve).parse()

    # ---- 피연산자 -------------------------------------------------------
    @staticmethod
    def reg(text):
        r = REGS.get(text.strip().lower())
        if r is None:
            raise AsmError(f"잘못된 레지스터 '{text.strip()}'")
        return r

    def mem(self, text):
        """imm(rs1) 또는 (rs1). imm 생략 시 0."""
        t = text.strip()
        if not t.endswith(')') or '(' not in t:
            raise AsmError(f"메모리 피연산자는 imm(rs1) 형식이어야 함: '{t}'")
        k = t.rfind('(')
        rs1 = self.reg(t[k + 1:-1])
        imm_txt = t[:k].strip()
        imm = self.eval(imm_txt) if imm_txt else 0
        return imm, rs1

    def csr(self, text):
        t = text.strip().lower()
        if t in CSR_NAMES:
            return CSR_NAMES[t]
        v = self.eval(text)
        if not 0 <= v <= 0xFFF:
            raise AsmError(f"CSR 번호는 0~0xFFF: {text.strip()}")
        return v

    # ---- 인코딩 ---------------------------------------------------------
    @staticmethod
    def check_signed(v, bits, what):
        lo, hi = -(1 << (bits - 1)), (1 << (bits - 1)) - 1
        if not lo <= v <= hi:
            raise AsmError(f"{what} {v} 이(가) 범위({lo} ~ {hi})를 벗어남")

    def enc_r(self, f7, rs2, rs1, f3, rd, op=OP_R):
        return (f7 << 25) | (rs2 << 20) | (rs1 << 15) | (f3 << 12) | (rd << 7) | op

    def enc_i(self, imm, rs1, f3, rd, op):
        self.check_signed(imm, 12, '12비트 즉시값')
        return ((imm & 0xFFF) << 20) | (rs1 << 15) | (f3 << 12) | (rd << 7) | op

    def enc_s(self, imm, rs2, rs1, f3):
        self.check_signed(imm, 12, '12비트 오프셋')
        imm &= 0xFFF
        return ((imm >> 5) << 25) | (rs2 << 20) | (rs1 << 15) | (f3 << 12) | ((imm & 0x1F) << 7) | OP_STORE

    def enc_b(self, off, rs2, rs1, f3):
        if off & 1:
            raise AsmError(f"분기 오프셋 {off} 이(가) 홀수")
        if not -4096 <= off <= 4094:
            raise AsmError(f"분기 거리 {off} 이(가) 범위(-4096 ~ +4094, ±4 KiB)를 벗어남")
        o = off & 0x1FFF
        return (((o >> 12) & 1) << 31) | (((o >> 5) & 0x3F) << 25) | (rs2 << 20) | (rs1 << 15) | \
               (f3 << 12) | (((o >> 1) & 0xF) << 8) | (((o >> 11) & 1) << 7) | OP_BRANCH

    def enc_u(self, imm20, rd, op):
        if not -0x80000 <= imm20 <= 0xFFFFF:
            raise AsmError(f"20비트 상위 즉시값 {imm20} 이(가) 범위(0 ~ 0xFFFFF)를 벗어남")
        return ((imm20 & 0xFFFFF) << 12) | (rd << 7) | op

    def enc_j(self, off, rd):
        if off & 1:
            raise AsmError(f"점프 오프셋 {off} 이(가) 홀수")
        if not -(1 << 20) <= off <= (1 << 20) - 2:
            raise AsmError(f"jal 거리 {off} 이(가) 범위(±1 MiB)를 벗어남")
        o = off & 0x1FFFFF
        return (((o >> 20) & 1) << 31) | (((o >> 1) & 0x3FF) << 21) | (((o >> 11) & 1) << 20) | \
               (((o >> 12) & 0xFF) << 12) | (rd << 7) | OP_JAL

    # ---- Pass 1: 크기 ---------------------------------------------------
    def li_needs_two(self, st):
        """li 의 크기를 Pass 1 에서 결정. 라벨이 들어간 값은 항상 2 명령."""
        if len(st.args) != 2:
            return False
        try:
            v = self.eval(st.args[1])
        except NotYet:
            return True
        except AsmError:
            return False             # Pass 2 에서 오류를 낸다
        return not -2048 <= v <= 2047

    def instr_size(self, st):
        op = st.op
        if op == 'li':
            st.li_long = self.li_needs_two(st)
            return 8 if st.li_long else 4
        if op == 'la':
            return 8
        if op in REAL_OPS or op in PSEUDO_OPS:
            return 4
        if op.startswith('.'):
            raise AsmError(f"지원하지 않는 지시어 '{op}'")
        raise AsmError(f"알 수 없는(지원하지 않는) 명령 '{op}'")

    def eval_pass1(self, text, what):
        try:
            return self.eval(text)
        except NotYet as e:
            raise AsmError(f"{what} 의 값은 상수(숫자, .equ)여야 함: '{e.name}'") from None

    def directive_size(self, st, sec, lc):
        op, args = st.op, st.args
        if op in ('.globl', '.global'):
            if not args:
                raise AsmError(f"{op} 뒤에 심볼 이름이 필요함")
            for a in args:
                self.globl_req.append((a.strip(), st.lineno))
            return 0
        if op == '.equ':
            return 0                                    # Pass 0 에서 처리
        if op == '.align':
            if len(args) != 1:
                raise AsmError(".align 은 피연산자 1개 (.align k → 2^k 경계)")
            k = self.eval_pass1(args[0], '.align')
            if not 0 <= k <= 12:
                raise AsmError(f".align {k}: k 는 0 ~ 12")
            a = 1 << k
            if a > 16 and sec != 'text':
                self.warn(st.lineno, f".align {k}: .data/.bss 영역 시작은 16바이트 정렬만 보장됨")
            st.cache = (a - lc % a) % a
            return st.cache
        if op == '.space':
            if not 1 <= len(args) <= 2:
                raise AsmError(".space n[, fill]")
            n = self.eval_pass1(args[0], '.space 크기')
            if n < 0:
                raise AsmError(f".space 크기 {n} 이(가) 음수")
            return n
        if sec == 'bss':
            raise AsmError(f".bss 영역에는 값을 넣는 지시어 '{op}' 를 쓸 수 없음 (.space/.align 만 가능)")
        if not args:
            raise AsmError(f"{op} 뒤에 값이 필요함")
        if op == '.byte':
            return len(args)
        if op == '.half':
            if lc % 2:
                self.warn(st.lineno, f".half 가 2의 배수가 아닌 주소에 놓임 (.align 1 필요)")
            return 2 * len(args)
        if op == '.word':
            if lc % 4:
                self.warn(st.lineno, f".word 가 4의 배수가 아닌 주소에 놓임 (.align 2 필요)")
            return 4 * len(args)
        if op in ('.ascii', '.asciz'):
            data = b''.join(parse_string(a) + (b'\0' if op == '.asciz' else b'') for a in args)
            st.cache = data
            return len(data)
        raise AsmError(f"지원하지 않는 지시어 '{op}'")

    # ---- 전체 진행 ------------------------------------------------------
    def assemble(self):
        # Pass 0: 줄 해석, 라벨 이름 수집, .equ 계산
        for n, raw in enumerate(self.lines, 1):
            try:
                self.stmts.append(parse_line(n, raw))
            except AsmError as e:
                self.error(n, str(e))
        self.label_names = {l for st in self.stmts for l in st.labels}

        for name, val in (('TEXT_START', TEXT_START), ('_stack_top', STACK_TOP),
                          ('_data_start', None), ('_bss_start', None), ('_bss_end', None)):
            self.symbols[name] = Symbol(name, 'builtin', value=val)
        self.do_equs()

        # Pass 1: 주소 배정
        sec = 'text'
        lc = {'text': 0, 'data': 0, 'bss': 0}
        for st in self.stmts:
            for lab in st.labels:
                try:
                    self.define(Symbol(lab, 'label', st.lineno, sec, lc[sec]))
                except AsmError as e:
                    self.error(st.lineno, str(e))
            st.section, st.offset = sec, lc[sec]
            if st.op is None:
                continue
            if st.op in ('.text', '.data', '.bss'):
                if st.args:
                    self.error(st.lineno, f"{st.op} 는 피연산자가 없음")
                sec = st.op[1:]
                st.section, st.offset = sec, lc[sec]
                continue
            try:
                if st.op in DIRECTIVES or st.op in UNSUPPORTED_DIRECTIVES or \
                        (st.op.startswith('.') and st.op not in REAL_OPS):
                    if st.op not in DIRECTIVES:
                        raise AsmError(f"지원하지 않는 지시어 '{st.op}'")
                    st.size = self.directive_size(st, sec, lc[sec])
                else:
                    if sec == 'bss':
                        raise AsmError(f".bss 영역에는 명령어를 둘 수 없음 ('{st.op}')")
                    if lc[sec] % 4:
                        raise AsmError(f"명령어 주소 0x{lc[sec]:X} 가 4의 배수가 아님 (.align 2 필요)")
                    st.size = self.instr_size(st)
            except AsmError as e:
                self.error(st.lineno, str(e))
                st.size = 0
                st.op = None if st.op.startswith('.') else st.op
                st.bad = True
            lc[sec] += st.size

        # 영역 배치 (16바이트 정렬, 연속)
        align16 = lambda x: (x + 15) & ~15
        self.size = dict(lc)
        self.base['text'] = TEXT_START
        self.base['data'] = align16(TEXT_START + lc['text'])
        self.base['bss'] = align16(self.base['data'] + lc['data'])
        self.symbols['_data_start'].value = self.base['data']
        self.symbols['_bss_start'].value = self.base['bss']
        self.symbols['_bss_end'].value = self.base['bss'] + lc['bss']
        for sym in self.symbols.values():
            if sym.kind == 'label':
                sym.value = self.base[sym.section] + sym.offset
        for name, ln in self.globl_req:
            if name in self.symbols:
                self.symbols[name].globl = True
            else:
                self.warn(ln, f".globl '{name}' — 정의되지 않은 심볼")

        # Pass 2: 인코딩
        self.pass2 = True
        self.out['text'] = bytearray(lc['text'])
        self.out['data'] = bytearray(lc['data'])
        for st in self.stmts:
            if st.op is None or getattr(st, 'bad', False):
                if st.labels or st.op is None:
                    self.list_label_only(st)
                continue
            if st.op in ('.text', '.data', '.bss', '.equ', '.globl', '.global'):
                self.listing[st.section].append((self.base[st.section] + st.offset, None, None, st.raw))
                continue
            pc = self.base[st.section] + st.offset
            try:
                if st.op.startswith('.'):
                    self.emit_directive(st, pc)
                else:
                    words = self.encode(st, pc)
                    if 4 * len(words) != st.size:          # 안전 검사
                        raise AsmError(f"내부 오류: 크기 불일치 ({4 * len(words)} != {st.size})")
                    buf = self.out[st.section]
                    for k, (w, txt) in enumerate(words):
                        buf[st.offset + 4 * k: st.offset + 4 * k + 4] = (w & 0xFFFFFFFF).to_bytes(4, 'little')
                        self.listing['text' if st.section == 'text' else st.section].append(
                            (pc + 4 * k, ('ins', w, txt), None, st.raw if k == 0 else ''))
            except AsmError as e:
                self.error(st.lineno, str(e))
        self.errors.sort()
        return not self.errors

    def list_label_only(self, st):
        sec = st.section or 'text'
        if st.raw.strip():
            self.listing[sec].append((self.base[sec] + st.offset, None, None, st.raw))

    def do_equs(self):
        pending = []
        for st in self.stmts:
            if st.op != '.equ':
                continue
            if len(st.args) != 2:
                self.error(st.lineno, ".equ NAME, value 형식이어야 함")
                st.op = None
                continue
            name = st.args[0].strip()
            if not name or not is_ident_start(name[0]) or not all(map(is_ident_char, name)):
                self.error(st.lineno, f".equ 이름 '{name}' 이(가) 올바르지 않음")
                continue
            try:
                self.define(Symbol(name, 'equ', st.lineno))
            except AsmError as e:
                self.error(st.lineno, str(e))
                continue
            pending.append((st, name))
        # 앞에서 아직 정의되지 않은 .equ 를 참조할 수 있으므로 반복해서 푼다
        while pending:
            progress, rest = False, []
            for st, name in pending:
                try:
                    self.symbols[name].value = self.eval(st.args[1])
                    progress = True
                except NotYet as e:
                    sym = self.symbols.get(e.name)
                    if sym is not None and sym.kind == 'equ':
                        rest.append((st, name))
                    else:
                        self.error(st.lineno, f".equ 값에는 라벨 주소를 쓸 수 없음 ('{e.name}')")
                        self.symbols[name].value = 0
                except AsmError as e:
                    self.error(st.lineno, str(e))
                    self.symbols[name].value = 0
            if not progress:
                for st, name in rest:
                    self.error(st.lineno, f".equ '{name}' 이(가) 순환 참조됨")
                    self.symbols[name].value = 0
                break
            pending = rest

    # ---- 지시어 출력 (Pass 2) -------------------------------------------
    def emit_directive(self, st, pc):
        op, sec = st.op, st.section
        lst = self.listing[sec]
        if sec == 'bss':
            lst.append((pc, ('bss', st.size), None, st.raw))
            return
        data = bytearray()
        if op == '.align':
            data = bytes(st.size)
        elif op == '.space':
            fill = 0
            if len(st.args) == 2:
                fill = self.eval(st.args[1])
                if not -128 <= fill <= 255:
                    raise AsmError(f".space 채움 값 {fill} 이(가) 1바이트 범위를 벗어남")
            data = bytes([fill & 0xFF]) * st.size
        elif op in ('.ascii', '.asciz'):
            data = st.cache
        else:
            width, lo, hi = {'.byte': (1, -128, 255), '.half': (2, -32768, 65535),
                             '.word': (4, -(1 << 31), (1 << 32) - 1)}[op]
            for a in st.args:
                v = self.eval(a)
                if not lo <= v <= hi:
                    raise AsmError(f"{op} 값 {v} 이(가) 범위({lo} ~ {hi})를 벗어남")
                data += (v & ((1 << (8 * width)) - 1)).to_bytes(width, 'little')
        self.out[sec][st.offset:st.offset + len(data)] = data
        lst.append((pc, ('data', bytes(data), op), None, st.raw))

    # ---- 명령 인코딩 (Pass 2) -------------------------------------------
    def encode(self, st, pc):
        op, a = st.op, st.args

        def need(*counts):
            if len(a) not in counts:
                want = ' 또는 '.join(map(str, counts))
                raise AsmError(f"'{op}' 의 피연산자 개수가 잘못됨 ({want}개 필요, {len(a)}개 받음)")

        R, E = self.reg, self.eval
        out = []

        def I(name, rd, rs1, imm):
            f3 = I_ALU[name]
            out.append((self.enc_i(imm, rs1, f3, rd, OP_IMM), f"{name} {reg_name(rd)}, {reg_name(rs1)}, {imm}"))

        def RR(name, rd, rs1, rs2):
            f7, f3 = R_OPS[name]
            out.append((self.enc_r(f7, rs2, rs1, f3, rd), f"{name} {reg_name(rd)}, {reg_name(rs1)}, {reg_name(rs2)}"))

        def BR(name, rs1, rs2, target, at):
            off = target - at
            out.append((self.enc_b(off, rs2, rs1, BRANCHES[name]),
                        f"{name} {reg_name(rs1)}, {reg_name(rs2)}, 0x{target & 0xFFFFFFFF:x}"))

        def JAL(rd, target, at):
            out.append((self.enc_j(target - at, rd), f"jal {reg_name(rd)}, 0x{target & 0xFFFFFFFF:x}"))

        def JALR(rd, rs1, imm):
            out.append((self.enc_i(imm, rs1, 0, rd, OP_JALR), f"jalr {reg_name(rd)}, {imm}({reg_name(rs1)})"))

        def U(name, rd, imm20):
            out.append((self.enc_u(imm20, rd, OP_LUI if name == 'lui' else OP_AUIPC),
                        f"{name} {reg_name(rd)}, 0x{imm20 & 0xFFFFF:x}"))

        def CSRR(name, rd, csr, rs1):
            w = (csr << 20) | (rs1 << 15) | (CSR_REG[name] << 12) | (rd << 7) | OP_SYSTEM
            out.append((w, f"{name} {reg_name(rd)}, {csr_name(csr)}, {reg_name(rs1)}"))

        def CSRI(name, rd, csr, uimm):
            if not 0 <= uimm <= 31:
                raise AsmError(f"CSR 즉시값 {uimm} 이(가) 범위(0 ~ 31)를 벗어남")
            w = (csr << 20) | (uimm << 15) | (CSR_IMM[name] << 12) | (rd << 7) | OP_SYSTEM
            out.append((w, f"{name} {reg_name(rd)}, {csr_name(csr)}, {uimm}"))

        # ---------------- 실제 명령 ----------------
        if op in R_OPS:
            need(3)
            RR(op, R(a[0]), R(a[1]), R(a[2]))
        elif op in I_ALU:
            need(3)
            I(op, R(a[0]), R(a[1]), E(a[2]))
        elif op in I_SHIFT:
            need(3)
            rd, rs1, sh = R(a[0]), R(a[1]), E(a[2])
            if not 0 <= sh <= 31:
                raise AsmError(f"shamt {sh} 이(가) 범위(0 ~ 31)를 벗어남")
            f7, f3 = I_SHIFT[op]
            out.append(((f7 << 25) | (sh << 20) | (rs1 << 15) | (f3 << 12) | (rd << 7) | OP_IMM,
                        f"{op} {reg_name(rd)}, {reg_name(rs1)}, {sh}"))
        elif op in LOADS:
            need(2)
            rd = R(a[0])
            imm, rs1 = self.mem(a[1])
            out.append((self.enc_i(imm, rs1, LOADS[op], rd, OP_LOAD), f"{op} {reg_name(rd)}, {imm}({reg_name(rs1)})"))
        elif op in STORES:
            need(2)
            rs2 = R(a[0])
            imm, rs1 = self.mem(a[1])
            out.append((self.enc_s(imm, rs2, rs1, STORES[op]), f"{op} {reg_name(rs2)}, {imm}({reg_name(rs1)})"))
        elif op in BRANCHES:
            need(3)
            BR(op, R(a[0]), R(a[1]), E(a[2]), pc)
        elif op == 'jal':
            need(1, 2)
            if len(a) == 1:
                JAL(1, E(a[0]), pc)                 # jal label  ==  jal ra, label
            else:
                JAL(R(a[0]), E(a[1]), pc)
        elif op == 'jalr':
            need(1, 2, 3)
            if len(a) == 1:                          # jalr rs  /  jalr imm(rs)
                if a[0].strip().endswith(')'):
                    imm, rs1 = self.mem(a[0])
                else:
                    imm, rs1 = 0, R(a[0])
                JALR(1, rs1, imm)
            elif len(a) == 2:                        # jalr rd, imm(rs1)  /  jalr rd, rs1
                if a[1].strip().endswith(')'):
                    imm, rs1 = self.mem(a[1])
                else:
                    imm, rs1 = 0, R(a[1])
                JALR(R(a[0]), rs1, imm)
            else:                                    # jalr rd, rs1, imm
                JALR(R(a[0]), R(a[1]), E(a[2]))
        elif op in ('lui', 'auipc'):
            need(2)
            U(op, R(a[0]), E(a[1]))
        elif op in FIXED:
            if op == 'fence' and len(a) == 2 and [x.strip().lower() for x in a] == ['iorw', 'iorw']:
                pass                                 # fence iorw, iorw 는 같은 인코딩
            else:
                need(0)
            out.append((FIXED[op], op))
        elif op in CSR_REG:
            need(3)
            CSRR(op, R(a[0]), self.csr(a[1]), R(a[2]))
        elif op in CSR_IMM:
            need(3)
            CSRI(op, R(a[0]), self.csr(a[1]), E(a[2]))

        # ---------------- 가상 명령 ----------------
        elif op == 'nop':
            need(0)
            I('addi', 0, 0, 0)
        elif op == 'li':
            need(2)
            rd, v = R(a[0]), E(a[1])
            if not -(1 << 31) <= v <= (1 << 32) - 1:
                raise AsmError(f"li 값 {v} 이(가) 32비트 범위를 벗어남")
            v = to_signed32(v)
            if st.li_long:
                U('lui', rd, hi20(v))
                I('addi', rd, rd, lo12(v))
            else:
                I('addi', rd, 0, v)
        elif op == 'la':
            need(2)
            rd, target = R(a[0]), E(a[1])
            delta = to_signed32(target - pc)
            U('auipc', rd, hi20(delta))
            I('addi', rd, rd, lo12(delta))
        elif op == 'mv':
            need(2)
            I('addi', R(a[0]), R(a[1]), 0)
        elif op == 'not':
            need(2)
            I('xori', R(a[0]), R(a[1]), -1)
        elif op == 'neg':
            need(2)
            RR('sub', R(a[0]), 0, R(a[1]))
        elif op == 'seqz':
            need(2)
            I('sltiu', R(a[0]), R(a[1]), 1)
        elif op == 'snez':
            need(2)
            RR('sltu', R(a[0]), 0, R(a[1]))
        elif op == 'sltz':
            need(2)
            RR('slt', R(a[0]), R(a[1]), 0)
        elif op == 'sgtz':
            need(2)
            RR('slt', R(a[0]), 0, R(a[1]))
        elif op == 'j':
            need(1)
            JAL(0, E(a[0]), pc)
        elif op == 'call':
            need(1)
            JAL(1, E(a[0]), pc)
        elif op == 'tail':
            need(1)
            JAL(0, E(a[0]), pc)
        elif op == 'jr':
            need(1)
            if a[0].strip().endswith(')'):
                imm, rs1 = self.mem(a[0])
            else:
                imm, rs1 = 0, R(a[0])
            JALR(0, rs1, imm)
        elif op == 'ret':
            need(0)
            JALR(0, 1, 0)
        elif op in ('beqz', 'bnez', 'blez', 'bgez', 'bltz', 'bgtz'):
            need(2)
            rs, t = R(a[0]), E(a[1])
            name, x, y = {'beqz': ('beq', rs, 0), 'bnez': ('bne', rs, 0), 'blez': ('bge', 0, rs),
                          'bgez': ('bge', rs, 0), 'bltz': ('blt', rs, 0), 'bgtz': ('blt', 0, rs)}[op]
            BR(name, x, y, t, pc)
        elif op in ('bgt', 'ble', 'bgtu', 'bleu'):
            need(3)
            name = {'bgt': 'blt', 'ble': 'bge', 'bgtu': 'bltu', 'bleu': 'bgeu'}[op]
            BR(name, R(a[1]), R(a[0]), E(a[2]), pc)     # 피연산자 순서를 바꾼다
        elif op == 'csrr':
            need(2)
            CSRR('csrrs', R(a[0]), self.csr(a[1]), 0)
        elif op in ('csrw', 'csrs', 'csrc'):
            need(2)
            CSRR({'csrw': 'csrrw', 'csrs': 'csrrs', 'csrc': 'csrrc'}[op], 0, self.csr(a[0]), R(a[1]))
        elif op in ('csrwi', 'csrsi', 'csrci'):
            need(2)
            CSRI({'csrwi': 'csrrwi', 'csrsi': 'csrrsi', 'csrci': 'csrrci'}[op], 0, self.csr(a[0]), E(a[1]))
        else:
            raise AsmError(f"알 수 없는(지원하지 않는) 명령 '{op}'")
        return out

    # ---- 출력 -----------------------------------------------------------
    def image(self):
        """text ‖ 0 패딩 ‖ data"""
        img = bytearray(self.out['text'])
        if self.size['data']:
            img += bytes(self.base['data'] - TEXT_START - len(img))
            img += self.out['data']
        return bytes(img)

    def listing_text(self):
        L = []
        L.append(f"; rvasm listing — {self.filename}")
        L.append(f"; .text 0x{self.base['text']:08X} ({self.size['text']} B)   "
                 f".data 0x{self.base['data']:08X} ({self.size['data']} B)   "
                 f".bss 0x{self.base['bss']:08X} ({self.size['bss']} B)")
        L.append(f"; {'주소':<6}   {'기계어':<8}  {'실제 명령':<30} 원본 소스")
        L.append('')

        def src(raw):
            return raw.strip()

        for sec in ('text', 'data', 'bss'):
            if sec != 'text':
                if not self.listing[sec] and not self.size[sec]:
                    continue
                prev_end = self.base['text'] + self.size['text'] if sec == 'data' else \
                    self.base['data'] + self.size['data']
                pad = self.base[sec] - prev_end
                if pad:
                    L.append(f"{prev_end:08X}  {'':8}  {'(' + sec + ' 앞 0 패딩 ' + str(pad) + ' 바이트)':<30}")
                L.append('')
            for addr, item, _, raw in self.listing[sec]:
                if item is None:
                    L.append(f"{addr:08X}  {'':8}  {'':<30} {src(raw)}")
                elif item[0] == 'ins':
                    _, w, txt = item
                    L.append(f"{addr:08X}  {w & 0xFFFFFFFF:08X}  {txt:<30} {src(raw)}")
                elif item[0] == 'bss':
                    L.append(f"{addr:08X}  {'':8}  {'(bss ' + str(item[1]) + ' 바이트, 파일에 없음)':<30} {src(raw)}")
                else:
                    _, data, op = item
                    if not data:
                        L.append(f"{addr:08X}  {'':8}  {'':<30} {src(raw)}")
                        continue
                    chunks = [data[i:i + 4] for i in range(0, len(data), 4)]
                    shown = chunks if len(chunks) <= 8 else chunks[:4]
                    for k, c in enumerate(shown):
                        if op == '.word' and len(c) == 4:
                            hx = f"{int.from_bytes(c, 'little'):08X}"
                        else:
                            hx = ' '.join(f"{b:02X}" for b in c)
                        L.append(f"{addr + 4 * k:08X}  {hx:<40} {src(raw) if k == 0 else ''}".rstrip())
                    if len(shown) < len(chunks):
                        L.append(f"{'':8}  ... (모두 {len(data)} 바이트)")
        L.append('')
        L.append('SYMBOLS')
        L.append(f"  {'이름':<20} {'값':<10} 영역")
        kind_mark = {'text': 'T', 'data': 'D', 'bss': 'B'}
        syms = sorted(self.symbols.values(), key=lambda s: (s.kind == 'builtin', s.value or 0, s.name))
        for s in syms:
            if s.value is None:
                continue
            mark = kind_mark.get(s.section, '') if s.kind == 'label' else ('=' if s.kind == 'equ' else 'A')
            L.append(f"  {s.name:<20} {s.value & 0xFFFFFFFF:08X}   {mark}{' G' if s.globl else ''}")
        L.append('')
        L.append('; T/D/B = text/data/bss 라벨, = = .equ 상수, A = 미리 정의된 심볼, G = .globl')
        return '\n'.join(L) + '\n'


# --------------------------------------------------------------------------
def main(argv=None):
    ap = argparse.ArgumentParser(description='최소 기능 RV32IM + Zicsr 어셈블러 (출력: raw binary, 0x00010000 로드)')
    ap.add_argument('source', help='어셈블리 소스 (.s)')
    ap.add_argument('-o', '--output', help='출력 .bin 경로 (기본: 소스이름.bin)')
    ap.add_argument('-l', '--listing', help='리스팅 .lst 경로 (기본: 소스이름.lst)')
    ap.add_argument('--no-lst', action='store_true', help='리스팅을 만들지 않음')
    ap.add_argument('-q', '--quiet', action='store_true', help='요약 출력 생략')
    args = ap.parse_args(argv)

    stem = os.path.splitext(args.source)[0]
    out_bin = args.output or stem + '.bin'
    out_lst = args.listing or stem + '.lst'
    try:
        with open(args.source, encoding='utf-8') as f:
            src = f.read()
    except OSError as e:
        print(f"오류: 소스를 읽을 수 없음: {e}", file=sys.stderr)
        return 2

    asm = Assembler(src, os.path.basename(args.source))
    ok = asm.assemble()
    for ln, msg in asm.warnings:
        print(asm.format_diag('경고', ln, msg), file=sys.stderr)
    if not ok:
        for ln, msg in asm.errors:
            print(asm.format_diag('오류', ln, msg), file=sys.stderr)
        print(f"오류 {len(asm.errors)}개 — {out_bin} 을(를) 만들지 않음", file=sys.stderr)
        if os.path.exists(out_bin):
            os.remove(out_bin)                       # 오래된 .bin 이 남지 않게
        return 1

    img = asm.image()
    with open(out_bin, 'wb') as f:
        f.write(img)
    if not args.no_lst:
        with open(out_lst, 'w', encoding='utf-8') as f:
            f.write(asm.listing_text())
    if not args.quiet:
        print(f"{args.source}: text {asm.size['text']} B @0x{asm.base['text']:08X}, "
              f"data {asm.size['data']} B @0x{asm.base['data']:08X}, "
              f"bss {asm.size['bss']} B @0x{asm.base['bss']:08X}")
        print(f"  -> {out_bin} ({len(img)} 바이트)" + ('' if args.no_lst else f", {out_lst}"))
    return 0


if __name__ == '__main__':
    sys.exit(main())
