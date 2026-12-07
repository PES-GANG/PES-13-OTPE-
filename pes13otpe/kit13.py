"""PES 2013 kit texture (kit.png / dt0c.img kits): 1024x512, 8-bit with palette (alpha in the palette).

Layout measured on the game's FC Barcelona 2012-13 home kit (pes-2013-conocimietnos doc 18). Pixel boxes are
(x0, y0, x1, y1), x1/y1 exclusive. What is marked "?" still has to be confirmed in the game with the UV test kit.
"""

from PIL import Image, ImageDraw, ImageFont

W, H = 1024, 512

# region -> (box, colour of the UV test kit, note)
REGIONS = {
    "torso":  ((0, 0, 605, 275), (200, 40, 40), "shirt body, one wrap: front centre x=195, back centre x~493, "
                                                "side outlines x=29 and x=357; collar at the top (y=0)"),
    "trim":   ((605, 0, 629, 286), (230, 150, 30), "? narrow strip next to the torso (collar band?)"),
    "sleeves": ((629, 0, 1024, 373), (40, 90, 200), "? both sleeves; horizontal line at y=184, vertical line "
                                                     "x=863; league patches baked at x~800 and x~963, y 269-297"),
    "shorts": ((0, 275, 605, 512), (40, 160, 70), "waistband y 286-301, front centre x=195, back seam x~493, "
                                                  "side stripes x~55 / x~330, hem y=498; transparent leg slits"),
    "socks":  ((629, 373, 1024, 512), (150, 60, 170), "two socks side by side (~197 px each), turnover y 373-400"),
}

FRONT_CENTRE_X, BACK_CENTRE_X = 195, 493


def _font(size):
    try:
        return ImageFont.load_default(size=size)       # Pillow >= 10.1
    except TypeError:
        return ImageFont.load_default()


def uv_test_kit(cell=32):
    """A kit.png to see in the game where each pixel lands: every region in its own colour with a checker of
    cell x cell squares labelled with their column letter + row number (columns A.. every 32 px from x=0,
    rows 1.. every 32 px from y=0), so a screenshot tells the exact texture spot, its direction and mirroring."""
    im = Image.new("RGB", (W, H), (20, 20, 20))
    d = ImageDraw.Draw(im)
    small, big = _font(11), _font(28)
    cols = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdef"
    for name, ((x0, y0, x1, y1), rgb, _) in REGIONS.items():
        for y in range(0, H, cell):
            for x in range(0, W, cell):
                if not (x0 <= x < x1 and y0 <= y < y1):
                    continue
                dark = ((x // cell) + (y // cell)) % 2
                c = tuple(int(v * (0.55 if dark else 1.0)) for v in rgb)
                d.rectangle([x, y, min(x + cell, x1) - 1, min(y + cell, y1) - 1], fill=c)
                d.text((x + 3, y + 2), "%s%d" % (cols[x // cell], y // cell + 1), fill=(255, 255, 255), font=small)
        d.rectangle([x0, y0, x1 - 1, y1 - 1], outline=(255, 255, 255))
    for name, ((x0, y0, x1, y1), _, _) in REGIONS.items():
        if x1 - x0 > 120:
            d.text((x0 + 8, (y0 + y1) // 2 - 14), name.upper(), fill=(255, 255, 0), font=big)
    d.text((FRONT_CENTRE_X - 30, 140), "FRONT", fill=(255, 255, 0), font=big)
    d.text((BACK_CENTRE_X - 26, 140), "BACK", fill=(0, 255, 255), font=big)
    for x, c in ((FRONT_CENTRE_X, (255, 255, 0)), (BACK_CENTRE_X, (0, 255, 255))):
        d.line([x, 0, x, 274], fill=c, width=2)
    return to_kit_png(im)


def to_kit_png(im):
    """Any image -> 1024x512, 8-bit palette (256 colours, alpha kept), like the game's kits."""
    im = im.convert("RGBA")
    if im.size != (W, H):
        im = im.resize((W, H), Image.LANCZOS)
    return im.quantize(256, method=Image.FASTOCTREE)
