"""
spore_tools.py - small, dependency-free helpers for Spore data files.

  * DBPF (.package / .spo) reader + writer (Spore DBPF 3.0, index version 3)
  * RefPack/QFS decompressor (Spore's compression)
  * Binary .prop (type 0x00B1B104) decoder + in-place value patcher
  * In-place patcher for an existing package (appends new data + new index)

Property-name hashes: Spore uses FNV-1 32-bit on the lower-cased name, but some
names have hand-assigned IDs. Clone SporeModder FX for the registries:
    git clone --depth 1 https://github.com/emd4600/SporeModder-FX smfx
and pass smfx/reg_property.txt / smfx/reg_file.txt to load_names().

Usage examples (python 3.9+):
    from spore_tools import *
    load_names('smfx/reg_property.txt', 'smfx/reg_file.txt')
    for e, raw in read_resources('PatchData.package'):
        if e['type'] == PROP and (e['group'], e['inst']) == (0, 0x08ea246b):
            for name, ty, val in parse_prop(raw): print(name, val)   # AppProperties

    patch_package_props('PatchData.package.original', 'PatchData.package', {
        (0x02ae0c7e, 0x521d0174): {'galaxyMaxRadius': 3000.0},     # SpaceCamera
    })
"""
import struct

PROP = 0x00B1B104

# ---------------------------------------------------------------- hashing / names
def fnv(s):
    h = 0x811C9DC5
    for c in s.lower().encode('latin1', 'ignore'):
        h = (h * 0x1000193) & 0xFFFFFFFF
        h ^= c
    return h

PROP_NAMES, FILE_NAMES = {}, {}

def _load(path, table):
    for line in open(path, encoding='utf8', errors='ignore'):
        parts = line.rstrip('\n').split('\t')
        if not parts[0]:
            continue
        if len(parts) >= 2:
            try:
                table[int(parts[1], 16)] = parts[0]
                continue
            except ValueError:
                pass
        table.setdefault(fnv(parts[0]), parts[0])

def load_names(reg_property=None, reg_file=None):
    if reg_property: _load(reg_property, PROP_NAMES)
    if reg_file: _load(reg_file, FILE_NAMES)

def prop_id(name):
    for k, v in PROP_NAMES.items():
        if v == name:
            return k
    return fnv(name)

# ---------------------------------------------------------------- DBPF
def read_index(data):
    """Return list of entry dicts. Spore DBPF 3.0: count @0x24, index size @0x2C, index offset @0x40."""
    cnt = struct.unpack_from('<I', data, 0x24)[0]
    ioff = struct.unpack_from('<I', data, 0x40)[0]
    flags = struct.unpack_from('<I', data, ioff)[0]
    o = ioff + 4
    const = {}
    for bit, name in ((0, 'type'), (1, 'group'), (2, 'unk')):
        if flags & (1 << bit):
            const[name] = struct.unpack_from('<I', data, o)[0]; o += 4
    ents = []
    for _ in range(cnt):
        e = {'index_pos': o}
        for name in ('type', 'group', 'unk'):
            if name in const: e[name] = const[name]
            else: e[name] = struct.unpack_from('<I', data, o)[0]; o += 4
        e['inst'], e['off'], cs, e['mem'] = struct.unpack_from('<IIII', data, o); o += 16
        e['comp'], e['commit'] = struct.unpack_from('<HH', data, o); o += 4
        e['csize'] = cs & 0x7FFFFFFF
        ents.append(e)
    return ents

def refpack(src):
    """Decompress Spore RefPack (QFS). src starts with the 2-byte header (xx FB)."""
    flags = src[0]
    assert src[1] == 0xFB, 'not RefPack'
    p = 2
    if flags & 0x80: size = int.from_bytes(src[p:p + 4], 'big'); p += 4
    else: size = int.from_bytes(src[p:p + 3], 'big'); p += 3
    out = bytearray()
    while p < len(src):
        b0 = src[p]
        if b0 < 0x80:
            b1 = src[p + 1]; p += 2
            plain = b0 & 3; n = ((b0 & 0x1C) >> 2) + 3; off = ((b0 & 0x60) << 3) + b1 + 1
        elif b0 < 0xC0:
            b1, b2 = src[p + 1], src[p + 2]; p += 3
            plain = (b1 >> 6) & 3; n = (b0 & 0x3F) + 4; off = ((b1 & 0x3F) << 8) + b2 + 1
        elif b0 < 0xE0:
            b1, b2, b3 = src[p + 1], src[p + 2], src[p + 3]; p += 4
            plain = b0 & 3; n = ((b0 & 0x0C) << 6) + b3 + 5; off = ((b0 & 0x10) << 12) + (b1 << 8) + b2 + 1
        elif b0 < 0xFC:
            plain = ((b0 & 0x1F) << 2) + 4; n = 0; off = 0; p += 1
        else:
            plain = b0 & 3; p += 1
            out += src[p:p + plain]
            break
        out += src[p:p + plain]; p += plain
        s = len(out) - off
        for i in range(n):
            out.append(out[s + i])
    return bytes(out)

def resource_bytes(data, e):
    raw = data[e['off']:e['off'] + e['csize']]
    return refpack(raw) if e['comp'] == 0xFFFF else bytes(raw)

def read_resources(path):
    data = open(path, 'rb').read()
    for e in read_index(data):
        yield e, resource_bytes(data, e)

def write_package(path, resources):
    """resources: list of ((type, group, inst), bytes). Writes uncompressed DBPF 3.0."""
    body = bytearray(96)
    ents = []
    for (ty, grp, inst), blob in resources:
        ents.append((ty, grp, inst, len(body), len(blob))); body += blob
    ioff = len(body)
    idx = struct.pack('<II', 4, 0)
    for ty, grp, inst, off, sz in ents:
        idx += struct.pack('<IIIIIIHH', ty, grp, inst, off, sz | 0x80000000, sz, 0, 1)
    body += idx
    body[0:4] = b'DBPF'; struct.pack_into('<II', body, 4, 3, 0)
    struct.pack_into('<I', body, 0x24, len(ents)); struct.pack_into('<I', body, 0x2C, len(idx))
    struct.pack_into('<I', body, 0x3C, 3); struct.pack_into('<I', body, 0x40, ioff)
    open(path, 'wb').write(body)

# ---------------------------------------------------------------- .prop
# Values are big-endian; keys/text are little-endian. Some singles carry padding.
FMT = {1: '>?', 5: '>b', 6: '>B', 7: '>h', 8: '>H', 9: '>i', 10: '>I', 11: '>q', 12: '>Q', 13: '>f', 14: '>d'}
SZ = {0x20: 12, 0x30: 8, 0x31: 12, 0x32: 12, 0x33: 16, 0x34: 16, 0x38: 56, 0x39: 24}
PAD = {0x20: 4, 0x32: 4, 0x30: 8, 0x31: 4}

def _walk_prop(d):
    cnt = struct.unpack_from('>I', d, 0)[0]; o = 4
    for _ in range(cnt):
        pid, ty, fl = struct.unpack_from('>IHH', d, o); o += 8
        arr = (fl & 0x30) != 0
        if arr: n, isz = struct.unpack_from('>II', d, o); o += 8
        else: n, isz = 1, None
        items = []
        for _ in range(n):
            start = o
            if ty == 0x12: L = struct.unpack_from('>I', d, o)[0]; o += 4 + L
            elif ty == 0x13: L = struct.unpack_from('>I', d, o)[0]; o += 4 + 2 * L
            elif ty == 0x22: o += 520
            elif ty in FMT: o += struct.calcsize(FMT[ty])
            elif ty in SZ:
                o += SZ[ty] if not arr else isz
                if not arr: o += PAD.get(ty, 0)
            else: raise ValueError('unknown prop type 0x%x' % ty)
            items.append(start)
        yield pid, ty, arr, items

def parse_prop(d):
    out = []
    for pid, ty, arr, items in _walk_prop(d):
        vals = []
        for o in items:
            if ty in FMT: vals.append(struct.unpack_from(FMT[ty], d, o)[0])
            elif ty == 0x12: L = struct.unpack_from('>I', d, o)[0]; vals.append(d[o + 4:o + 4 + L].decode('latin1'))
            elif ty == 0x13: L = struct.unpack_from('>I', d, o)[0]; vals.append(d[o + 4:o + 4 + 2 * L].decode('utf-16le', 'ignore'))
            elif ty == 0x20:
                ins, typ, grp = struct.unpack_from('<III', d, o)
                vals.append('%s!%s' % (FILE_NAMES.get(grp, hex(grp)), FILE_NAMES.get(ins, hex(ins))))
            elif ty in (0x30, 0x31, 0x33): vals.append(struct.unpack_from('<' + 'f' * (SZ[ty] // 4), d, o))
            else: vals.append('<type 0x%x>' % ty)
        out.append((PROP_NAMES.get(pid, '0x%08x' % pid), ty, vals if arr else vals[0]))
    return out

def patch_prop(d, changes):
    """changes: {name: new_value}. Only scalar numeric/bool props. Returns new bytes."""
    d = bytearray(d)
    where = {pid: (ty, items) for pid, ty, arr, items in _walk_prop(d)}
    for name, val in changes.items():
        ty, items = where[prop_id(name)]
        struct.pack_into(FMT[ty], d, items[0], val)
    return bytes(d)

def patch_package_props(src, dst, changes):
    """Copy package src -> dst, replacing .prop resources. changes: {(group, inst): {name: value}}.
    New data + a rewritten index are appended; all other resources stay byte-identical."""
    d = bytearray(open(src, 'rb').read())
    ents = read_index(d)
    ioff = struct.unpack_from('<I', d, 0x40)[0]
    isz = struct.unpack_from('<I', d, 0x2C)[0]
    idx = bytearray(d[ioff:ioff + isz])
    tail = bytearray(); end = len(d); done = set()
    for e in ents:
        key = (e['group'], e['inst'])
        if e['type'] != PROP or key not in changes: continue
        new = patch_prop(resource_bytes(d, e), changes[key])
        rel = e['index_pos'] - ioff
        struct.pack_into('<IIIIIIHH', idx, rel, e['type'], e['group'], e['inst'],
                         end + len(tail), len(new) | 0x80000000, len(new), 0, 1)
        tail += new; done.add(key)
    missing = set(changes) - done
    assert not missing, 'not found: %s' % missing
    out = d + tail
    struct.pack_into('<I', out, 0x40, len(out))
    out += idx
    open(dst, 'wb').write(out)
