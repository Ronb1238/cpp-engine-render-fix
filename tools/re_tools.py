"""Small reverse-engineering helpers for SporeApp_unpacked.exe (x86, imagebase 0x400000).

Usage from Python (run with `python -P`):
    from re_tools import *
    X = Exe()                      # loads SporeApp_unpacked.exe next to this file (not included)
    X.find_str('mStarMapIconEffectID')   -> list of VAs
    X.xrefs(va)                    -> list of (VA, section) where the 4-byte VA appears
    X.dis(va, n)                   -> print n instructions
    X.func_start(va)               -> guess function start (scans back for int3/padding + prologue)
"""
import os, re, struct
import pefile, capstone

HERE = os.path.dirname(os.path.abspath(__file__))


class Exe:
    def __init__(self, path=os.path.join(HERE, 'SporeApp_unpacked.exe')):
        self.pe = pefile.PE(path, fast_load=True)
        self.base = self.pe.OPTIONAL_HEADER.ImageBase
        self.img = self.pe.get_memory_mapped_image()
        self.secs = [(s.Name.rstrip(b'\0').decode(), self.base + s.VirtualAddress,
                      max(s.Misc_VirtualSize, s.SizeOfRawData)) for s in self.pe.sections]
        self.md = capstone.Cs(capstone.CS_ARCH_X86, capstone.CS_MODE_32)
        self.md.detail = False
        t = self.sec('.text')
        self.text_lo, self.text_hi = t[1], t[1] + t[2]

    def sec(self, name):
        return [s for s in self.secs if s[0] == name][0]

    def sec_of(self, va):
        for n, lo, sz in self.secs:
            if lo <= va < lo + sz:
                return n
        return None

    def rd(self, va, n):
        o = va - self.base
        return self.img[o:o + n]

    def u32(self, va):
        return struct.unpack('<I', self.rd(va, 4))[0]

    def find_bytes(self, pat):
        return [m.start() + self.base for m in re.finditer(re.escape(pat), self.img)]

    def find_str(self, s, wide=False):
        enc = s.encode('utf-16le') if wide else s.encode('latin1')
        return self.find_bytes(enc + (b'\0\0' if wide else b'\0'))

    def xrefs(self, va):
        return [(x, self.sec_of(x)) for x in self.find_bytes(struct.pack('<I', va))]

    def insns(self, va, n=40):
        code = self.rd(va, n * 16)
        out = []
        for i in self.md.disasm(code, va):
            out.append(i)
            if len(out) >= n:
                break
        return out

    def dis(self, va, n=40):
        for i in self.insns(va, n):
            print(f'{i.address:08X}  {i.bytes.hex():<20} {i.mnemonic} {i.op_str}')

    def func_start(self, va, maxback=0x4000):
        """Walk back to an int3/nop padding boundary followed by a plausible prologue."""
        o = va - self.base
        lo = max(o - maxback, self.text_lo - self.base)
        i = o
        while i > lo:
            if self.img[i - 1] in (0xCC, 0x90, 0xC3) and self.img[i] not in (0xCC, 0x90):
                b = self.img[i:i + 3]
                if b[:1] in (b'\x55', b'\x53', b'\x56', b'\x57', b'\x51', b'\x83', b'\x81', b'\x8b', b'\x6a', b'\x64', b'\xa1', b'\xb8'):
                    if self.img[i - 1] in (0xCC, 0x90):
                        return i + self.base
            i -= 1
        return None

    def calls_to(self, target):
        """All E8 rel32 calls in .text to target."""
        out = []
        t = self.img[self.text_lo - self.base:self.text_hi - self.base]
        for m in re.finditer(b'\xe8', t):
            p = m.start()
            if p + 5 > len(t):
                break
            rel = struct.unpack_from('<i', t, p + 1)[0]
            src = self.text_lo + p
            if (src + 5 + rel) & 0xFFFFFFFF == target:
                out.append(src)
        return out

    def imm_refs(self, value):
        """Occurrences of a 32-bit value inside .text (e.g. pushes/movs/cmps of a constant)."""
        pat = struct.pack('<I', value)
        t = self.img[self.text_lo - self.base:self.text_hi - self.base]
        return [m.start() + self.text_lo for m in re.finditer(re.escape(pat), t)]

    def cstr(self, va, maxlen=200):
        d = self.rd(va, maxlen)
        return d.split(b'\0', 1)[0].decode('latin1')
