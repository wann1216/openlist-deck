from PIL import Image, ImageDraw, ImageFont

QUARK = "openlist/quark_1024.png"
LATIN = "C:/Windows/Fonts/NotoSans-Bold.TTF"
CJK = "C:/Windows/Fonts/msyhbd.ttc"
INK, GRAY, LINE = (29, 29, 31), (110, 110, 115), (0, 122, 255)


def logo(size):
    im = Image.open(QUARK).convert("RGBA")
    im = im.crop(im.getbbox())
    return im.resize((size, size), Image.LANCZOS)


def compose(W, H, out, icon, t_size, s_size, pad, gap, line_w):
    """咪咕版式：左侧图标，右侧标题 + 副标题 + 细线，整块左对齐、垂直居中。"""
    img = Image.new("RGB", (W, H), (255, 255, 255))
    d = ImageDraw.Draw(img)
    lg = logo(icon)
    ix = pad
    iy = (H - icon) // 2
    img.paste(lg, (ix, iy), lg)

    f_t = ImageFont.truetype(LATIN, t_size)
    f_s = ImageFont.truetype(CJK, s_size)
    title, sub = "OpenList", "网盘文件浏览 / 下载 · 手柄操作"

    bt = d.textbbox((0, 0), title, font=f_t)
    bs = d.textbbox((0, 0), sub, font=f_s)
    th, sh = bt[3] - bt[1], bs[3] - bs[1]
    gap1 = int(s_size * 0.55 + t_size * 0.05)
    gap2 = int(s_size * 0.85)
    total = th + gap1 + sh + gap2 + 3

    tx = ix + icon + gap
    top = (H - total) / 2
    d.text((tx - bt[0], top - bt[1]), title, font=f_t, fill=INK)
    sy = top + th + gap1
    d.text((tx - bs[0], sy - bs[1]), sub, font=f_s, fill=GRAY)
    ly = sy + sh + gap2
    d.line([(tx, ly), (tx + line_w, ly)], fill=LINE, width=3)
    img.save(out, quality=96)
    print("saved", out, (W, H))


compose(1920, 620, "openlist-hero.png", 180, 86, 32, 128, 56, 250)
compose(920, 430, "openlist-wide.png", 128, 54, 21, 56, 36, 150)
compose(600, 900, "openlist-poster.png", 150, 64, 24, 60, 40, 170)
compose(460, 215, "openlist-header.png", 86, 34, 15, 40, 26, 96)
