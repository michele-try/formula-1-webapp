#!/usr/bin/env python
"""Converte i tracciati GeoJSON in path SVG per il banner del Gran Premio.

Fonte: dataset pubblico "bacinger/f1-circuits" (licenza MIT, (c) Tomislav
Bacinger), scaricato una sola volta fuori da Git, per esempio:

    mkdir -p .local/f1-circuits
    curl -sSfL -o .local/f1-circuits/f1-circuits.geojson \\
        https://cdn.jsdelivr.net/gh/bacinger/f1-circuits/f1-circuits.geojson
    curl -sSfL -o .local/f1-circuits/LICENSE.md \\
        https://cdn.jsdelivr.net/gh/bacinger/f1-circuits/LICENSE.md

Poi, dalla radice del progetto:

    poetry run python scripts/run_build_circuits.py

Lo script proietta ogni LineString (equirettangolare locale), sceglie la
rotazione che riempie meglio il viewBox 480x224 lasciando spazio alla
bandiera a scacchi sopra il punto di partenza (primo punto del tracciato),
semplifica con Douglas-Peucker e riscrive solo il blocco generato di
game/circuits.py tra i marcatori BEGIN/END. Non usa la rete.
"""

import argparse
import json
import math
import re
from pathlib import Path

PROJECT = Path(__file__).resolve().parent.parent
BEGIN = '# BEGIN GENERATED TRACKS'
END = '# END GENERATED TRACKS'
WIDTH, HEIGHT = 480, 224


def project(coords):
    lat0 = math.radians(sum(lat for _, lat in coords) / len(coords))
    lon0 = sum(lon for lon, _ in coords) / len(coords)
    # Metri approssimati: x verso est, y verso sud come in SVG.
    k = 111_320
    return [((lon - lon0) * k * math.cos(lat0), -(lat - coords[0][1]) * k) for lon, lat in coords]


def rotate(points, degrees):
    a = math.radians(degrees)
    c, s = math.cos(a), math.sin(a)
    return [(x * c - y * s, x * s + y * c) for x, y in points]


def fit(points, margin, flag_room):
    """Scala e trasla in WIDTH x HEIGHT; None se il punto di partenza non lascia spazio alla bandiera."""
    xs, ys = [p[0] for p in points], [p[1] for p in points]
    w, h = max(xs) - min(xs), max(ys) - min(ys)
    scale = min((WIDTH - 2 * margin) / w, (HEIGHT - 2 * margin) / h)
    ox = (WIDTH - w * scale) / 2 - min(xs) * scale
    oy = (HEIGHT - h * scale) / 2 - min(ys) * scale
    fitted = [(x * scale + ox, y * scale + oy) for x, y in points]
    sx, sy = fitted[0]
    if sy < flag_room or sx > WIDTH - 30:
        return None
    return scale, fitted


def simplify(points, tolerance):
    """Ramer-Douglas-Peucker iterativo."""
    keep = [False] * len(points)
    keep[0] = keep[-1] = True
    stack = [(0, len(points) - 1)]
    while stack:
        a, b = stack.pop()
        (ax, ay), (bx, by) = points[a], points[b]
        dx, dy = bx - ax, by - ay
        norm = math.hypot(dx, dy) or 1e-9
        best, index = 0, None
        for i in range(a + 1, b):
            px, py = points[i]
            d = abs(dy * (px - ax) - dx * (py - ay)) / norm if math.hypot(dx, dy) else math.hypot(px - ax, py - ay)
            if d > best:
                best, index = d, i
        if index is not None and best > tolerance:
            keep[index] = True
            stack += [(a, index), (index, b)]
    return [p for p, k in zip(points, keep) if k]


def number(v):
    text = f'{v:.1f}'.rstrip('0').rstrip('.')
    return '0' if text == '-0' else text


def convert(feature, args):
    coords = feature['geometry']['coordinates']
    if coords[0] == coords[-1]:
        coords = coords[:-1]
    points = project(coords)
    best = None
    for angle in range(-180, 180, args.step):
        result = fit(rotate(points, angle), args.margin, args.flag_room)
        if result is None:
            continue
        # A parità quasi completa preferisce l'orientamento con il nord in alto.
        score = result[0] * (1 - args.north_bias * abs(angle) / 180)
        if best is None or score > best[0]:
            best = (score, angle, result[1])
    if best is None:
        raise SystemExit(f"{feature['properties']['id']}: nessuna rotazione lascia spazio alla bandiera")
    _, angle, fitted = best
    closed = fitted + [fitted[0]]
    simple = simplify(closed, args.tolerance)[:-1]
    d = 'M' + ' '.join(f'{number(x)} {number(y)}' for x, y in simple[:1])
    d += 'L' + ' '.join(f'{number(x)} {number(y)}' for x, y in simple[1:]) + 'Z'
    start = tuple(round(v) for v in simple[0])
    return angle, start, d


def main():
    parser = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    parser.add_argument('--source', type=Path, default=PROJECT / '.local/f1-circuits/f1-circuits.geojson',
                        help='GeoJSON di bacinger/f1-circuits (default: %(default)s)')
    parser.add_argument('--output', type=Path, default=PROJECT / 'game/circuits.py',
                        help='modulo da aggiornare tra i marcatori (default: %(default)s)')
    parser.add_argument('--tolerance', type=float, default=0.7,
                        help='tolleranza Douglas-Peucker in unità del viewBox (default: %(default)s)')
    parser.add_argument('--margin', type=float, default=14, help='margine nel viewBox (default: %(default)s)')
    parser.add_argument('--flag-room', type=float, default=46,
                        help='spazio minimo sopra la partenza per la bandiera (default: %(default)s)')
    parser.add_argument('--step', type=int, default=5, help='passo delle rotazioni provate in gradi (default: %(default)s)')
    parser.add_argument('--north-bias', type=float, default=0.25,
                        help='penalità relativa per la rotazione massima di 180 gradi (default: %(default)s)')
    args = parser.parse_args()

    features = json.loads(args.source.read_text(encoding='utf-8'))['features']
    lines = [BEGIN, '# Generato da scripts/run_build_circuits.py: non modificare a mano.', 'TRACKS = {']
    for feature in sorted(features, key=lambda f: f['properties']['id']):
        props = feature['properties']
        angle, start, d = convert(feature, args)
        lines.append(f"    {props['id']!r}: {{  # {props['Name']}, {props['Location']} (rotazione {angle}°)")
        lines.append(f"        'start': {start!r},")
        lines.append(f"        'path': {d!r},")
        lines.append('    },')
        print(f"{props['id']:8} {props['Name']:45} rot {angle:4}° start {start} {len(d):5} caratteri")
    lines += ['}', END]
    text = args.output.read_text(encoding='utf-8')
    pattern = re.compile(re.escape(BEGIN) + '.*?' + re.escape(END), re.S)
    if not pattern.search(text):
        raise SystemExit(f'Marcatori {BEGIN!r} / {END!r} assenti in {args.output}')
    args.output.write_text(pattern.sub(lambda _: '\n'.join(lines), text), encoding='utf-8')
    print(f'{len(features)} tracciati scritti in {args.output}')


if __name__ == '__main__':
    main()
