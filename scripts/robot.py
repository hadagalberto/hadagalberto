"""Gera um SVG animado: um ciborgue em pixel art anda embaixo do gráfico de
contribuições do GitHub, para em pontos aleatórios, mira e atira em commits
sorteados. As cápsulas caem e se acumulam no chão até o ciclo recomeçar.

Uso:
  python robot.py --user LOGIN --out dist/robot.svg      (busca na API; precisa de GITHUB_TOKEN)
  python robot.py --json calendario.json --out robot.svg  (usa um JSON já baixado)
"""
import argparse
import json
import math
import os
import random
import urllib.request

QUERY = """query($login: String!) { user(login: $login) { contributionsCollection { contributionCalendar {
  weeks { contributionDays { contributionCount contributionLevel weekday } } } } } }"""

LEVEL_COLOR = {
    "NONE": "#161b22",
    "FIRST_QUARTILE": "#0e4429",
    "SECOND_QUARTILE": "#006d32",
    "THIRD_QUARTILE": "#26a641",
    "FOURTH_QUARTILE": "#39d353",
}
EMPTY = LEVEL_COLOR["NONE"]

# ---------------------------------------------------------------- layout
CELL, GAP = 11, 4
STEP = CELL + GAP
GRID_X, GRID_Y = 24, 18
PX = 2                       # tamanho do pixel do sprite
FLOOR_GAP = 84               # distância entre a grade e o chão

# ---------------------------------------------------------------- ritmo
WALK_SPEED = 70              # px/s
AIM = 0.28                   # tempo para girar o braço até o alvo
BETWEEN = 0.34               # intervalo entre tiros na mesma parada
STOPS = 7                    # paradas no caminho
SHOTS_PER_STOP = (3, 6)
PAUSE_END = 1.2
REGROW = 1.0
GRAVITY = 900                # px/s² para as cápsulas

# ---------------------------------------------------------------- sprite
PALETTE = {
    "K": "#0a0d12",                                   # contorno
    "D": "#343b45", "M": "#5b6573", "L": "#8f9bab", "W": "#d4dce6",  # metal
    "B": "#4a525e", "H": "#a7b1bd", "E": "#000000",   # cano
    "R": "#ff3b30", "r": "#8c1712",                   # olho biônico
    "h": "#2b1d14", "t": "#d9a07a", "S": "#a86e4c",   # cabelo e pele
    "V": "#2c3542", "v": "#3e4a5c", "g": "#6b4f35", "q": "#1d242e",  # colete
    "G": "#1a1d22", "c": "#c9a45c",                   # cinto e fivela
    "P": "#262b33", "p": "#3a424e",                   # calça
    "b": "#15181d", "n": "#3a404a",                   # bota
}

# corpo sem o braço-canhão e sem as pernas (perfil, virado para a direita)
BODY = [
    "....KKKKKK..",
    "...KhhhhhhK.",
    "..KhhhhhhhhK",
    "..KhhhhhtLLK",
    "..KhhhhttMMK",
    "..KhhhtttKRK",
    "..KhhStttMrK",
    "..KhSttttttK",
    "...KSttttKK.",
    "...KSttKKtK.",
    "....KSSSSK..",
    ".....KtDK...",
    "...KKVVVVKK.",
    "..KvVVVgVVVK",
    "..KvVVgVVVVK",
    "..KvVgVVqqVK",
    "..KvgVVVqqVK",
    "..KvVVVVVVVK",
    "..KvVVVVVVVK",
    "..KKGGGcGGKK",
]
# pernas: parado e dois quadros de caminhada (logo abaixo do cinto)
LEGS_IDLE = [
    "...KPPPPPK..",
    "...KPpPPPK..",
    "...KPpPPPK..",
    "...KPpPPPK..",
    "...KPpPPPK..",
    "...KPpPPPK..",
    "...KPpPPPK..",
    "...KPpPPPK..",
    "...KbbbbbK..",
    "...KbnnbbbK.",
    "...KKKKKKKK.",
]
LEGS_A = [
    "...KPPPPPK..",
    "...KPpPKpPK.",
    "..KPpPK.KPpK",
    "..KPpK..KPpK",
    ".KPpK....KPK",
    ".KPpK....KPpK",
    "KPpK.....KPpK",
    "KPpK......KPK",
    "KbbK......KbbK",
    "KbnbK.....KbnbbK",
    "KKKKK.....KKKKKK",
]
LEGS_B = [
    "...KPPPPPK..",
    "...KPpPPPK..",
    "...KPpKPpK..",
    "...KPpKPpK..",
    "..KPpK.KPpK.",
    "..KPpK.KPpK.",
    "..KPpK..KPK.",
    "..KPK...KPpK",
    "..KbbK..KbbK",
    ".KbnbK..KbnbbK",
    ".KKKKK..KKKKKK",
]
# braço-canhão: o pivô (ombro) fica em GUN_PIVOT
GUN = [
    ".KKKKK..............",
    "KWWLLMKKKKKKKKKKKKK.",
    "KLLMMDKHHHHHHHHHHKKK",
    "KMMDDDKBBBBBBBBBBKEK",
    "KDDDDKKKKKKKKKKKKKKK",
    ".KKKK...............",
]
GUN_PIVOT = (2, 2)
GUN_MUZZLE = (20, 3)        # ponta do cano
GUN_PORT = (9, 1)           # janela de ejeção das cápsulas
BODY_PIVOT = (7, 14)        # onde o ombro fica no corpo
SPRITE_W = 12
SPRITE_H = len(BODY) + len(LEGS_IDLE)


def pixels(rows, px, dx=0, dy=0):
    """Converte linhas de caracteres em retângulos, juntando pixels iguais."""
    out = []
    for y, row in enumerate(rows):
        x = 0
        while x < len(row):
            ch = row[x]
            if ch == ".":
                x += 1
                continue
            run = 1
            while x + run < len(row) and row[x + run] == ch:
                run += 1
            cls = ' class="eye"' if ch == "R" else ""
            out.append(
                f'<rect{cls} x="{(x + dx) * px}" y="{(y + dy) * px}" '
                f'width="{run * px}" height="{px}" fill="{PALETTE[ch]}"/>'
            )
            x += run
    return "".join(out)


# ---------------------------------------------------------------- dados
def fetch(login, token):
    req = urllib.request.Request(
        "https://api.github.com/graphql",
        data=json.dumps({"query": QUERY, "variables": {"login": login}}).encode(),
        headers={"Authorization": f"bearer {token}", "Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req) as r:
        data = json.load(r)
    return data["data"]["user"]["contributionsCollection"]["contributionCalendar"]["weeks"]


def load_json(path):
    data = json.load(open(path, encoding="utf-8"))
    if "data" in data:
        root = data["data"].get("user") or data["data"].get("viewer")
        return root["contributionsCollection"]["contributionCalendar"]["weeks"]
    return data["weeks"]


# ---------------------------------------------------------------- animação
class Track:
    """Acumula keyframes (tempo em segundos, valor CSS) de uma propriedade."""

    def __init__(self):
        self.keys = []

    def at(self, t, value):
        self.keys.append((t, value))

    def css(self, name, prop, total):
        keys = sorted(self.keys, key=lambda k: k[0])
        return f"@keyframes {name}{{{''.join(f'{pct(t, total)}{{{prop}:{v}}}' for t, v in keys)}}}"


def pct(t, total):
    return f"{max(0.0, min(100.0, t / total * 100)):.3f}%"


def rot(x, y, deg):
    a = math.radians(deg)
    return x * math.cos(a) - y * math.sin(a), x * math.sin(a) + y * math.cos(a)


def build(weeks, seed=7):
    rnd = random.Random(seed)
    cells = []
    for col, w in enumerate(weeks):
        for row, d in enumerate(w["contributionDays"]):
            r = d.get("weekday", row)
            cells.append({
                "x": GRID_X + col * STEP, "y": GRID_Y + r * STEP,
                "color": LEVEL_COLOR.get(d["contributionLevel"], EMPTY),
            })
    ncols = len(weeks)
    width = GRID_X * 2 + ncols * STEP - GAP
    grid_bottom = GRID_Y + 7 * STEP - GAP
    floor_y = grid_bottom + FLOOR_GAP + SPRITE_H * PX - 40
    height = floor_y + 14
    sprite_top = floor_y - SPRITE_H * PX
    pivot_y = sprite_top + BODY_PIVOT[1] * PX

    def pivot_x(rx):
        return rx + BODY_PIVOT[0] * PX

    def gun_point(rx, angle, pt):
        ox, oy = rot((pt[0] - GUN_PIVOT[0]) * PX, (pt[1] - GUN_PIVOT[1]) * PX, angle)
        return pivot_x(rx) + ox, pivot_y + oy

    # paradas espalhadas pelo caminho
    span = width - 160
    stops = sorted(
        40 + span * (i + 0.5) / STOPS + rnd.uniform(-span / STOPS * 0.3, span / STOPS * 0.3)
        for i in range(STOPS)
    )
    start_x = -SPRITE_W * PX - 30
    end_x = width + 30
    rest_angle = "rotate(8deg)"

    alive = [c for c in cells if c["color"] != EMPTY]
    move, arm = Track(), Track()
    walking, shots = [], []

    t, x = 0.3, start_x
    move.at(0, f"translateX({x:.1f}px)")
    arm.at(0, rest_angle)
    for sx in stops:
        dur = abs(sx - x) / WALK_SPEED
        move.at(t, f"translateX({x:.1f}px)")
        arm.at(t, rest_angle)
        walking.append((t, t + dur))
        t += dur
        x = sx
        move.at(t, f"translateX({x:.1f}px)")
        arm.at(t, rest_angle)

        # alvos alcançáveis: à frente e acima
        px0 = pivot_x(x)
        options = [c for c in alive if 50 < (c["x"] + CELL / 2 - px0) < 360]
        rnd.shuffle(options)
        for c in options[:rnd.randint(*SHOTS_PER_STOP)]:
            alive.remove(c)
            cx, cy = c["x"] + CELL / 2, c["y"] + CELL / 2
            angle = math.degrees(math.atan2(cy - pivot_y, cx - px0))
            t += AIM
            arm.at(t, f"rotate({angle:.2f}deg)")
            mx, my = gun_point(x, angle, GUN_MUZZLE)
            ex, ey = gun_point(x, angle, GUN_PORT)
            shots.append({"t": t, "cell": c, "mx": mx, "my": my, "ex": ex, "ey": ey, "angle": angle})
            t += BETWEEN
            arm.at(t, f"rotate({angle:.2f}deg)")
        t += 0.25
        arm.at(t, rest_angle)
        move.at(t, f"translateX({x:.1f}px)")

    dur = abs(end_x - x) / WALK_SPEED
    walking.append((t, t + dur))
    t += dur
    move.at(t, f"translateX({end_x:.1f}px)")
    end_walk = t
    regrow_at = end_walk + PAUSE_END
    total = regrow_at + REGROW + 0.3
    move.at(total, f"translateX({end_x:.1f}px)")
    arm.at(total, rest_angle)

    css, els = [], []

    # ---------------- grade
    index = {id(c): i for i, c in enumerate(cells)}
    for i, c in enumerate(cells):
        els.append(f'<rect id="c{i}" x="{c["x"]}" y="{c["y"]}" width="{CELL}" height="{CELL}" rx="2" fill="{c["color"]}"/>')
    for k, s in enumerate(shots):
        i, ts, color = index[id(s["cell"])], s["t"], s["cell"]["color"]
        css.append(
            f"#c{i}{{animation:h{k} {total:.2f}s linear infinite}}"
            f"@keyframes h{k}{{0%,{pct(ts, total)}{{fill:{color}}}{pct(ts + .03, total)}{{fill:#ffffff}}"
            f"{pct(ts + .08, total)}{{fill:#ff5a4f}}{pct(ts + .25, total)},{pct(regrow_at, total)}{{fill:{EMPTY}}}"
            f"{pct(regrow_at + REGROW, total)},100%{{fill:{color}}}}}"
        )

    # ---------------- chão
    els.append(f'<rect x="0" y="{floor_y}" width="{width}" height="2" fill="#30363d"/>')
    for gx in range(6, width, 18):
        els.append(f'<rect x="{gx}" y="{floor_y + 5}" width="6" height="2" fill="#21262d"/>')

    # ---------------- lasers, clarões e estilhaços
    for k, s in enumerate(shots):
        ts = s["t"]
        cx, cy = s["cell"]["x"] + CELL / 2, s["cell"]["y"] + CELL / 2
        els.append(f'<line class="laser" id="l{k}" x1="{s["mx"]:.1f}" y1="{s["my"]:.1f}" x2="{cx:.1f}" y2="{cy:.1f}"/>')
        css.append(
            f"#l{k}{{animation:z{k} {total:.2f}s linear infinite}}"
            f"@keyframes z{k}{{0%,{pct(ts - .005, total)}{{opacity:0}}{pct(ts, total)}{{opacity:1}}"
            f"{pct(ts + .07, total)},100%{{opacity:0}}}}"
        )
        els.append(
            f'<g id="f{k}" opacity="0"><g transform="translate({s["mx"]:.1f} {s["my"]:.1f}) rotate({s["angle"]:.1f})">'
            f'<rect x="0" y="-4" width="5" height="8" fill="#ffd166"/><rect x="5" y="-2" width="5" height="4" fill="#ff7a1a"/>'
            f'<rect x="0" y="-2" width="3" height="4" fill="#fff4d6"/></g></g>'
        )
        css.append(
            f"#f{k}{{animation:f{k} {total:.2f}s step-end infinite}}"
            f"@keyframes f{k}{{0%{{opacity:0}}{pct(ts, total)}{{opacity:1}}{pct(ts + .06, total)},100%{{opacity:0}}}}"
        )
        for j in range(4):
            ang = rnd.uniform(0, 2 * math.pi)
            dist = rnd.uniform(10, 20)
            dx, dy = math.cos(ang) * dist, math.sin(ang) * dist + 6
            color = rnd.choice([s["cell"]["color"], "#ff7a1a", "#ffd166"])
            els.append(f'<rect id="d{k}_{j}" x="{cx - 1:.1f}" y="{cy - 1:.1f}" width="2" height="2" fill="{color}" opacity="0"/>')
            css.append(
                f"#d{k}_{j}{{animation:d{k}_{j} {total:.2f}s ease-out infinite}}"
                f"@keyframes d{k}_{j}{{0%,{pct(ts, total)}{{opacity:0;transform:translate(0,0)}}"
                f"{pct(ts + .01, total)}{{opacity:1;transform:translate(0,0)}}"
                f"{pct(ts + .4, total)},100%{{opacity:0;transform:translate({dx:.1f}px,{dy:.1f}px)}}}}"
            )

    # ---------------- cápsulas: saem para trás e para cima, caem, quicam e ficam no chão
    ground = floor_y - 1
    for k, s in enumerate(shots):
        ts, x0, y0 = s["t"], s["ex"], s["ey"]
        vx = rnd.uniform(-75, -40)
        vy = rnd.uniform(-170, -120)
        spin = rnd.choice([-1, 1]) * rnd.uniform(500, 900)
        hidden = f"opacity:0;transform:translate({x0:.1f}px,{y0:.1f}px) rotate(0deg)"
        frames = [f"0%,{pct(ts, total)}{{{hidden}}}"]
        tland = (-vy + math.sqrt(vy * vy + 2 * GRAVITY * (ground - y0))) / GRAVITY
        for i in range(1, 8):
            tt = tland * i / 7
            x = x0 + vx * tt
            y = y0 + vy * tt + GRAVITY * tt * tt / 2
            frames.append(f"{pct(ts + tt, total)}{{opacity:1;transform:translate({x:.1f}px,{y:.1f}px) rotate({spin * tt:.0f}deg)}}")
        a = spin * tland
        bvy = -abs(vy + GRAVITY * tland) * 0.28
        tb = 2 * -bvy / GRAVITY
        bx = x
        for i in range(1, 5):
            tt = tb * i / 4
            bx = x + vx * 0.4 * tt
            by = min(ground, ground + bvy * tt + GRAVITY * tt * tt / 2)
            frames.append(f"{pct(ts + tland + tt, total)}{{opacity:1;transform:translate({bx:.1f}px,{by:.1f}px) rotate({a + spin * .3 * tt:.0f}deg)}}")
        rest = f"translate({bx:.1f}px,{ground:.1f}px) rotate(90deg)"
        frames.append(f"{pct(ts + tland + tb + .05, total)},{pct(regrow_at, total)}{{opacity:1;transform:{rest}}}")
        frames.append(f"{pct(regrow_at + .6, total)},100%{{opacity:0;transform:{rest}}}")
        els.append(
            f'<g id="s{k}" opacity="0"><rect x="-1" y="-2" width="2" height="4" fill="#d9a441"/>'
            f'<rect x="-1" y="-2" width="2" height="1" fill="#f3d27a"/></g>'
        )
        css.append(f"#s{k}{{animation:s{k} {total:.2f}s linear infinite}}@keyframes s{k}{{{''.join(frames)}}}")

    # ---------------- ciborgue
    walk_on, idle_on = Track(), Track()
    walk_on.at(0, "0")
    idle_on.at(0, "1")
    for a, b in walking:
        walk_on.at(a, "1")
        walk_on.at(b, "0")
        idle_on.at(a, "0")
        idle_on.at(b, "1")
    legs_y = len(BODY)
    piv_x, piv_y = BODY_PIVOT[0] * PX, BODY_PIVOT[1] * PX
    els.append(
        f'<g class="who"><g transform="translate(0 {sprite_top})">'
        f'<g class="idle">{pixels(LEGS_IDLE, PX, 0, legs_y)}</g>'
        f'<g class="walk"><g class="fa">{pixels(LEGS_A, PX, 0, legs_y)}</g>'
        f'<g class="fb">{pixels(LEGS_B, PX, 0, legs_y)}</g></g>'
        f'{pixels(BODY, PX)}'
        f'<g transform="translate({piv_x} {piv_y})"><g class="arm">{pixels(GUN, PX, -GUN_PIVOT[0], -GUN_PIVOT[1])}</g></g>'
        f'</g></g>'
    )
    css.append(f".who{{animation:mv {total:.2f}s linear infinite}}" + move.css("mv", "transform", total))
    css.append(f".arm{{transform-origin:0 0;animation:ar {total:.2f}s ease-in-out infinite}}" + arm.css("ar", "transform", total))
    css.append(f".walk{{animation:wk {total:.2f}s step-end infinite}}" + walk_on.css("wk", "opacity", total))
    css.append(f".idle{{animation:id {total:.2f}s step-end infinite}}" + idle_on.css("id", "opacity", total))
    css.append(
        ".fa{animation:fa .36s step-end infinite}.fb{animation:fb .36s step-end infinite}"
        "@keyframes fa{0%{opacity:1}50%{opacity:0}}@keyframes fb{0%{opacity:0}50%{opacity:1}}"
    )
    css.append(".eye{animation:eye 1.4s ease-in-out infinite}@keyframes eye{50%{fill:#ffb3a8}}")

    style = (
        ".laser{stroke:#ff3b30;stroke-width:2;stroke-linecap:round;opacity:0}"
        + "".join(css)
        + "@media (prefers-reduced-motion:reduce){*{animation:none!important}}"
    )
    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}" role="img" aria-label="Ciborgue andando e atirando em commits do gráfico de contribuições" shape-rendering="crispEdges">
<style>{style}</style>
<rect width="{width}" height="{height}" rx="12" fill="#0d1117"/>
{''.join(els)}
</svg>
"""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--user")
    ap.add_argument("--json")
    ap.add_argument("--out", required=True)
    ap.add_argument("--seed", type=int, default=7)
    a = ap.parse_args()
    weeks = load_json(a.json) if a.json else fetch(a.user, os.environ["GITHUB_TOKEN"])
    svg = build(weeks, a.seed)
    os.makedirs(os.path.dirname(a.out) or ".", exist_ok=True)
    open(a.out, "w", encoding="utf-8").write(svg)
    print(f"{a.out}: {len(svg) // 1024} KB")


if __name__ == "__main__":
    main()
