"""A guest's own lantern: one key always draws the same lantern, as SVG for screens or PNG for emails.
The glass is a rosette of ``n`` repeats in three rings, cut by the outline of the lantern."""
import io
import math
import random

from PIL import Image, ImageChops, ImageDraw, ImageFilter

from odoo import _
from odoo.tools.translate import LazyTranslate

_lt = LazyTranslate(__name__)
WIDTH, HEIGHT = 240, 360
CENTRE = (120, 188)
BRASS, BRASS_DARK, BRASS_LIGHT = '#c79a4b', '#7d5a22', '#f3d592'
# name, light in the middle, then three glass colours
GLASS = (
    (_lt("Amber"), '#fff6d6', '#ffc861', '#f08a3c', '#b8482e'),
    (_lt("Coral"), '#fff0df', '#ff9e7a', '#e8606b', '#8e2f5c'),
    (_lt("Lagoon"), '#f2fff6', '#7fe0c8', '#2aa6a6', '#155e75'),
    (_lt("Plum"), '#fff0f8', '#e59bd0', '#a4569f', '#54307c'),
    (_lt("Azulejo"), '#f4fbff', '#8fc7ff', '#3f7fd6', '#223c8f'),
    (_lt("Hibiscus"), '#fff3ec', '#ff8fa0', '#d93a64', '#6d2351'),
    (_lt("Palm"), '#fbffe6', '#c4dd6b', '#5fa35a', '#1f5d4c'),
    (_lt("Moonlit"), '#ffffff', '#cfd4ff', '#7d83d6', '#363a86'),
)
MOTIFS = (_lt("Lotus"), _lt("Star"), _lt("Shell"), _lt("Tide"), _lt("Pearl"))
# Outlines from top to bottom: (height, half width)
SHAPES = (
    ((92, 34), (112, 62), (150, 84), (190, 88), (230, 78), (262, 52), (282, 30)),
    ((92, 40), (120, 74), (160, 82), (200, 80), (240, 74), (266, 58), (282, 36)),
    ((92, 26), (120, 44), (155, 70), (195, 92), (232, 88), (264, 58), (282, 26)),
    ((92, 46), (116, 78), (188, 90), (258, 76), (282, 44)),
    ((92, 30), (118, 80), (150, 90), (186, 74), (222, 60), (256, 46), (282, 24)),
)


def _outline(shape):
    """Smooth closed outline (Catmull-Rom) of a lantern."""
    points = [shape[0], *shape, shape[-1]]
    side = []
    for a, b, c, d in zip(points, points[1:], points[2:], points[3:]):
        for step in range(10):
            t = step / 10
            side.append(tuple(0.5 * (2 * q + (r - p) * t + (2 * p - 5 * q + 4 * r - s) * t * t + (3 * q - p - 3 * r + s) * t ** 3)
                              for p, q, r, s in zip(a, b, c, d)))
    side.append(shape[-1])
    return [(CENTRE[0] + half, y) for y, half in side] + [(CENTRE[0] - half, y) for y, half in reversed(side)]


def _pane(motif, inner, outer, half):
    """One pane around angle 0 as (radius, angle) points, between two radii and ``half`` an angle wide."""
    middle = (inner + outer) / 2
    if motif == 1:  # star: a kite
        return [(inner, 0), (middle, half), (outer, 0), (middle, -half)]
    if motif == 4:  # pearl: a disc
        size = min((outer - inner) / 2, middle * math.sin(half)) * .92
        return [(math.hypot(middle + size * math.cos(a), size * math.sin(a)), math.atan2(size * math.sin(a), middle + size * math.cos(a)))
                for a in (math.tau * step / 20 for step in range(20))]
    # lotus: pointed petal; shell: wide fan; tide: petal leaning to one side
    points = []
    for direction in (1, -1):
        for step in range(11):
            t = step / 10 if direction == 1 else 1 - step / 10
            bulge = math.sin(math.pi * t ** (1.5 if motif == 2 else .8)) ** (.55 if motif == 2 else .9)
            points.append((inner + (outer - inner) * t, half * bulge * direction + (half * .9 * t if motif == 3 else 0)))
    return points


def _drawing(key):
    """Everything a lantern is made of, for both renderers."""
    pick = random.Random(key)
    glass, shape, repeats = pick.choice(GLASS), pick.choice(SHAPES), pick.choice((8, 10, 12))
    motifs = pick.sample(range(len(MOTIFS)), 3)
    colours = pick.sample(glass[2:], 3)
    radii = (16, 16 + pick.uniform(26, 34), 16 + pick.uniform(56, 66), 118)
    panes = []
    for ring, motif in enumerate(motifs):
        count = repeats * (2 if ring == 2 and pick.random() < .5 else 1)
        turn = math.pi / count * (ring % 2)
        for index in range(count):
            angle = math.tau * index / count + turn - math.pi / 2
            for scale, colour, alpha in ((1, colours[ring], .82), (.5, glass[1], .55)):
                inner, outer = radii[ring], radii[ring + 1]
                margin = (outer - inner) * (1 - scale) / 2
                panes.append(([(CENTRE[0] + r * math.cos(angle + a), CENTRE[1] + r * math.sin(angle + a))
                               for r, a in _pane(motif, inner + margin, outer - margin, math.pi / count * .94 * scale)],
                              colour, alpha))
    return {'name': _("The %(glass)s %(motif)s", glass=str(glass[0]), motif=str(MOTIFS[motifs[0]])), 'glass': glass,
            'outline': _outline(shape), 'panes': panes, 'top': shape[0][1], 'bottom': shape[-1][1]}


def _brass(top, bottom):
    """The metal parts: (polygon, colour)."""
    x = CENTRE[0]
    return [
        ([(x - top - 8, 94), (x + top + 8, 94), (x + top, 80), (x + 13, 62), (x - 13, 62), (x - top, 80)], BRASS),
        ([(x - top - 8, 94), (x + top + 8, 94), (x + top + 4, 88), (x - top - 4, 88)], BRASS_LIGHT),
        ([(x - 9, 62), (x + 9, 62), (x + 5, 50), (x - 5, 50)], BRASS_DARK),
        ([(x - bottom - 7, 280), (x + bottom + 7, 280), (x + bottom - 2, 294), (x + 8, 306), (x - 8, 306), (x - bottom + 2, 294)], BRASS),
        ([(x - bottom - 7, 280), (x + bottom + 7, 280), (x + bottom + 3, 285), (x - bottom - 3, 285)], BRASS_LIGHT),
        ([(x - 3, 306), (x + 3, 306), (x + 6, 346), (x - 6, 346)], BRASS_DARK),
    ]


def name(key):
    return _drawing(key)['name']


def svg(key):
    drawing = _drawing(key)

    def path(points):
        return 'M' + 'L'.join(f'{x:.1f} {y:.1f}' for x, y in points) + 'Z'
    glass, outline, short = drawing['glass'], path(drawing['outline']), key[:8]
    panes = ''.join(f'<path d="{path(points)}" fill="{colour}" fill-opacity="{alpha}"/>' for points, colour, alpha in drawing['panes'])
    brass = ''.join(f'<path d="{path(points)}" fill="{colour}"/>' for points, colour in _brass(drawing['top'], drawing['bottom']))
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {WIDTH} {HEIGHT}" aria-hidden="true"><defs>'
        f'<radialGradient id="g{short}" cx="{CENTRE[0]}" cy="{CENTRE[1]}" r="104" gradientUnits="userSpaceOnUse">'
        f'<stop offset="0" stop-color="{glass[1]}"/><stop offset=".45" stop-color="{glass[2]}"/><stop offset="1" stop-color="{glass[4]}"/></radialGradient>'
        f'<radialGradient id="l{short}" cx="{CENTRE[0]}" cy="{CENTRE[1]}" r="70" gradientUnits="userSpaceOnUse">'
        f'<stop offset="0" stop-color="#fff" stop-opacity=".95"/><stop offset="1" stop-color="{glass[1]}" stop-opacity="0"/></radialGradient>'
        f'<radialGradient id="h{short}"><stop offset="0" stop-color="{glass[2]}" stop-opacity=".55"/><stop offset="1" stop-color="{glass[2]}" stop-opacity="0"/></radialGradient>'
        f'<clipPath id="c{short}"><path d="{outline}"/></clipPath></defs>'
        f'<circle class="halo" cx="{CENTRE[0]}" cy="{CENTRE[1]}" r="120" fill="url(#h{short})"/>'
        f'<circle cx="120" cy="38" r="11" fill="none" stroke="{BRASS}" stroke-width="4"/>'
        f'<g clip-path="url(#c{short})"><path d="{outline}" fill="url(#g{short})"/>'
        f'<g stroke="{BRASS_DARK}" stroke-opacity=".75" stroke-width="1.6" stroke-linejoin="round">{panes}</g>'
        f'<circle class="light" cx="{CENTRE[0]}" cy="{CENTRE[1]}" r="70" fill="url(#l{short})"/></g>'
        f'<path d="{outline}" fill="none" stroke="{BRASS}" stroke-width="4"/>{brass}</svg>')


def png(key, scale=2):
    """The same lantern on a transparent background, for mail programs that do not show SVG."""
    big, drawing = scale * 2, _drawing(key)  # drawn at double size, then shrunk: smooth edges

    def grow(points):
        return [(x * big, y * big) for x, y in points]

    def rgba(colour, alpha=1.0):
        return (*(int(colour[i:i + 2], 16) for i in (1, 3, 5)), round(255 * alpha))

    def disc(colour, radius, alpha, blur):
        layer = Image.new('RGBA', size, rgba(colour, 0))
        ImageDraw.Draw(layer).circle((CENTRE[0] * big, CENTRE[1] * big), radius * big, fill=rgba(colour, alpha))
        return layer.filter(ImageFilter.GaussianBlur(blur * big))
    size, glass = (WIDTH * big, HEIGHT * big), drawing['glass']
    body = Image.new('RGBA', size, rgba(glass[4]))
    body.alpha_composite(disc(glass[2], 62, 1, 26))
    body.alpha_composite(disc(glass[1], 26, 1, 16))
    for points, colour, alpha in drawing['panes']:
        pane = Image.new('RGBA', size, rgba(colour, 0))
        ImageDraw.Draw(pane).polygon(grow(points), fill=rgba(colour, alpha), outline=rgba(BRASS_DARK, .8), width=round(1.6 * big))
        box = pane.getbbox()
        body.alpha_composite(pane.crop(box), box[:2])
    body.alpha_composite(disc('#ffffff', 24, .85, 18))
    mask = Image.new('L', size, 0)
    ImageDraw.Draw(mask).polygon(grow(drawing['outline']), fill=255)
    body.putalpha(ImageChops.multiply(body.getchannel('A'), mask))
    image = disc(glass[2], 84, .5, 16)
    image.alpha_composite(body)
    draw = ImageDraw.Draw(image)
    draw.circle((120 * big, 38 * big), 13 * big, outline=rgba(BRASS), width=4 * big)
    draw.line(grow([*drawing['outline'], drawing['outline'][0]]), fill=rgba(BRASS), width=4 * big, joint='curve')
    for points, colour in _brass(drawing['top'], drawing['bottom']):
        draw.polygon(grow(points), fill=rgba(colour))
    out = io.BytesIO()
    image.resize((WIDTH * scale, HEIGHT * scale), Image.Resampling.LANCZOS).save(out, 'PNG', optimize=True)
    return out.getvalue()
