"""Find where galaxy-related name hashes appear: in effdirs (PatchData) and in the exe's code.
usage: python -P hash_hunt.py <reg_file.txt> [regex]
"""
import sys, re, struct, os
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from spore_tools import fnv, read_index, resource_bytes, _load, FILE_NAMES
from re_tools import Exe

pat = re.compile(sys.argv[2] if len(sys.argv) > 2 else
                 r'(?i)^(galax|galactic|starmap|empire(lines|filter|flag|icon|ring|border)|territor|distress|spaceui|space_ui|starfield|ownedstar|playerstar|spg_)')
_load(sys.argv[1], FILE_NAMES)
names = sorted({v for v in FILE_NAMES.values() if pat.search(v)})
data = open(os.path.join(os.environ.get('SPORE_DATA', os.path.join(HERE, '..', '..', 'Data')), 'PatchData.package'), 'rb').read()
effdirs = [(e, resource_bytes(data, e)) for e in read_index(data)
           if e['type'] == 0xEA5118B0 and e['group'] == 0x40450202]
X = Exe()
for n in names:
    h = [k for k, v in FILE_NAMES.items() if v == n][0]
    hb = struct.pack('<I', h)
    eff = [f"{e['inst']:08x}x{b.count(hb)}" for e, b in effdirs if hb in b]
    code = X.imm_refs(h)
    if eff or code:
        print(f'{n:45} {h:08X} eff={eff} code={[hex(c) for c in code[:8]]}{"..." if len(code) > 8 else ""}')
