"""The drawing along the top of the Knight Rider site: a desert highway that ends in a city.
Our own drawing, no game art. Colors come from the game's theme.css.

python3 tools/scenes/knightrider.py > games/knightrider/templates/scene.html
"""
W, H = 1600, 104
ORDER = ('sun', 'hill', 'rock', 'sand', 'wire', 'town2', 'town', 'far', 'mark', 'tree', 'lamp', 'win')
layers = {k: [] for k in ORDER}


def poly(layer, *pts):
    layers[layer].append('M' + ' '.join(f'{x:g},{y:g}' for x, y in pts) + 'Z')


def rect(layer, x, top, w, h=None):
    layers[layer].append(f'M{x:g},{top:g}h{w:g}v{(H - top) if h is None else h:g}h{-w:g}Z')


def mesa(layer, x, w, h, slope=16):
    """A flat-topped rock with a step halfway."""
    t = H - h
    poly(layer, (x, H), (x + slope, t + h * .45), (x + slope * 1.3, t + h * .42), (x + slope * 1.7, t),
         (x + w - slope * 1.7, t), (x + w - slope * 1.3, t + h * .42), (x + w - slope, t + h * .45), (x + w, H))


def cactus(x, h):
    b = H - 4
    layers['tree'].append(f'M{x - 2},{b} V{b - h} a2,2 0 0 1 4,0 V{b}Z')
    for side, up in ((-1, .45), (1, .62)):
        y = b - h * up
        a, c = (x - 9, x - 2) if side < 0 else (x + 2, x + 9)
        rect('tree', a, y, c - a, 3)
        rect('tree', a if side < 0 else c - 3, y - h * .3, 3, h * .3 + 1)


def pole(x, h=50):
    rect('wire', x - 1, H - h, 2)
    rect('wire', x - 9, H - h + 5, 18, 1.6)


def tower(x, w, h, layer='town', step=0, seed=1):
    """An office block; some of its windows are lit."""
    t = H - h
    rect(layer, x, t, w)
    if step:
        rect(layer, x + w * .25, t - step, w * .5, step)
    cols = int((w - 5) // 6)
    left = x + (w - cols * 6 + 3) / 2
    for r in range(int((h - 6) // 8)):
        for c in range(cols):
            if (r * 7 + c * 5 + seed * 3 + r * c) % 4 < 2:
                rect('win', round(left + c * 6, 1), t + 5 + r * 8, 3, 4)


layers['sun'].append('M452,60 m-27,0 a27,27 0 1 0 54,0 a27,27 0 1 0 -54,0Z')

# Far mesas, nearer rocks, and the desert floor
for x, w, h in ((-40, 210, 44), (150, 130, 56), (330, 260, 34), (640, 170, 52), (780, 230, 36), (980, 150, 46)):
    mesa('hill', x, w, h)
for x, w, h in ((40, 120, 32), (520, 130, 40), (890, 110, 28)):
    mesa('rock', x, w, h, 12)
layers['sand'].append('M0,104 V92 C160,86 300,95 460,91 S760,86 920,92 S1130,90 1210,95 V104Z')

# Power lines along the road
xs = list(range(24, 1180, 128))
for x in xs:
    pole(x)
for a, b in zip(xs, xs[1:]):
    for dx in (-8, 8):
        y, m = H - 45, (a + b) / 2 + dx
        layers['wire'].append(f'M{a + dx},{y} Q{m:g},{y + 17} {b + dx},{y} Q{m:g},{y + 18.2} {a + dx},{y}Z')

for x, h in ((104, 26), (212, 34), (398, 24), (604, 30), (742, 36), (1010, 26), (1094, 32)):
    cactus(x, h)

# A petrol station: a flat roof on two posts, two pumps, a hut and a sign on a pole
rect('mark', 256, 68, 66, 6)
rect('far', 264, 74, 3); rect('far', 311, 74, 3)
rect('far', 278, 86, 7); rect('far', 293, 86, 7)
rect('town', 326, 72, 34); rect('win', 331, 79, 14, 9); rect('far', 349, 80, 7)
rect('far', 243, 46, 2.5); rect('mark', 233, 38, 22, 13); rect('lamp', 236, 41, 16, 3)

# A black truck with a long trailer, driving to the city
rect('far', 834, 64, 86, 32)
poly('far', (924, 96), (924, 70), (938, 70), (944, 80), (956, 82), (956, 96))
poly('win', (929, 73), (936.5, 73), (940.5, 80), (929, 80))
rect('lamp', 834, 88, 2, 5); rect('mark', 954, 87, 2, 4)
for x in (846, 860, 902, 932, 949):
    layers['far'].append(f'M{x - 5},97 a5,5 0 1 0 10,0 a5,5 0 1 0 -10,0Z')

# The city: low blocks at its edge, high ones in the middle
for i, (x, w, h, layer, step) in enumerate((
        (1148, 34, 24, 'town2', 0), (1176, 30, 38, 'town', 0), (1202, 34, 52, 'town2', 0), (1230, 28, 34, 'town', 0),
        (1254, 36, 70, 'town2', 6), (1286, 30, 48, 'town', 0), (1312, 34, 84, 'town2', 8), (1342, 40, 60, 'town', 5),
        (1378, 30, 94, 'town2', 0), (1404, 36, 54, 'town', 0), (1436, 34, 78, 'town2', 7), (1466, 40, 44, 'town', 0),
        (1502, 32, 64, 'town2', 0), (1530, 34, 40, 'town', 5), (1560, 42, 56, 'town2', 0))):
    tower(x, w, h, layer, step, i + 1)
rect('far', 1392, 2, 1.6, 9); rect('lamp', 1391, 1, 3.6, 3)
rect('far', 1328, 4, 1.4, 9)

print(f'<svg class="skyline" viewBox="0 0 {W} {H}" preserveAspectRatio="xMinYMax slice" aria-hidden="true" focusable="false">')
for name in ORDER:
    print(f'        <path class="v-{name}" d="{" ".join(layers[name])}"/>')
print('      </svg>', end='')
