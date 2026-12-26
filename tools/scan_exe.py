"""Print a PE file's sections, .text entropy (encrypted or not) and RTTI class names.
usage: python scan_exe.py <exe> [regex]"""
import sys, struct, math, re, collections
p = sys.argv[1]
b = open(p, 'rb').read()
pe = struct.unpack_from('<I', b, 0x3c)[0]
n = struct.unpack_from('<H', b, pe + 6)[0]
opt = struct.unpack_from('<H', b, pe + 20)[0]
imagebase = struct.unpack_from('<I', b, pe + 24 + 28)[0]
s = pe + 24 + opt
secs = []
for i in range(n):
    o = s + 40 * i
    name = b[o:o+8].rstrip(b'\0').decode()
    vs, va, rs, ro = struct.unpack_from('<IIII', b, o + 8)
    secs.append((name, va, vs, ro, rs))
    print(f'{name:8} va={va:08X} vsize={vs:X} raw@{ro:X} rsize={rs:X}')
print(f'imagebase {imagebase:08X}')
def ent(d):
    c = collections.Counter(d); L = len(d)
    return -sum(v/L*math.log2(v/L) for v in c.values())
t = [x for x in secs if x[0] == '.text'][0]
for off in (0, 0x100000, 0x800000):
    d = b[t[3]+off:t[3]+off+65536]
    print(f'.text+{off:X} entropy {ent(d):.2f} first {d[:16].hex(" ")}')
pat = re.compile(rb'\.\?A[VU][A-Za-z0-9_@?$]{3,200}@@')
names = sorted(set(m.group().decode() for m in pat.finditer(b)))
print('RTTI classes:', len(names))
kw = re.compile(sys.argv[2] if len(sys.argv) > 2 else r'(?i)star|galax|empire|planet|space|cosmic|overlay|spaceui|terraform')
for nm in names:
    if kw.search(nm):
        print(nm)
