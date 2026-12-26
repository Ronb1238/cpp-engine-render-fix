"""List space-tool .prop files and their cost / ammo / recharge values.
usage: python -P find_tools.py <smfx dir> [name regex]"""
import sys, os, re
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import spore_tools as st

smfx = sys.argv[1]
pat = re.compile(sys.argv[2] if len(sys.argv) > 2 else '.')
st.load_names(os.path.join(smfx, 'reg_property.txt'), os.path.join(smfx, 'reg_file.txt'))
KEYS = ('spaceToolType', 'spaceToolEnergyCost', 'spaceToolUseCost', 'spaceToolAmmoUsedPerShot', 'spaceToolMaxAmmoCount',
        'spaceToolRechargeRate', 'spaceToolChargeRate', 'spaceToolAutoFireRate', 'spaceToolMinDamage', 'spaceToolMaxDamage')
data_dir = os.environ.get('SPORE_DATA', os.path.join(HERE, '..', '..', 'Data'))
for pk in ('PatchData', 'Spore_Game'):
    d = open(os.path.join(data_dir, pk + '.package'), 'rb').read()
    for e in st.read_index(d):
        if e['type'] != st.PROP:
            continue
        try:
            props = dict((n, v) for n, t, v in st.parse_prop(st.resource_bytes(d, e)))
        except Exception:
            continue
        if 'spaceToolType' not in props:
            continue
        name = f"{st.FILE_NAMES.get(e['group'], hex(e['group']))}!{st.FILE_NAMES.get(e['inst'], hex(e['inst']))}"
        if not pat.search(name):
            continue
        vals = ', '.join(f"{k.replace('spaceTool', '')}={props[k]}" for k in KEYS if k in props)
        print(f"{pk:10} {e['group']:08x}!{e['inst']:08x} {name:55} {vals}")
