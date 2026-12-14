"""Naberius broadcast popup. All artwork is drawn here with Tk primitives."""

from __future__ import annotations

import random
import re
import time
import tkinter as tk
from collections.abc import Callable
from math import cos, hypot, sin, tau
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from voice import SpeechMotion

INK = "#0d0e10"
BONE = "#f5eddb"
MUTED = "#ada9a0"
METER_OFF = "#463b51"
RING_MARKS = 19
SILVER = "#d7c5bc"
ALERT_SECONDS = 10
ALERT_WIDTH = 540

# Distinct pixel silhouettes keep the verdict readable without color.
BADGES = {
    "TEST CUE": ("#d0a4ff", (
        ".....#....#..",
        "....##.....#.",
        "...###..#..#.",
        "######...#..#",
        "######...#..#",
        "######...#..#",
        "######...#..#",
        "######...#..#",
        "...###..#..#.",
        "....##.....#.",
        ".....#....#..",
    )),
    "PRAISE": ("#76efaf", (
        ".............",
        "..........##.",
        ".........####",
        "........####.",
        ".##....####..",
        "####..####...",
        ".########....",
        "..######.....",
        "...####......",
        "....##.......",
        ".............",
    )),
    "CORRECTION": ("#ffb351", (
        "......#......",
        ".....###.....",
        ".....###.....",
        "....##.##....",
        "...###.###...",
        "...###.###...",
        "..####.####..",
        "..#########..",
        ".#####.#####.",
        "#############",
        "#############",
    )),
    "NO TIP": ("#9acbff", (
        ".###########.",
        "#############",
        "#############",
        "##..##..##..#",
        "##..##..##..#",
        "#############",
        "#############",
        ".###########.",
        "..####.......",
        "..##.........",
        "..#..........",
    )),
}

# Original black crane, 76 pixels square. Dots let the sky show through.
CRANE = (
    "............................................................................",
    "....................................k.......................................",
    "...................................kWk......................................",
    "...............rrrrar.............kwWW......................................",
    ".................................ktWwWk.....................................",
    ".........R...............kkk....ktWWwtt.....k..........mmmmmmmmmrrrr........",
    "........................kvWWk...kwvwsttk...kWtk............a................",
    "..................k....kWWWwvk..kkwwvttk..kktWk.........o...................",
    "................kWwkk..kvWwtskk.kvvwtntkkkkWWk..........o...................",
    "mmmmcccc........kwWWwk.k.vvstkkkkvvwsnktwkwsvk........ooWoo.................",
    ".................kwwwsk..kkkktkkvwvWstwwwkssvk..........o...................",
    ".................kvvvwskkktwtktwvWWcWwtwtkwvtk..........o.............RR....",
    "....R.............sswvsskktwtskvtWcacmttktwvk...............................",
    "...................sssvsskttwwskWmWRRcmtWWWsk...............r...............",
    "..............a....ksvWsssmtttvWmcRRrmwkkkksk...............................",
    "...........o........svtWvsssWwsskmccmwtwwwwkk...............................",
    "...........o........ksstsvWWsWWktktmwttttttkkk.....................kkkkkkkk.",
    ".........aaWaa.......kswwwvkkkWWwkkkkkkkkkkkkkk................kkkkksWWWook.",
    "...........o.........ksskWwwttkkkkkssssssssoobkk..........kkkkssWwwwWWkkkk..",
    "...........o..........kwWtkkkkknsssssssssvvWWtank...kkvvvswwvwwwwskkkaak....",
    ".....................kttkkkbnnssssssnnnvvnssstttkkvvvvwwwwvsssnkkktaak......",
    "...................kttskkbnnnnnnnnttttkkkkvkknkkWWWwwkksssnkkkkkoaak........",
    "....cccc..o.......ttsnssnnnnnnbbsskkkkkkkkmmmknvvkkkkknksskkkookk...........",
    "................tsssssbbnnnbbkkkkkkkkrrRRRXRknnskknnsssssstookk.............",
    "............kttttnnnbbttssbmmmrrrrccRRaXXXXRmnssssssksnnkook................",
    "..........kkkkkknnbbttssnnbbbbbbsmmrrrRRXXarmksskkksnaaook..................",
    "..............kkvvvnssbbbsbbbbsskbsvmmrrrrrmkkkksnnaakk.....................",
    "............kktvvnnnbbbssbbbsskksvvwwtmmmmkkkksnaaak........................",
    "...........ktvvsnbbbbbsbbbbskksstwwttskkkbbbnkaakk..........................",
    "..........kvvssbbbbbssbnnssksstwwwttsbbbnnnnkkkkk................R..........",
    ".........knsskkkkkstsnntsnksstwwwvsbbnnnbsrrkkk...........aa................",
    "........kkkkk...kttsnbtnnnktwwwwtstbbbbssakkk...............................",
    ".......kk......ktsbbbstnbktwWWvtttbbbssbakk........o........................",
    "..............knkbkkstnbnkwWwvstbbnnbbkak..............................c....",
    ".........a...nkkk.kksnnbkvwWwsskbnbnbkrk....................................",
    "..kkkk.......kk...kssnsbkwWwvskbbbnbkrk.....................................",
    "..kmookkkk........ksnnsktwWvssbbbbnbkr..........R..................a........",
    "...kRRooomkk..o..kvnnsssvWvtsbnbbnbkrk..........................o...........",
    "...kkcRRRooamk...kvbnsstwwvssbnbbbbkak..........................o...........",
    "...kkkrRRcRRaamk.vbbnsstwvtsbbnbbbbra.................kkkk....ooWoo.........",
    "...kktkrcRRccRaakkbbsnswwttbbnbbbbbak...............kkkakk......o...........",
    "....kmvdrrcRRccRamknssswvttbknbbkbsak..............kkaack.......o...........",
    "....kmrvddrrcRRccamknstwttsbkbbbbbstkk............kaarrck...................",
    "....kkrrvrddrrcccRamkstwvtsbkbbbbsktsk..........kmacrmckk...................",
    "....kkmcrvrmddrcccRamktwvtsbkbnbbskktkk.......kkmcRmmkck....................",
    ".....kmrcvmmrmddcccRamktvsskkkbnknbktck.....kkmcRRcrrkmk....................",
    ".....kkrrcvkmmrdddccRamkvstskkbnkbnbtckk..kkmmcRccrdrkmk....................",
    "......krrcrwkmmmdmddcRamkktsskbkbbnnskckkkkmcRccrmddkmkk....................",
    "......kmrrcrwwkmmmdmmcRamkkbskkkbbbnnskcckkcRcrmmdddkrkk.....a..............",
    ".......kkrrcrWwmkrrdmmrRRmmkkskkbbbbnnstkckkmmmmddddkrkk....................",
    ".......krkkrccWWwkkrddrrrRammkskkbnbbssstbkkkmmmdddkkrkk.........rrrrr......",
    ".......mrrrrrrccrwtkkrddrrRRamkkkbbnbnnsstvkkkmddddkkrmk................rrrr",
    ".......mkdrrrrrrccsttkkrddrrRRamkkbbtbnnnksbkkkddddkkmRk............R.......",
    "......kkkkkkrrrrrrcssttkkrddrrRaamkbbtbnnnksbkkkddkrkrrak...................",
    ".....ktwwwwwttkkrrrrrssttkkrddrrmamkbbtbbnnkkbkkkdkmmkrRakkkkk..............",
    "...kvwwsssssssttkkrrrrrssttkkrdrrmamkbbtbbnnskbkkkkmmmkmksssWWWWk...........",
    ".kvvsssssssssststtkkrrrrrsvvtkkddrmakbbntsbbnkkkkkkmdddkWWvaaasvvk..........",
    "vvssssssssssssstkvttkkrrrrrrvWtkkdrmakbbnbsbbbkkkkdkkkWWvaarrcaasvvk........",
    "sssssssskkkkkkkswkvvskkkdrrrrrWWtkkrmmkbkksbbkkkkkkkvvvarrrrrrRccrssk.......",
    "nnnnnnkknnnbbbbkswktvnkkkkkkdrrrvvtkkmkksWkkkkkkkkvvccrrrrrrrrrRRcrtkk......",
    "nnnnkkvssssssbbbkttWktkkkkkkkkkdrrrtkksvWkWvkkkvvvccrrrrrrrrrrrrrRWcttk.....",
    "nnkkvvsnnnnnbtttbkssWktkkkkkkkkkkkdkkswWkckWwskrrrrrrrddmcccccmwwksWcktk....",
    "kkktsnnnnnbttbnnsskvvkwkkcccdddkkkksswWkcackswvkdddddmrccrrrrrkksttvkrrmm...",
    "kbtsnnnnnbbsbnbvnnbbksswkwkrrrrmmmkvwswkWRacwssvkdrrrccrrrrrWWWttkkrrrrrrm..",
    "btsnnnnbbbsbnbbbnvnnbkvvWswkWWkwwkkWWwkaWRRckwsvwwkrmmmmkwwtsskkrrrdrrrrrrm.",
    "snnnnnbbbsbnbbbbbnnnnnbkkvvwsstssWwvskcRRRRrckcWsssWWkwwvsssvvmmrrrrddrrrrrk",
    "nnnnnbbbsbnkkkbbbsbnbnbbkkkkvvkvvkkwwskcccrcksWcrtkssvsskvvkmmmmmmmrrdddrrrm",
    "nnnnbbbbbnbkkbbssbnbbnbbkkrkddddmdkkttskmarmsWtkcrrvvkvvddrrdmmmmrmmmmdddrrr",
    "nnbbsnbbbbkkkbssbsbbkknbkrkkkddddkdkkttkmmmkWtkkrkcrrkmmmdddrrdmmmrrmmmddddr",
    "nbbsnbbbbbkkbbsnbbsbbknkrkkkddddddkkkkttkmkwtsRmrrkckrkkmmmdddddddmmrmmmdddd",
    "bbsbbnkbbkkbksnbbbbsbkkkrrkkdddddkkkkkkttkwtskcRmrrkkmkkkkmmmmddddddmrrmmddd",
    "bsbbnkkbbkkksnbbbkbbsbkrkkkdrddkdkkdkrkstvtskccRmrrrrkmmkkkkddmmddddddmrrmdd",
    "nbbnkkkbkkkkbbbbkkkkbbrkmkdrddkdkkdkrkkksWskccccRmrrrrkkmmkkkkddmmddmmddmrmd",
    "bknkkkkkkkkbbbbbkkkkkkkmkddrdkdkmkdkrkdkkmkcccccRmrrrrrkkkmmkkkkkdmmddmmddmm",
    "knkkkkkkkkkbbbbkkkkkkkmkkdrkkdkmkdkrkkdrkkmccccccRmmrrrrkkkkmmkkkkkdmmddmmdd",
    "nkkkkkkkkkbbbbbkkkkkkmkkdkkkmkmmdkkkkkdrrkrmccccccrrmmrrrkkkkkkkkkkkkddddddd",
)
PALETTE = {
    "k": "#090917", "b": "#12132a", "n": "#222542", "s": "#373e60",
    "t": "#566688", "v": "#8298bb", "w": "#bed7e5", "W": "#fff6da",
    "d": "#290c21", "m": "#550e27", "r": "#90102b", "c": "#be1830",
    "R": "#f53438", "a": "#ff7751", "o": "#ffb06b", "X": "#fffec2",
}


# Hand-lettered station ID.
STATION = (
    "##....# ..###.. ######. ####### ######. #### ##...## .######",
    "###...# .#####. ##...## ##..... ##...## .##. ##...## ##.....",
    "####..# ##...## ##...## ##..... ##...## .##. ##...## ##.....",
    "##.##.# ##...## ######. ######. ######. .##. ##...## .#####.",
    "##..### ####### ##...## ##..... ##.##.. .##. ##...## .....##",
    "##...## ##...## ##...## ##..... ##..##. .##. ##...## .....##",
    "##...## ##...## ######. ####### ##...## #### .#####. ######.",
)


# Patches for the hinged lower bill and the eyelid. The resting pose is in CRANE.
BILLS = (
    (
        "obkk..........kkkkssWwwwWWkkkk..",
        "Wtank...kkvvvswwvwwwwskkkkk.....",
        "stttkkvvvvwwwwvsssnkkkk.....k...",
        "knkkWWWwwkksssnkkkkk....kkkkok..",
        "mknvvkkkkknksskkk...kkkkooWWk...",
        "knnskknnssskkk..kkkktvvokkkk....",
        "mnssssskkkk.kkkkttttoook........",
        "mkssRRR.kkkkstttooookkk.........",
        "kkmmkkkkssssooookkkk............",
        "kkkknsssaaookkkk................",
        "nknnaaaakkkk....................",
        "kkaakkkk.............R..........",
        "kkkk..........aa................",
        "k...............................",
    ),
    (
        "obkk..........kkkkssWwwwWWkkkk..",
        "Wtank...kkvvvswwvwwwwskkkkk.....",
        "stttkkvvvvwwwwvsssnkkkk.........",
        "knkkWWWwwkksssnkkkkk............",
        "mknvvkkkkknksskkk...............",
        "knnskknnssskkk..................",
        "mnssssskkkk..............kkkk...",
        "mksskkkcc.......kkkkkkkkkoWWok..",
        "kkmmRRRkkkkkkkkktttttvvookkkk...",
        "kkkkkkksssssstttoooooookk.......",
        "nknnnssaaaooooookkkkkkk.........",
        "kkaaaaakkkkkkkkk.....R..........",
        "kkkkkkk.......aa................",
        "k...............................",
    ),
    (
        "obkk..........kkkkssWwwwWWkkkk..",
        "Wtank...kkvvvswwvwwwwskkkkk.....",
        "stttkkvvvvwwwwvsssnkkkk.........",
        "knkkWWWwwkksssnkkkkk............",
        "mknvvkkkkknksskkk...............",
        "knnskknnssskkk..................",
        "mnssssskkkk.....................",
        "mksskkkd........................",
        "kkmmRRRccrr.....................",
        "kkkkkkkkkkkkkkk.................",
        "nknnnssssssssttkkkkkkkkkkkkk....",
        "kkaaaaaaaaooooottttttvoooWWok...",
        "kkkkkkkkkkkkkkkoooooookkkkkk....",
        "k..............kkkkkkk..........",
    ),
)

EYELIDS = (
    (
        "nnnnbbsskkkkkkkkmm",
        "nbbkkkkkkkkmmmmrrm",
        "bnnnbbbbmmrRRaXXRm",
        "bbbbbbsnkkkkkmmmmm",
        "bbbbsskbsvnnbbbbbb",
        "bbsskksvvwwtnnnkkk",
    ),
    (
        "nnnnbbsskkkkkkkkmm",
        "nbbkkkkkkkkkkkkkkk",
        "bnnnbbbkkkkkkkkkkk",
        "bbbbbbsnsstttsssnn",
        "bbbbsskbsvnnbbbbbb",
        "bbsskksvvwwtnnnkkk",
    ),
)


def _raster(canvas: tk.Canvas, sprite: tuple[str, ...], pixel: float,
            left: int = 0, top: int = 0) -> tk.PhotoImage:
    """Use the same sunset and scan lines for the still portrait and moving parts."""
    width, height = len(sprite[0]), len(sprite)
    center = (len(CRANE) - 1) / 2
    scanline = bytes(i * 79 // 100 for i in range(256))
    rows = []
    for j, row in enumerate(sprite, top):
        colors = []
        for i, mark in enumerate(row, left):
            if mark != ".":
                colors.append(PALETTE[mark])
                continue
            radius = hypot(i - center, j - center)
            # Fixed grain keeps the sky still between the moving halves of the bill.
            grain = (i * 7 + j * 13 + i * j) % 11
            if radius < 30:
                band = j // 6
                rim = 24 if radius > 29 else 0
                red = min(255, 252 - 2 * band * band + grain + rim)
                green = max(12, 148 - 17 * band) + grain + rim
                colors.append(f"#{red:02x}{green:02x}{46 + grain:02x}")
            elif 32 <= radius < 33:
                colors.append("#d34a3c")
            else:
                glow = max(0, int(248 - radius * 5))
                colors.append(f"#{16 + glow + grain:02x}{10 + grain:02x}{27 + grain:02x}")
        line = bytes.fromhex("".join(color[1:] for color in colors))
        rows.extend((line, line.translate(scanline)))
    ppm = f"P6\n{width} {2 * height}\n255\n".encode() + b"".join(rows)
    tile = tk.PhotoImage(master=canvas, data=ppm, format="PPM")
    # Half steps keep the portrait proportional at 125% and 175% desktop scaling.
    if pixel % 2 == 0:
        return tile.zoom(int(pixel), int(pixel / 2))
    return tile.zoom(int(pixel * 2)).subsample(2, 4)


class _Feature:
    """Swap small pre-rendered frames. Frame zero reveals the resting portrait."""

    def __init__(self, canvas: tk.Canvas, x: int, y: int, pixel: float, left: int, top: int,
                 poses: tuple[tuple[str, ...], ...], tag: str) -> None:
        self.canvas = canvas
        self.frames = [""] + [_raster(canvas, pose, pixel, left, top) for pose in poses]
        self.item = canvas.create_image(x + left * pixel, y + top * pixel, anchor="nw", tags=tag)
        self.frame = 0

    def show(self, frame: int) -> None:
        if self.frame != frame:
            self.canvas.itemconfigure(self.item, image=self.frames[frame])
            self.frame = frame


def portrait(canvas: tk.Canvas, x: int, y: int, pixel: float) -> tk.PhotoImage:
    """Backlight the crane with a red sun on a grainy screen."""
    image = _raster(canvas, CRANE, pixel)
    canvas.create_image(x, y, anchor="nw", image=image, tags="portrait")
    side = image.width()
    rng = random.Random(24)
    # Confine the static to the edges of the feed.
    for _ in range(13):
        edge = rng.choice([0, side])
        offset = rng.randrange(1, 7) * pixel
        top = y + rng.randrange(side)
        canvas.create_line(x + edge, top, x + abs(edge - offset), top,
                           fill=rng.choice(["#d33a32", "#5a2222", "#1e171a"]))
    # Nineteen marks for the groups of spirits in entry 24 of The Goetia.
    cx, cy = x + side / 2, y + side / 2
    for index in range(RING_MARKS):
        angle = tau * (index + 0.5) / RING_MARKS
        dx, dy = sin(angle) * pixel, -cos(angle) * pixel
        canvas.create_line(cx + 35.6 * dx, cy + 35.6 * dy, cx + 37.5 * dx, cy + 37.5 * dy,
                           width=max(1, pixel * 0.74), fill=SILVER, tags="ring")
    for dx in (0, side - 1):
        for dy in (0, side - 1):
            a, b = x + dx, y + dy
            arm = 4 * pixel
            canvas.create_line(a, b + (arm if dy == 0 else -arm), a, b,
                               a + (arm if dx == 0 else -arm), b, fill="#e9c5a6")
    return image


def draw_badge(canvas: tk.Canvas, label: str, px: Callable[[int], int]) -> str:
    """Keep the verdict in the same corner while playback changes state."""
    accent, icon = BADGES.get(label, BADGES["NO TIP"])
    for start, end in ((0, 170), (174, 180), (184, 187)):
        canvas.create_polygon(px(start), 0, px(end), 0, px(end - 16), px(36),
                              px(max(0, start - 16)), px(36), fill=accent)
    for row, line in enumerate(icon):
        for run in re.finditer("#+", line):
            canvas.create_rectangle(px(14 + 2 * run.start()), px(7 + 2 * row),
                                    px(14 + 2 * run.end()), px(9 + 2 * row), fill=INK, width=0)
    canvas.create_text(px(49), px(18), anchor="w", text=label, fill=INK,
                       font=("Consolas", -px(17), "bold"))
    return accent


def station_id(canvas: tk.Canvas, x: int, y: int, pixel: int, right: int, accent: str) -> None:
    """Give the lettering a slight split between the colour channels."""
    for offset, color in ((-1, "#327477"), (2, "#b32829"), (0, BONE)):
        for row, line in enumerate(STATION):
            left = x + offset + (2 if row == 4 else 0)
            top = y + row * pixel
            for run in re.finditer("#+", line):
                canvas.create_rectangle(left + run.start() * pixel, top,
                                        left + run.end() * pixel, top + pixel, fill=color, width=0)
    end = x + len(STATION[0]) * pixel
    for row in range(1, len(STATION)):
        top = y + row * pixel - 1
        canvas.create_line(x, top, end, top, fill=INK, stipple="gray50")

    # A small, fixed waveform drawn beside the station name.
    trace = (1, 1, 2, 1, 3, 5, 2, 4, 7, 3, 6, 9, 5, 2, 4, 2, 1, 2, 1, 1, 3, 2, 1, 1, 1)
    middle = y + 3.5 * pixel
    gap = (right - end - 5 * pixel) / len(trace)
    for i, level in enumerate(reversed(trace)):
        a = right - (i + 0.5) * gap
        amplitude = level * pixel / 2.5
        canvas.create_line(a, middle - amplitude, a, middle + amplitude,
                           width=max(1, gap / 2), fill=accent)


class BroadcastAlert(tk.Toplevel):
    def __init__(self, root: tk.Tk, tip: str, *, label: str) -> None:
        super().__init__(root, bg=INK)
        self.timer: str | None = None
        self.withdraw()
        self.overrideredirect(True)
        self.attributes("-topmost", True)
        self.bind("<Escape>", lambda _: self.destroy())
        test_cue = label == "TEST CUE"
        if not test_cue:
            self.bind("<Button-1>", lambda _: self.destroy())
        scale = min(root.winfo_fpixels("1i") / 96, (root.winfo_screenwidth() - 32) / ALERT_WIDTH)

        def px(value: int) -> int:
            return round(value * scale)

        width, pad, top = px(ALERT_WIDTH), px(15), px(49)
        pixel = max(2, px(3))
        portrait_pixel = max(2, px(4)) / 2
        side = int(len(CRANE) * portrait_pixel)
        left = pad + side + px(18)
        right = width - pad
        mono = ("Consolas", -px(13), "bold")
        canvas = self.canvas = tk.Canvas(self, bg=INK, highlightthickness=0, width=width)
        canvas.pack()
        if not test_cue:
            canvas.configure(cursor="hand2")

        # Keep the timecode and controls clear of the moving part of the signal.
        canvas.create_rectangle(0, 0, width, px(36), fill="#1d1c1d", width=0)
        self.accent = draw_badge(canvas, label, px)
        self.indicator = canvas.create_polygon(px(204), px(12), px(204), px(24), px(214), px(18), fill=MUTED)
        self.mode = canvas.create_text(px(221), px(18), anchor="w", text="", fill=MUTED, font=mono)
        canvas.create_line(px(272), px(11), px(272), px(25), fill="#5d5452")
        canvas.create_text(px(291), px(18), anchor="w", text="CH 24", fill=MUTED, font=mono)
        self.counter = canvas.create_text(right - (px(37) if test_cue else 0), px(18), anchor="e", font=mono,
                                          text="00:00:00", fill=MUTED)

        station_id(canvas, left, top + px(4), pixel, right, self.accent)
        message = tip or "New feedback is ready."
        preview = " ".join(message.split())
        if len(preview) > 150:
            boundary = preview.rfind(" ", 125, 150)
            preview = preview[:boundary if boundary != -1 else 149].rstrip() + "…"
        body = canvas.create_text(left, top + len(STATION) * pixel + px(15), anchor="nw",
                                  width=right - left, text=preview, fill=BONE,
                                  font=("Segoe UI", -px(15)))
        bottom = max(top + side, canvas.bbox(body)[3] + px(47))
        height = bottom + pad
        canvas.configure(height=height)
        canvas.create_rectangle(0, 0, width - 1, height - 1, outline="#5f5752")
        face_top = top + (bottom - top - side) // 2
        self.face = portrait(canvas, pad, face_top, portrait_pixel)
        self.bill = _Feature(canvas, pad, face_top, portrait_pixel, 44, 18, BILLS, "bill")
        self.lids = _Feature(canvas, pad, face_top, portrait_pixel, 26, 22, EYELIDS, "lids")
        self.started: float | None = None
        self.motion: SpeechMotion | None = None
        self.duration = float(ALERT_SECONDS)
        self.ring = canvas.find_withtag("ring")
        self.lit_mark = None

        edge = right
        if test_cue:
            close = tk.Button(self, text="×", command=self.destroy, font=("Arial", -px(19)),
                              fg=BONE, bg="#1d1c1d", activebackground="#753333", activeforeground=BONE,
                              relief="flat", bd=0, highlightthickness=0, cursor="hand2")
            canvas.create_window(right - px(4), px(18), window=close, width=px(26), height=px(26))
            button_width = (right - left - 2 * px(7)) // 3
            dismiss = tk.Button(self, text="DISMISS", command=self.destroy, font=("Consolas", -px(12), "bold"),
                                fg=INK, bg=self.accent, activeforeground=INK, activebackground=BONE,
                                relief="flat", bd=0, highlightthickness=0, cursor="hand2")
            canvas.create_window(right, bottom, window=dismiss, anchor="se", width=button_width, height=px(31))
            edge -= button_width + px(7)

        self.meter: list[int] = []
        canvas.create_rectangle(left, bottom - px(31), edge, bottom, fill="#211c29", width=0)
        canvas.create_text(left + px(11), bottom - px(16), anchor="w", text="LEVEL", fill=self.accent, font=mono)
        start = left + px(62)
        step = (edge - px(10) - start) / 15
        for i in range(15):
            self.meter.append(canvas.create_rectangle(
                start + i * step, bottom - px(23), start + (i + 1) * step - px(2),
                bottom - px(8), fill=METER_OFF, width=0))

        self.bar = canvas.create_rectangle(0, height - px(3), width, height, fill=self.accent, width=0)
        self.tracking = canvas.create_line(0, 0, 0, 0, fill="#d68873", stipple="gray25")
        self.width, self.height = width, height
        self.right_margin, self.bottom_margin, self.gap = px(24), px(64), px(12)
        self.visible = False

    def stack(self, offset: int) -> int:
        """Reserve space from the bottom up before showing an alert."""
        y = self.winfo_screenheight() - self.bottom_margin - offset - self.height
        if offset and y < self.gap:
            return offset
        x = max(0, self.winfo_screenwidth() - self.width - self.right_margin)
        self.geometry(f"{self.width}x{self.height}+{x}+{max(0, y)}")
        return offset + self.height + self.gap

    def _reveal(self) -> None:
        if self.visible:
            return
        self.visible = True
        self.next_blink = time.monotonic() + random.uniform(2.5, 5.0)
        self.tick()
        self.deiconify()

    def show_next(self) -> None:
        """Let the reader see the next tip without starting its playback clock."""
        if not self.visible:
            self.canvas.itemconfigure(self.mode, text="NEXT")
            self._reveal()

    def sync_speech(self, track: SpeechMotion) -> None:
        if self.started is None:
            self.started = track.started
            self.canvas.itemconfigure(self.indicator, fill=self.accent)
            self.canvas.itemconfigure(self.mode, text="PLAY", fill=self.accent)
        self.motion = track
        self.duration = max(ALERT_SECONDS, track.started - self.started + len(track.frames) * track.interval + 0.35)
        if self.visible and self.timer is not None:
            # Switch from the slower idle blink timer on the first spoken frame.
            self.after_cancel(self.timer)
            self.tick()
        else:
            self._reveal()

    def show_level(self, level: int) -> None:
        if self.bill.frame == level:
            return
        self.bill.show(level)
        for i, bar in enumerate(self.meter):
            self.canvas.itemconfigure(bar, fill=self.accent if i < level * 5 else METER_OFF)

    def finish_playback(self, failed: bool) -> None:
        self.motion = None
        self.show_level(0)
        now = time.monotonic()
        if self.started is None:
            self.started = now  # Keep the text available if synthesis failed.
        self.duration = max(ALERT_SECONDS, now - self.started + 0.35)
        self.canvas.itemconfigure(self.indicator, fill=MUTED)
        self.canvas.itemconfigure(self.mode, text="MUTE" if failed else "DONE", fill=MUTED)
        self._reveal()

    def destroy(self) -> None:
        if self.timer is not None:
            self.after_cancel(self.timer)
            self.timer = None
        super().destroy()

    def tick(self) -> None:
        now = time.monotonic()
        self.timer = self.after(15 if self.motion is not None else 40, self.tick)
        blink = now - self.next_blink
        if blink >= 0.18:
            self.next_blink = now + random.uniform(2.5, 5.0)
        if 0.04 <= blink < 0.13:
            self.lids.show(2)
        else:
            self.lids.show(int(0 <= blink < 0.18))
        if self.started is None:
            return
        if self.motion is not None:
            # Jump straight to the audible pose after a slow UI frame or a pause.
            self.show_level(self.motion.level_at(now))
        elapsed = now - self.started
        if elapsed >= self.duration and self.motion is None:
            self.destroy()
            return
        canvas = self.canvas
        progress = min(1.0, elapsed / self.duration)
        mark = self.ring[min(RING_MARKS - 1, int(progress * RING_MARKS))]
        if mark != self.lit_mark:
            if self.lit_mark is not None:
                canvas.itemconfigure(self.lit_mark, fill=SILVER)
            canvas.itemconfigure(mark, fill=self.accent)
            self.lit_mark = mark
        canvas.itemconfigure(self.counter, text=f"00:00:{int(elapsed):02d}")
        _, bar_top, _, height = canvas.coords(self.bar)
        canvas.coords(self.bar, 0, bar_top, int(canvas["width"]) * (1 - progress), height)
        left, top, right, bottom = canvas.bbox("portrait")
        y = top + (bottom - top) * (elapsed / 4 % 1)
        canvas.coords(self.tracking, left, y, right, y)
