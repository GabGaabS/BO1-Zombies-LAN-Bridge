"""Build an original T5 PC menu-only mod. No game files are inputs."""

import struct
import sys
import zlib
from pathlib import Path


INLINE = 0xFFFFFFFF
MENU_LIST = 21
HEADER = b"IWffu100" + struct.pack("<I", 473)


def label(y, scale, text, color, x=0, width=640):
    """Non-interactive itemDef_s and textDef_s, in virtual 640 by 480 coordinates."""
    item = bytearray(272)
    for offset in (4, 28):
        struct.pack_into("<4fii", item, offset, x, y, width, 32, 4, 4)
    struct.pack_into("<fII", item, 76, 1, 0x100000, 0x10004)  # decoration, visible
    struct.pack_into("<4f", item, 92, *color, 1)
    struct.pack_into("<II", item, 164, 1, 1)  # ITEM_TYPE_TEXT
    struct.pack_into("<I", item, 192, INLINE)  # typeData
    struct.pack_into("<q", item, 232, -1)  # no hide condition
    struct.pack_into("<i", item, 256, -1)  # 2D
    content = bytearray(68)
    struct.pack_into("<III", content, 28, 1, 0, 5)  # centered
    struct.pack_into("<f", content, 48, scale)
    struct.pack_into("<II", content, 52, 3, INLINE)
    return item + content + text + b"\0"


def event_handlers(events):
    data = bytearray()
    for index, (event, action) in enumerate(events):
        next_event = INLINE if index + 1 < len(events) else 0
        data += struct.pack("<III", INLINE, INLINE, next_event) + event + b"\0"
        data += script(action)
    return data


def script(action):
    return struct.pack("<28xI12x", INLINE) + action + b"\0"


def menu_def(name, events, items=(), *, key=None):
    # T5 PC 32-bit menuDef_t, GenericEventHandler and GenericEventScript.
    menu = bytearray(400)
    struct.pack_into("<I", menu, 0, INLINE)  # window.name
    for offset in (4, 228):
        struct.pack_into("<4fii", menu, offset, 0, 0, 640, 480, 4, 4)
    for offset in (172, 184, 220, 224, 252, 256, 260, 264, 304, 308):
        struct.pack_into("<i", menu, offset, -1)
    struct.pack_into("<I", menu, 268, INLINE)  # onEvent
    if key:
        struct.pack_into("<I", menu, 272, INLINE)
    if items:
        struct.pack_into("<I", menu, 56, 1)
        struct.pack_into("<f", menu, 76, 1)
        struct.pack_into("<4f", menu, 92, 1, 1, 1, 1)
        struct.pack_into("<4f", menu, 108, .025, .02, .015, .75)
        struct.pack_into("<I", menu, 176, len(items))
        struct.pack_into("<I", menu, 192, 2)
        struct.pack_into("<I", menu, 392, INLINE)
    menu += name + b"\0" + event_handlers(events)
    if key:
        menu += struct.pack("<III", key[0], INLINE, 0) + script(key[1])
    return menu + struct.pack("<I", INLINE) * len(items) + b"".join(items)


def browser_menu(*, after_refresh):
    # The r5369 listbox supplies dummy cells even with an empty LAN cache.
    # RefreshServers and JoinServer use the game's own browser independently.
    white, amber = (1, .97, .90), (1, .68, .30)
    on_open = b'setdvar ui_netSource 0 ;'
    if after_refresh:
        name = b"t5zr_results"
        title = b"Resultat de la recherche"
        note = b"Consulte le nombre de serveurs et de joueurs dans la console."
        hint = b"Un seul salon et un hote verifie sont necessaires."
        action = b"C   Verifier le salon"
        key = (ord("c"), b"open t5zr_confirm ;")
    else:
        name = b"menu_systemlink"
        on_open += b' exec "exec zrlist.cfg" ;'
        title = b"Recherche locale"
        note = b"Attends que le fixe soit pret sur Kino der Toten."
        hint = b"La recherche ne rejoint aucune partie."
        action = b"R   Actualiser"
        key = (ord("r"), b"open t5zr_refresh ;")
    return menu_def(name, [
        (b"onOpen", on_open),
        (b"onESC", b'exec "unbind F7" ; close self ; open systemlink_flyout ;'),
    ], [
        label(115, .40, b"ZOMBIES    /    LAN", amber),
        label(158, .72, title, white),
        label(211, .34, note, white),
        label(235, .34, hint, white),
        label(300, .42, action, amber),
        label(335, .32, b"Echap   Retour", (.87, .87, .84)),
    ], key=key)


def party_menus():
    # Only the results screen exposes a confirmation. Neither opening the list
    # nor a selection callback should be able to join anything on its own.
    refresh = menu_def(b"t5zr_refresh", [
        (b"onOpen", b'setdvar ui_netSource 0 ; uiScript RefreshServers ; exec "exec zrscan.cfg" ; '
                    b'close menu_systemlink ; close self ; open t5zr_results ;'),
    ])
    confirm = menu_def(b"t5zr_confirm", [
        (b"onOpen", b'exec "exec zrselect.cfg" ;'),
        (b"onESC", b'close self ;'),
    ], [
        label(151, .60, b"Rejoindre le salon choisi ?", (1, .97, .90)),
        label(211, .34, b"Annule si l'hote n'est pas confirme ou si le nombre de salons differe de 1.", (.90, .87, .83)),
        label(275, .40, b"Y   Rejoindre             Echap   Annuler", (1, .68, .30)),
    ], key=(ord("y"), b'exec "exec zrjoin.cfg" ; close self ; uiScript JoinServer ;'))
    return [browser_menu(after_refresh=False), refresh, browser_menu(after_refresh=True), confirm]


def build(*, search_probe=False, party=False):
    if party and search_probe:
        raise ValueError("Choose one menu profile")
    # Leave onlinegame at its initial value. The game itself creates the party.
    enter = (
        b'setdvar blackopsmode 0 ; setdvar spmode 0 ; setdvar zombiemode 1 ; '
        b'setdvar ui_zombiemode 1 ; setdvar systemlink 1 ; '
        b'setdvar ui_mapname zombie_theater ; setdvar ui_gametype zom ; '
        b'close self ; open systemlink_flyout ;'
    )
    if search_probe or party:
        enter = b'setdvar ui_netSource 0 ; ' + enter
    if party:
        enter = b'exec "exec zrparty.cfg" ; ' + enter
    shortcut = menu_def(b"t5zr_lan", [(b"onOpen", enter)])
    lobby = menu_def(b"menu_systemlink_lobby", [
        (b"onOpen", b'exec "exec zrfront.cfg" ;'),
        (b"onESC", b'exec "xstopparty" ; close self ; open systemlink_flyout ;'),
    ], [
        label(162, .46, b"ZOMBIES    /    LAN", (1, .66, .32)),
        label(201, .8, b"Kino der Toten", (1, .97, .9)),
        label(271, .36, b"F6   Statut du groupe       ESC   Quitter le salon", (.87, .87, .84)),
    ])

    assets = struct.pack("<4I", 0, 0, 1, INLINE)
    entry = struct.pack("<II", MENU_LIST, INLINE)
    menus = [shortcut, lobby]
    if search_probe:
        menus.append(menu_def(b"t5zr_refresh", [
            (b"onOpen", b'uiScript RefreshServers ; exec "exec zrscan.cfg" ; close self ;'),
        ]))
    if party:
        menus.extend(party_menus())
    definition = struct.pack("<III", INLINE, len(menus), INLINE) + b"ui/mod.txt\0"
    body = assets + entry + definition + struct.pack("<I", INLINE) * len(menus) + b"".join(menus)
    # Stream reservations include space for alignment, separate from file bytes.
    blocks = struct.pack("<9I", len(body), 0, 512, 0, 0, 0, 32768 if party else 4096, 0, 0)
    zone = HEADER + zlib.compress(blocks + body)
    return zone + bytes(-len(zone) % 64)


if __name__ == "__main__":
    with Path(sys.argv[1]).open("xb") as output:
        output.write(build())
