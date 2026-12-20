"""Procházka repráků v autě: kde opravdu hraje který kanál (ověření mapování výstupů).

Nejdřív vypíše aktuální mapování z get_state (kanál -> výstup zvukovky), pak pustí
testovací tón postupně do každého kanálu (podle id, stejně jako appka) s čitelným
popisem a pauzou. Hudba se během tónu sama ztlumí (Pi), na konci se tón vypne.

  # TCP tunel (Mac a Pi ve stejné síti / hotspot iPhonu), interaktivně:
  .venv/bin/python mapping_walk.py --tunnel audi-dsp --ask
  .venv/bin/python mapping_walk.py --tcp 127.0.0.1:7878 --ask
  # BLE (run_live.sh nepředává stdin, takže bez --ask; jen poslech podle výpisu):
  ./run_live.sh mapping_walk.py
  # jen vypsat mapování:
  .venv/bin/python mapping_walk.py --tunnel audi-dsp --state

S --ask se po každém tónu zeptá, odkud zvuk šel (číslo repráku 1-8, Enter = správně).
Na konci vypíše opravné příkazy `set channels.<id>.output <pozice>` a s --apply je pošle
(Pi drží mapování jako permutaci, každý set prohodí výstupy dvou kanálů).

Rychlá oprava pro případ "předek a zadek prohozené jako celé zesilovače"
(VEVOR 1 <-> VEVOR 2: palubka <-> zadní dveře, přední dveře <-> D sloupky):
  .venv/bin/python mapping_walk.py --tunnel audi-dsp --swap-zones          # jen vypíše
  .venv/bin/python mapping_walk.py --tunnel audi-dsp --swap-zones --apply  # provede
Vrácení: stejný příkaz znovu (prohození je samo sobě inverzní).
"""
import argparse
import asyncio
import sys

from audidsp_client import DspClient, find_device, tcp_client

# pořadí a popisy jako v autě (zleva doprava, zepředu dozadu)
SPEAKERS = [
    ("dash_l", "palubka vlevo (u řidiče, pod čelním sklem)"),
    ("dash_r", "palubka vpravo (spolujezdec, pod čelním sklem)"),
    ("front_door_l", "přední dveře vlevo (řidič)"),
    ("front_door_r", "přední dveře vpravo (spolujezdec)"),
    ("rear_door_l", "zadní dveře vlevo"),
    ("rear_door_r", "zadní dveře vpravo"),
    ("pillar_l", "D sloupek vlevo (kufr)"),
    ("pillar_r", "D sloupek vpravo (kufr)"),
]
IDS = [s[0] for s in SPEAKERS]
LABEL = dict(SPEAKERS)
# VEVOR 1 CH1/2 = palubka, CH3/4 = přední dveře; VEVOR 2 CH1/2 = zadní dveře, CH3/4 = D sloupky
ZONE_PAIRS = [("dash_l", "rear_door_l"), ("dash_r", "rear_door_r"),
              ("front_door_l", "pillar_l"), ("front_door_r", "pillar_r")]


def mapping_of(state):
    return {c["id"]: c.get("output") for c in state["channels"] if c["id"] in IDS}


def apply_swap(mp, chid, pos):
    """Same rule as dsp_core.set_output: chid gets pos, the old owner gets chid's old pos."""
    mp = dict(mp)
    old = mp[chid]
    if old != pos:
        other = [c for c, p in mp.items() if p == pos][0]
        mp[other] = old
        mp[chid] = pos
    return mp


def plan_sets(current, target):
    """List of (chid, pos) sets that turn `current` into `target` on the Pi (swap semantics)."""
    sets = []
    mp = dict(current)
    for chid in IDS:
        if mp[chid] != target[chid]:
            sets.append((chid, target[chid]))
            mp = apply_swap(mp, chid, target[chid])
    assert mp == target, (mp, target)
    return sets


def fix_from_heard(current, heard):
    """heard: chid -> speaker id where the tone for chid was actually heard.
    Position current[chid] physically drives speaker heard[chid], so that speaker gets it."""
    if sorted(heard.values()) != sorted(heard.keys()) or set(heard) != set(IDS):
        raise ValueError("každý repro musí zaznít právě jednou (odpovědi nejsou permutace)")
    return {heard[c]: current[c] for c in IDS}


def swap_zones_target(current):
    t = dict(current)
    for a, b in ZONE_PAIRS:
        t[a], t[b] = current[b], current[a]
    return t


def print_mapping(mp, title="aktuální mapování (kanál -> výstup zvukovky)"):
    print(title)
    for i, chid in enumerate(IDS, 1):
        print(f"  {i}. {chid:<13} -> {mp.get(chid) or '-':<4} {LABEL[chid]}")


def print_sets(sets):
    if not sets:
        print("mapování už sedí, nic neměnit")
        return
    print("opravné příkazy v tomto pořadí (TCP: tentýž příkaz s --apply; BLE z Macu: run_live.sh):")
    for chid, pos in sets:
        print(f"  ./run_live.sh oneshot.py set channels.{chid}.output {pos}")


async def ainput(prompt):
    return await asyncio.get_running_loop().run_in_executor(None, lambda: input(prompt))


async def send_sets(c, sets):
    for chid, pos in sets:
        r = await c.request("set", path=f"channels.{chid}.output", value=pos)
        print("  set", chid, pos, "->", "ok" if r.get("ok") else r)
        await asyncio.sleep(2.5)          # Pi restartuje chain (strukturální změna)


async def walk(c, args, current):
    heard = {}
    print(f"\npouštím {args.kind} tón do každého kanálu na {args.secs:g} s, pauza {args.gap:g} s")
    if args.ask:
        print("po tónu napiš číslo repráku, odkud zvuk šel (1-8 podle seznamu), Enter = správně, x = ticho")
    for i, chid in enumerate(IDS, 1):
        print(f"\n>>> {i}/8  {LABEL[chid].upper()}   ({chid}, výstup {current.get(chid)})", flush=True)
        r = await c.request("test_tone", channel=chid, kind=args.kind, freq=args.freq)
        if not r.get("ok"):
            print("   tón odmítnut:", r)
            heard[chid] = None
            continue
        await asyncio.sleep(args.secs)
        await c.request("test_tone", channel=None)
        if args.ask:
            while True:
                a = (await ainput("   odkud to hrálo? ")).strip().lower()
                if a == "":
                    heard[chid] = chid
                    break
                if a == "x":
                    heard[chid] = None
                    break
                if a.isdigit() and 1 <= int(a) <= 8:
                    heard[chid] = IDS[int(a) - 1]
                    break
                print("   1-8, Enter nebo x")
        else:
            await asyncio.sleep(args.gap)
    await c.request("test_tone", channel=None)
    return heard


async def run(args):
    tunnel = None
    if args.tunnel:
        from conformance import Tunnel
        tunnel = Tunnel(args.tunnel)
        tunnel.start()
        args.tcp = "127.0.0.1:7878"
    if args.tcp:
        c = tcp_client(args.tcp)
    else:
        dev, _ = await find_device(15)
        if not dev:
            print("audi-dsp nenalezen")
            return 1
        c = DspClient(dev)
    await c.connect()
    try:
        st = (await c.request("get_state"))["state"]
        current = mapping_of(st)
        print_mapping(current)
        sub = next((x for x in st["channels"] if x["id"] == "sub_center"), {})
        print(f"  sub_center -> {sub.get('output', '-')} (available {sub.get('available')})")
        g = st["global"]
        print(f"global: fader {g['fader']} (+1 = předek hlasitě), balance {g['balance']}, "
              f"mute {g['mute']}, preset {st.get('active_preset')}")
        muted = [x["id"] for x in st["channels"] if x.get("mute")]
        if muted:
            print("ztlumené kanály (tón jimi hraje i tak):", " ".join(muted))
        if None in current.values():
            print("Pi neposílá output (starý protokol?), mapování nejde ověřit")
            return 1
        if args.state:
            return 0
        if args.swap_zones:
            target = swap_zones_target(current)
            print_mapping(target, "\ncílové mapování po prohození předek <-> zadek")
            sets = plan_sets(current, target)
            print_sets(sets)
            if args.apply:
                await send_sets(c, sets)
                print_mapping(mapping_of((await c.request("get_state"))["state"]), "\nnové mapování na Pi")
            return 0
        heard = await walk(c, args, current)
        if not args.ask:
            return 0
        if all(heard.get(x) == x for x in IDS):
            print("\nvšechno hraje tam, kde má: mapování je správně")
            return 0
        if any(heard.get(x) is None for x in IDS):
            print("\nněkterý kanál nehrál vůbec:", [x for x in IDS if heard.get(x) is None],
                  "(kabel, zesilovač nebo karta, mapováním to neopravím)")
            return 2
        try:
            target = fix_from_heard(current, heard)
        except ValueError as e:
            print("\n", e)
            return 2
        print_mapping(target, "\nsprávné mapování podle poslechu")
        sets = plan_sets(current, target)
        print_sets(sets)
        if args.apply:
            await send_sets(c, sets)
            print("hotovo, pusť procházku znovu pro kontrolu")
        return 0
    finally:
        try:
            await c.request("test_tone", channel=None)
        except Exception:
            pass
        await c.disconnect()
        if tunnel:
            tunnel.stop()


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--tcp", help="host:port debug TCP (např. 127.0.0.1:7878)")
    ap.add_argument("--tunnel", help="ssh host, otevře tunel 7878 sám (např. audi-dsp)")
    ap.add_argument("--state", action="store_true", help="jen vypsat mapování")
    ap.add_argument("--ask", action="store_true", help="po každém tónu se zeptat, odkud hrál, a spočítat opravu")
    ap.add_argument("--swap-zones", action="store_true", help="prohodit výstupy předku a zadku (VEVOR 1 <-> 2)")
    ap.add_argument("--apply", action="store_true", help="opravu opravdu poslat na Pi")
    ap.add_argument("--kind", choices=["pink", "sine"], default="pink")
    ap.add_argument("--freq", type=float, default=1000.0, help="Hz pro sine")
    ap.add_argument("--secs", type=float, default=4.0)
    ap.add_argument("--gap", type=float, default=2.0)
    return asyncio.run(run(ap.parse_args(argv)))


if __name__ == "__main__":
    sys.exit(main())
