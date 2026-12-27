"""Test settings for the bot, applied as data edits in Data\\PatchData.package (no exe or memory changes).

usage:  python -P test_settings.py check    -> show current values, change nothing
        python -P test_settings.py apply    -> back up PatchData.package (once) and apply
Spore must be closed for 'apply'. Undo: copy PatchData.package.before-test-settings back over it.
Set SPORE_DATA to the game's Data folder unless this repo sits inside the Spore folder.
"""
import os, shutil, sys
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import spore_tools as st

DATA = os.environ.get('SPORE_DATA', os.path.join(HERE, '..', '..', 'Data'))
PD = os.path.join(DATA, 'PatchData.package')
BACKUP = os.path.join(DATA, 'PatchData.package.before-test-settings')

# property ids (from SporeModder FX reg_property.txt)
st.PROP_NAMES.update({
    0x02AFC090: 'spaceToolAmmoUsedPerShot', 0x51191D8F: 'spaceToolRechargeRate', 0x057B4EEC: 'spaceToolEnergyCost',
    0x05B14955: 'spaceEconomyEnergyRechargeRate', 0x05B14971: 'spaceEconomyEnergyRechargeDelay',
    0x02FA794E: 'UFOHealthPlayer',
})
TOOLS = 0x30608F0B      # space_tools~
SPACEGAME = 0x02AE0C7E  # SpaceGame~
CHANGES = {
    (TOOLS, 0x733B280C): {'spaceToolAmmoUsedPerShot': 0, 'spaceToolRechargeRate': 1.0},   # placecolony: free, 1 s
    (TOOLS, 0x1CC65FA3): {'spaceToolRechargeRate': 1.0},                                  # PlanetConversion = Fanatical Frenzy
    (SPACEGAME, 0xD0CD1D4B): {'spaceEconomyEnergyRechargeRate': 1000.0,                    # SpaceEconomy: energy refills
                              'spaceEconomyEnergyRechargeDelay': 0.0},                     #   at once, no delay
    (SPACEGAME, 0x9F9F0139): {'UFOHealthPlayer': 1000000.0},                               # SpaceCombat: ship health
}
NAMES = {(TOOLS, 0x733B280C): 'placecolony (colony pack)', (TOOLS, 0x1CC65FA3): 'PlanetConversion (Fanatical Frenzy)',
         (SPACEGAME, 0xD0CD1D4B): 'SpaceEconomy (energy)', (SPACEGAME, 0x9F9F0139): 'SpaceCombat (health)'}


def show(path):
    d = open(path, 'rb').read()
    found = set()
    for e in st.read_index(d):
        key = (e['group'], e['inst'])
        if e['type'] == st.PROP and key in CHANGES:
            vals = {n: v for n, t, v in st.parse_prop(st.resource_bytes(d, e))}
            print(f"  {NAMES[key]:38} " + ', '.join(f"{k}={vals.get(k, 'MISSING')}" for k in CHANGES[key]))
            found.add(key)
    for key in set(CHANGES) - found:
        print(f"  {NAMES[key]:38} NOT IN THIS FILE")
    return found == set(CHANGES)


if __name__ == '__main__':
    mode = sys.argv[1] if len(sys.argv) > 1 else 'check'
    print('PatchData.package now:')
    ok = show(PD)
    if mode != 'apply':
        sys.exit(0)
    if not ok:
        sys.exit('not applying: a setting is missing from PatchData.package')
    if not os.path.exists(BACKUP):
        shutil.copy2(PD, BACKUP)
        print('backup written:', BACKUP)
    st.patch_package_props(BACKUP, PD, CHANGES)
    print('applied. PatchData.package after:')
    show(PD)
