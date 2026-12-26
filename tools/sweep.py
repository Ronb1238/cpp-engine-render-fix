"""Linear-sweep disassembly of .text; print instructions whose operand text matches a regex.
usage: python -P sweep.py "<regex>" [out.txt]
"""
import sys, re, os
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
from re_tools import Exe
import capstone

X = Exe()
pat = re.compile(sys.argv[1])
out = open(sys.argv[2], 'w') if len(sys.argv) > 2 else sys.stdout
code = X.rd(X.text_lo, X.text_hi - X.text_lo)
md = capstone.Cs(capstone.CS_ARCH_X86, capstone.CS_MODE_32)
md.skipdata = True
n = 0
for addr, size, mn, ops in md.disasm_lite(code, X.text_lo):
    s = f'{mn} {ops}'
    if pat.search(s):
        out.write(f'{addr:08X}  {s}\n'); n += 1
print('matches', n, file=sys.stderr)
