"""Dump disassembly of [lo, hi) to stdout. usage: python -P dump.py 0xLO 0xHI"""
import sys, os
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
from re_tools import Exe
import capstone
X = Exe()
lo, hi = int(sys.argv[1], 16), int(sys.argv[2], 16)
md = capstone.Cs(capstone.CS_ARCH_X86, capstone.CS_MODE_32); md.skipdata = True
for a, s, mn, op in md.disasm_lite(X.rd(lo, hi - lo), lo):
    print(f'{a:08X}  {X.rd(a, s).hex():<16} {mn} {op}')
