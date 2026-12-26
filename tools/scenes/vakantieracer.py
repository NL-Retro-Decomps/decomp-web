"""The drawing along the top of the Vakantie Racer site: the route of the game, from Maastricht
to the Côte d'Azur. Our own drawing, no game art. Colors come from the game's theme.css.

python3 tools/scenes/vakantieracer.py > games/vakantieracer/templates/scene.html
"""
W, H = 1600, 104
layers = {k: [] for k in ('hill', 'far', 'sea', 'sand', 'town', 'town2', 'roof', 'mark', 'line', 'tree', 'trunk', 'win', 'sun')}


def poly(layer, *pts):
    layers[layer].append('M' + ' '.join(f'{x:g},{y:g}' for x, y in pts) + 'Z')


def rect(layer, x, top, w, h=None):
    layers[layer].append(f'M{x:g},{top:g}h{w:g}v{(H - top) if h is None else h:g}h{-w:g}Z')


def windows(x, top, w, rows, cols, dy=11, size=(3, 5)):
    ww, wh = size
    for r in range(rows):
        for c in range(cols):
            rect('win', round(x + w * (c + 1) / (cols + 1) - ww / 2, 1), top + r * dy, ww, wh)


def house(x, w, h, layer='town', rows=2, cols=2, roof=12):
    """A house with a pitched roof."""
    top = H - h
    rect(layer, x, top, w)
    poly('roof', (x - 2, top), (x + w / 2, top - roof), (x + w + 2, top))
    windows(x, top + 6, w, rows, cols)


def block(x, w, h, layer='town', rows=3, cols=5):
    """A Paris block with a mansard roof and chimneys."""
    top = H - h
    rect(layer, x, top, w)
    poly('far', (x, top), (x + 4, top - 10), (x + w - 4, top - 10), (x + w, top))
    rect('far', x + 9, top - 15, 4, 6)
    rect('far', x + w - 14, top - 15, 4, 6)
    windows(x, top + 5, w, rows, cols)


def tree(x, h, w=4):
    """A poplar or cypress."""
    b = H
    layers['tree'].append(f'M{x},{b} C{x - w * 1.5:g},{b - h * .3:g} {x - w:g},{b - h * .7:g} {x},{b - h} '
                          f'C{x + w:g},{b - h * .7:g} {x + w * 1.5:g},{b - h * .3:g} {x},{b}Z')


def palm(x, h, lean=6):
    top, tx = H - 6 - h, x + lean
    layers['trunk'].append(f'M{x},{H - 5} Q{x + lean * .2:g},{H - h * .6:g} {tx},{top}')
    for dx, dy, bend in ((-20, 6, -9), (-15, -7, -11), (-5, 14, -3), (20, 6, -9), (15, -7, -11), (7, 14, -3)):
        mx, my = tx + dx * .55, top + bend
        layers['tree'].append(f'M{tx},{top} Q{mx:g},{my:g} {tx + dx},{top + dy} Q{mx:g},{my + 6:g} {tx},{top + 3}Z')


# The land behind the towns, higher to the south, and the sea at the end
layers['hill'].append('M0,104 V80 C120,62 220,72 330,78 S560,84 640,66 C720,44 800,50 870,62 S960,54 1040,40 '
                      'C1110,28 1170,44 1230,54 S1340,42 1400,58 S1500,80 1600,84 V104Z')

# Maastricht: the Saint Servatius basilica and the red tower of Saint John's
house(6, 26, 34); house(34, 22, 42, 'town2', 3); house(58, 24, 32)
rect('mark', 92, 56, 62)
for x in (92, 138):
    rect('mark', x, 34, 16)
    poly('roof', (x - 1, 34), (x + 8, 14), (x + 17, 34))
    windows(x, 40, 16, 2, 2, 10, (3, 6))
poly('roof', (106, 56), (123, 46), (140, 56))
windows(108, 66, 30, 2, 3, 14, (4, 8))
rect('roof', 166, 40, 15)
rect('mark', 168, 26, 11, 14)
poly('far', (167, 26), (173.5, 8), (180, 26))
windows(166, 46, 15, 3, 1, 15, (4, 8))
house(188, 26, 38, 'town2'); house(216, 24, 30); house(242, 28, 40, 'town', 2, 3)
for i, x in enumerate((284, 297, 310)):
    tree(x, 34 + (i % 2) * 8)

# Paris: the Eiffel Tower and the Arc de Triomphe
block(326, 52, 44); block(380, 38, 36, 'town2', 2, 4)
cx = 452
poly('line', (cx - 1.2, 10), (cx + 1.2, 10), (cx + 1.5, 2), (cx - 1.5, 2))
layers['line'].append(f'M{cx - 2},10 C{cx - 4},50 {cx - 12},78 {cx - 28},104 H{cx - 17} C{cx - 14},90 {cx + 14},90 {cx + 17},104 '
                      f'H{cx + 28} C{cx + 12},78 {cx + 4},50 {cx + 2},10Z')
rect('line', cx - 16, 77, 32, 4); rect('line', cx - 9, 54, 18, 3); rect('line', cx - 4, 11, 8, 3)
for y0, y1, w in ((60, 75, 5), (83, 89, 9)):
    poly('hill', (cx, y0), (cx + w * .6, y1), (cx - w * .6, y1))
block(488, 44, 40, 'town', 2, 5)
layers['mark'].append('M546,104 V54 H602 V104 H587 V80 A13,13 0 0 0 561,80 V104Z')
rect('far', 543, 50, 62, 5); rect('far', 543, 64, 62, 2)
block(616, 40, 34, 'town2', 2, 4)
for i, x in enumerate((668, 682, 696, 710)):
    tree(x, 30 + (i % 2) * 7)

# Lyon: the basilica of Fourvière above the old town
layers['town2'].append('M716,104 C750,72 770,58 800,56 H880 C910,60 930,84 960,104Z')
rect('mark', 808, 34, 64, 24)
for x in (802, 868):
    rect('mark', x, 16, 11, 42)
    rect('far', x - 1.5, 13, 14, 4)
    windows(x, 22, 11, 2, 1, 12, (3, 7))
poly('far', (812, 34), (840, 23), (868, 34))
windows(812, 42, 56, 1, 5, 10, (4, 9))
for x, w, h in ((728, 22, 26), (752, 20, 34), (774, 24, 28), (800, 22, 36), (824, 24, 30), (850, 20, 36), (872, 24, 28), (898, 22, 32), (922, 24, 24)):
    house(x, w, h, 'town', 2, 2, 7)
for i, x in enumerate((958, 972, 990, 1004)):
    tree(x, 40 + (i * 7) % 13, 3)

# Marseille: Notre-Dame de la Garde on its rock, and the old harbour
layers['sand'].append('M1010,104 L1040,72 L1062,62 L1078,48 H1128 L1144,60 L1168,70 L1192,104Z')
rect('mark', 1088, 30, 34, 19)
rect('mark', 1084, 14, 11, 35)
for y in (18, 25, 32, 39):
    rect('far', 1084, y, 11, 2.5)
rect('sun', 1088, 5, 3, 9)
layers['far'].append('M1102,30 A9,9 0 0 1 1120,30Z')
windows(1096, 35, 26, 1, 3, 10, (3, 7))
house(1030, 22, 24, 'town2', 1, 2, 7); house(1054, 24, 30, 'town', 2, 2, 7); house(1140, 24, 28, 'town2', 2, 2, 7); house(1166, 22, 34, 'town', 2, 2, 7)
rect('sea', 1190, 95, 410)
for x, h in ((1206, 44), (1226, 56), (1248, 48), (1268, 38)):
    layers['far'].append(f'M{x - 11},94 H{x + 11} L{x + 7},100 H{x - 8}Z')
    layers['trunk'].append(f'M{x},94 V{94 - h}')
    if x in (1226, 1268):
        poly('mark', (x + 2, 94 - h + 4), (x + 13, 90), (x + 2, 90))

# The Côte d'Azur: a hotel on the boulevard, palms, parasols and the sun
layers['sand'].append('M1290,104 C1330,90 1380,92 1440,93 S1540,94 1600,90 V104Z')
rect('mark', 1330, 46, 78, 48)
layers['roof'].append('M1346,44 A23,17 0 0 1 1392,44Z')
rect('trunk', 1368.4, 20, 1.2, 8)
rect('far', 1328, 44, 82, 4)
windows(1330, 53, 78, 3, 8, 12, (4, 6))
rect('town2', 1410, 60, 40, 34); windows(1410, 66, 40, 2, 4)
palm(1314, 46, -5); palm(1466, 58, 8); palm(1508, 44, -6); palm(1580, 60, -9)
for x in (1482, 1532, 1556):
    layers['trunk'].append(f'M{x},97 V80')
    layers['roof'].append(f'M{x - 11},83 Q{x},68 {x + 11},83Z')

ORDER = ('hill', 'sea', 'line', 'sand', 'town2', 'town', 'trunk', 'mark', 'far', 'roof', 'tree', 'sun', 'win')
print(f'<svg class="skyline" viewBox="0 0 {W} {H}" preserveAspectRatio="xMinYMax slice" aria-hidden="true" focusable="false">')
for name in ORDER:
    print(f'        <path class="v-{name}" d="{" ".join(layers[name])}"/>')
print('      </svg>', end='')
