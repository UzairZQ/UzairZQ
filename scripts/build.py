#!/usr/bin/env python3
"""Builds the SVG components of this profile README.

Every component comes in a dark and a light version, with subsets of the
fonts in scripts/fonts embedded, so it looks the same on every machine.
The hero and the activity chart read the contribution calendar from the
GitHub GraphQL API. The daily workflow in .github/workflows runs this file.

    pip install fonttools brotli
    GITHUB_TOKEN=... python scripts/build.py
    python scripts/build.py --calendar calendar.json   # offline, from a saved reply
"""

from __future__ import annotations

import argparse
import base64
import datetime as dt
import io
import json
import os
import subprocess
import urllib.request
from functools import lru_cache
from pathlib import Path
from xml.sax.saxutils import escape

from fontTools import subset
from fontTools.ttLib import TTFont
from fontTools.varLib import instancer

ROOT = Path(__file__).resolve().parent.parent
FONTS = ROOT / "scripts" / "fonts"
ASSETS = ROOT / "assets"
LOGIN = "UzairZQ"

# ---------------------------------------------------------------- fonts

FACES = {
    "uz-display": ("BricolageGrotesque.ttf", {"wght": 700, "opsz": 72, "wdth": 100}),
    "uz-title": ("BricolageGrotesque.ttf", {"wght": 640, "opsz": 28, "wdth": 100}),
    "uz-sans": ("Geist.woff2", {"wght": 400}),
    "uz-sans-m": ("Geist.woff2", {"wght": 540}),
    "uz-mono": ("GeistMono.woff2", {"wght": 460}),
}
FALLBACK = {"uz-mono": "ui-monospace, monospace"}


@lru_cache(None)
def face(key: str) -> TTFont:
    file, axes = FACES[key]
    return instancer.instantiateVariableFont(TTFont(FONTS / file), axes)


@lru_cache(None)
def face_bytes(key: str) -> bytes:
    out = io.BytesIO()
    face(key).save(out)
    return out.getvalue()


def width(text: str, key: str, size: float, tracking: float = 0) -> float:
    font = face(key)
    cmap, hmtx, upm = font.getBestCmap(), font["hmtx"], font["head"].unitsPerEm
    units = sum(hmtx[cmap.get(ord(c), cmap[ord("?")])][0] for c in text)
    return units * size / upm + tracking * len(text)


def wrap(text: str, key: str, size: float, max_width: float) -> list[str]:
    lines, line = [], ""
    for word in text.split():
        trial = f"{line} {word}".strip()
        if line and width(trial, key, size) > max_width:
            lines.append(line)
            line = word
        else:
            line = trial
    return lines + [line] if line else lines


def font_css(usage: dict[str, set[str]]) -> str:
    rules = []
    for key, chars in sorted(usage.items()):
        font = TTFont(io.BytesIO(face_bytes(key)))
        options = subset.Options()
        options.flavor = "woff2"
        options.layout_features = ["kern", "liga", "calt", "tnum"]
        options.name_IDs = []
        subsetter = subset.Subsetter(options)
        subsetter.populate(text="".join(chars) + " ")
        subsetter.subset(font)
        out = io.BytesIO()
        font.flavor = "woff2"
        font.save(out)
        data = base64.b64encode(out.getvalue()).decode()
        rules.append(f"@font-face{{font-family:'{key}';src:url(data:font/woff2;base64,{data}) format('woff2')}}")
    return "".join(rules)


# ---------------------------------------------------------------- themes

THEMES = {
    "dark": {
        "card": "#0f141a", "panel": "#141a22", "line": "#242c37", "grid": "#1b222c",
        "ink": "#e8edf2", "ink2": "#9ba5b0", "ink3": "#5d6773", "accent": "#f5a524",
        "accent_soft": "#f5a52424", "chip": "#151b23", "logo": "#c9d1d9",
        "heat": ["#161c24", "#3d2b0e", "#73500f", "#b8780f", "#f5a524"],
    },
    "light": {
        "card": "#fbfaf8", "panel": "#f3f1ed", "line": "#e3dfd9", "grid": "#ebe7e1",
        "ink": "#14181f", "ink2": "#5a6270", "ink3": "#9aa0a9", "accent": "#c2410c",
        "accent_soft": "#c2410c1a", "chip": "#f1eee9", "logo": "#3b4250",
        "heat": ["#ece8e2", "#fbd7b5", "#f5a56a", "#e0702d", "#c2410c"],
    },
}

MOTION = (
    "@keyframes uz-pulse{0%,100%{opacity:1}50%{opacity:.35}}"
    "@keyframes uz-ring{from{r:4;opacity:.7}to{r:13;opacity:0}}"
    ".uz-pulse{animation:uz-pulse 2.4s ease-in-out infinite}"
    ".uz-ring{animation:uz-ring 2.4s ease-out infinite}"
    "@media (prefers-reduced-motion:reduce){*{animation:none!important}.uz-moving{display:none}}"
)


class Svg:
    def __init__(self, w: int, h: int, theme: str, label: str):
        self.w, self.h, self.t, self.label = w, h, THEMES[theme], label
        self.parts: list[str] = []
        self.usage: dict[str, set[str]] = {}

    def add(self, raw: str) -> None:
        self.parts.append(raw)

    def text(self, x, y, value, key, size, fill, anchor="start", tracking=0.0, attrs=""):
        self.usage.setdefault(key, set()).update(value)
        family = f"'{key}', {FALLBACK.get(key, 'system-ui, sans-serif')}"
        spacing = f' letter-spacing="{tracking}"' if tracking else ""
        self.add(
            f'<text x="{x:.1f}" y="{y:.1f}" font-family="{family}" font-size="{size}" fill="{fill}" '
            f'text-anchor="{anchor}"{spacing} {attrs}>{escape(value)}</text>'
        )

    def frame(self, x=0.5, y=0.5, w=None, h=None, r=16, fill=None):
        w = self.w - 1 if w is None else w
        h = self.h - 1 if h is None else h
        self.add(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{r}" fill="{fill or self.t["card"]}" stroke="{self.t["line"]}"/>')

    def icon(self, slug, x, y, size, color):
        path = ICONS[slug]["path"]
        self.add(f'<svg x="{x:.1f}" y="{y:.1f}" width="{size}" height="{size}" viewBox="0 0 24 24"><path d="{path}" fill="{color}"/></svg>')

    def render(self) -> str:
        style = font_css(self.usage) + MOTION
        return (
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{self.w}" height="{self.h}" viewBox="0 0 {self.w} {self.h}" '
            f'fill="none" role="img" aria-label="{escape(self.label)}"><title>{escape(self.label)}</title>'
            f"<style>{style}</style>{''.join(self.parts)}</svg>"
        )


ICONS = json.loads((ROOT / "scripts" / "icons.json").read_text())


def chip_width(label, slug=None, new=False, size=12.0, pad=10) -> float:
    return pad + (21 if slug else 0) + width(label, "uz-sans-m", size) + pad + (12 if new else 0)


def chip(s: Svg, x, y, label, slug=None, new=False, size=12.0, h=26, pad=10) -> float:
    """Draws a stack chip and returns its width."""
    t = s.t
    logo = 14
    w = chip_width(label, slug, new, size, pad)
    stroke = t["accent"] if new else t["line"]
    s.add(f'<rect x="{x + .5:.1f}" y="{y + .5:.1f}" width="{w - 1:.1f}" height="{h - 1}" rx="7" fill="{t["chip"]}" stroke="{stroke}" stroke-opacity="{.7 if new else 1}"/>')
    cx = x + pad
    if slug:
        s.icon(slug, cx, y + (h - logo) / 2, logo, t["logo"])
        cx += logo + 7
    s.text(cx, y + h / 2 + size * .36, label, "uz-sans-m", size, t["ink"])
    if new:
        s.add(f'<circle cx="{x + w - pad - 3:.1f}" cy="{y + h / 2:.1f}" r="3" fill="{t["accent"]}"/>')
    return w


def label(s: Svg, x, y, value, color=None, anchor="start", size=10.5):
    s.text(x, y, value.upper(), "uz-mono", size, color or s.t["ink3"], anchor, tracking=1.4)


# ---------------------------------------------------------------- data

QUERY = """query($login:String!){user(login:$login){contributionsCollection{
contributionCalendar{totalContributions weeks{contributionDays{date contributionCount}}}}}}"""


def load_calendar(path: str | None) -> dict:
    if path:
        reply = json.loads(Path(path).read_text())
    elif token := os.environ.get("GITHUB_TOKEN"):
        body = json.dumps({"query": QUERY, "variables": {"login": LOGIN}}).encode()
        request = urllib.request.Request(
            "https://api.github.com/graphql", body,
            {"Authorization": f"bearer {token}", "Content-Type": "application/json"},
        )
        reply = json.load(urllib.request.urlopen(request, timeout=30))
    else:
        out = subprocess.run(["gh", "api", "graphql", "-f", f"query={QUERY}", "-f", f"login={LOGIN}"],
                             check=True, capture_output=True, text=True).stdout
        reply = json.loads(out)
    return reply["data"]["user"]["contributionsCollection"]["contributionCalendar"]


def stats(calendar: dict) -> dict:
    days = [(dt.date.fromisoformat(d["date"]), d["contributionCount"])
            for w in calendar["weeks"] for d in w["contributionDays"]]
    longest = run = 0
    for _, n in days:
        run = run + 1 if n else 0
        longest = max(longest, run)
    months: dict[str, int] = {}
    for day, n in days:
        months[day.strftime("%b %Y")] = months.get(day.strftime("%b %Y"), 0) + n
    weekdays = [0] * 7
    for day, n in days:
        weekdays[day.weekday()] += n
    weekly = [sum(d["contributionCount"] for d in w["contributionDays"]) for w in calendar["weeks"]]
    return {
        "days": days,
        "total": calendar["totalContributions"],
        "active": sum(1 for _, n in days if n),
        "longest": longest,
        "busiest_month": max(months, key=months.get),
        "busiest_weekday": ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"][weekdays.index(max(weekdays))],
        "weekly": weekly,
        "updated": days[-1][0],
    }


# ---------------------------------------------------------------- components

def smooth(points: list[tuple[float, float]]) -> str:
    """A Catmull-Rom curve through the points, written as cubic Bezier segments."""
    d = f"M{points[0][0]:.1f} {points[0][1]:.1f}"
    for i in range(len(points) - 1):
        p0, p1, p2 = points[max(i - 1, 0)], points[i], points[i + 1]
        p3 = points[min(i + 2, len(points) - 1)]
        c1 = (p1[0] + (p2[0] - p0[0]) / 6, p1[1] + (p2[1] - p0[1]) / 6)
        c2 = (p2[0] - (p3[0] - p1[0]) / 6, p2[1] - (p3[1] - p1[1]) / 6)
        d += f" C{c1[0]:.1f} {c1[1]:.1f} {c2[0]:.1f} {c2[1]:.1f} {p2[0]:.1f} {p2[1]:.1f}"
    return d


def hero(theme: str, data: dict) -> str:
    s = Svg(840, 300, theme, "Uzair Zia Qureshi, software engineer in Frankfurt am Main")
    t = s.t
    s.frame()
    label(s, 36, 52, "Software engineer  ·  Frankfurt am Main, Germany", size=11)
    s.text(33, 116, "Uzair Zia Qureshi", "uz-display", 52, t["ink"], tracking=-1.2)
    s.text(36, 154, "I build Flutter apps and web stuff. At university,", "uz-sans", 17, t["ink2"])
    s.text(36, 178, "I learn how to make software that doesn't break.", "uz-sans", 17, t["ink2"])

    # Status lines.
    s.add(f'<circle class="uz-ring" cx="42" cy="229" r="4" fill="none" stroke="{t["accent"]}"/>')
    s.add(f'<circle cx="42" cy="229" r="4" fill="{t["accent"]}"/>')
    s.text(56, 234, "Werkstudent software developer at Abacus Neo", "uz-sans-m", 14, t["ink"])
    s.add(f'<circle cx="42" cy="257" r="3.5" fill="none" stroke="{t["ink3"]}" stroke-width="1.4"/>')
    s.text(56, 262, "MSc High Integrity Systems, Frankfurt University of Applied Sciences", "uz-sans", 14, t["ink2"])

    # Commits per week, as a scope trace.
    px, py, pw, ph = 568, 28, 244, 208
    s.frame(px, py, pw, ph, r=10, fill=t["panel"])
    for i in range(1, 8):
        x = px + pw * i / 8
        s.add(f'<line x1="{x:.1f}" y1="{py + 1}" x2="{x:.1f}" y2="{py + ph - 1}" stroke="{t["grid"]}"/>')
    for i in range(1, 6):
        y = py + ph * i / 6
        s.add(f'<line x1="{px + 1}" y1="{y:.1f}" x2="{px + pw - 1}" y2="{y:.1f}" stroke="{t["grid"]}"/>')
    weekly = data["weekly"][-52:]
    peak = max(weekly) or 1
    left, right, top, bottom = px + 14, px + pw - 14, py + 38, py + ph - 26
    # Square root, so a quiet week still lifts the line next to the busiest one.
    points = [(left + (right - left) * i / (len(weekly) - 1), bottom - (bottom - top) * (n / peak) ** .5) for i, n in enumerate(weekly)]
    path = smooth(points)
    area = path + f" L{right:.1f} {bottom:.1f} L{left:.1f} {bottom:.1f} Z"
    s.add(f'<defs><linearGradient id="uz-area" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="{t["accent"]}" stop-opacity=".28"/>'
          f'<stop offset="1" stop-color="{t["accent"]}" stop-opacity="0"/></linearGradient></defs>')
    s.add(f'<path d="{area}" fill="url(#uz-area)"/>')
    s.add(f'<path d="{path}" stroke="{t["accent"]}" stroke-width="1.8" stroke-linejoin="round" stroke-linecap="round" '
          f'id="uz-trace"/>')
    # A point of light runs along the trace. The trace itself is always visible.
    s.add(f'<circle class="uz-moving" r="2.6" fill="{t["accent"]}" opacity=".95"><animateMotion dur="7s" repeatCount="indefinite" '
          f'keyPoints="0;1" keyTimes="0;1" calcMode="linear"><mpath href="#uz-trace"/></animateMotion></circle>')
    ex, ey = points[-1]
    s.add(f'<circle class="uz-ring" cx="{ex:.1f}" cy="{ey:.1f}" r="4" fill="none" stroke="{t["accent"]}"/>')
    s.add(f'<circle cx="{ex:.1f}" cy="{ey:.1f}" r="3" fill="{t["accent"]}"/>')
    label(s, px + 14, py + 22, "Weekly activity", size=9.5)
    label(s, px + pw - 14, py + 22, f"peak {peak}", anchor="end", size=9.5)
    label(s, px + 14, py + ph - 10, "12 months ago", size=9)
    label(s, px + pw - 14, py + ph - 10, "now", anchor="end", size=9)
    label(s, px + pw, 262, "50.11°N  8.68°E", anchor="end", size=10)
    return s.render()


NOW = [
    ("Work", "Abacus Neo", "Werkstudent. I automate things with Python and AI.", "since Sep 2026"),
    ("Study", "Frankfurt UAS", "MSc High Integrity Systems. Software that isn't allowed to fail.", "since Apr 2025"),
    ("Building", "Micro Pharma", "An invoicing dashboard and a field app for my dad's company.", "since Nov 2026"),
    ("Learning", "German", "B1 today, B2 by the end of 2027. Der, die and das are still winning.", "every day"),
]


def now_strip(theme: str) -> str:
    s = Svg(840, 184, theme, "What I am doing now: work, study, building and learning")
    t = s.t
    s.frame()
    cell = 840 / len(NOW)
    for i, (kind, title, line, meta) in enumerate(NOW):
        x = i * cell + 26
        if i:
            s.add(f'<line x1="{i * cell:.1f}" y1="24" x2="{i * cell:.1f}" y2="160" stroke="{t["line"]}"/>')
        label(s, x, 42, kind, t["accent"])
        s.text(x, 74, title, "uz-title", 21, t["ink"], tracking=-.3)
        for j, part in enumerate(wrap(line, "uz-sans", 13, cell - 50)[:3]):
            s.text(x, 100 + j * 19, part, "uz-sans", 13, t["ink2"])
        label(s, x, 162, meta, size=10)
    return s.render()


PROJECTS = [
    {
        "slug": "micro-pharma", "name": "Micro Pharma", "kind": "Web dashboard · private",
        "about": "Admin dashboard for a pharmaceutical distributor. It replaces a VB6 invoicing system and handles digital invoicing for FBR, the tax authority in Pakistan.",
        "facts": ["Modular monolith with a hexagonal core", "424 unit tests, layer rules in lint"],
        "stack": [("nextdotjs", "Next.js"), ("supabase", "Supabase"), ("drizzle", "Drizzle"), ("docker", "Docker")],
    },
    {
        "slug": "microsync", "name": "MicroSync", "kind": "Android app · private",
        "about": "The field app for the same company's sales reps: day plans, call reports, order booking and live location for the admin.",
        "facts": ["Started as my BSc project in 2023", "Rebuilt in 2026 as MVVM on Supabase"],
        "stack": [("flutter", "Flutter"), ("dart", "Dart"), ("supabase", "Supabase"), ("githubactions", "Actions")],
    },
    {
        "slug": "careeros", "name": "CareerOS", "kind": "Web app · open source",
        "about": "Job-search dashboard for international students in Germany. It tracks applications, CV evidence and work hours against the student work limits.",
        "facts": ["Row-level security on every table", "AI keys encrypted with AES-256-GCM"],
        "stack": [("nextdotjs", "Next.js"), ("supabase", "Supabase"), ("zod", "Zod"), ("vitest", "Vitest")],
    },
    {
        "slug": "contextshift", "name": "ContextShift", "kind": "Flutter app · open source",
        "about": "An offline-first life OS that runs Google's Gemma model on your phone. No server, no cloud, and your data never leaves the device.",
        "facts": ["On-device inference with flutter_gemma", "Typed local storage with Drift"],
        "stack": [("flutter", "Flutter"), ("dart", "Dart"), ("sqlite", "SQLite"), ("google", "Gemma")],
    },
    {
        "slug": "symsync", "name": "SymSync", "kind": "Flutter app · open source",
        "about": "Shows the activity of the left and right upper trapezius muscles live, from two EMG sensors over Bluetooth Low Energy.",
        "facts": ["Kotlin bridge for the sensor stream", "Study with 12 people, NASA-TLX and SUS"],
        "stack": [("flutter", "Flutter"), ("kotlin", "Kotlin"), ("bluetooth", "BLE")],
    },
    {
        "slug": "chainpay", "name": "ChainPay", "kind": "Flutter app · open source",
        "about": "A non-custodial crypto wallet prototype with BIP39 seed phrases and biometric unlock.",
        "facts": ["BLoC with clean architecture", "CI on GitHub Actions, Crashlytics"],
        "stack": [("flutter", "Flutter"), ("dart", "Dart"), ("firebase", "Firebase"), ("githubactions", "Actions")],
    },
]


def project_card(theme: str, index: int, p: dict) -> str:
    s = Svg(410, 250, theme, f"{p['name']}: {p['about']}")
    t = s.t
    s.frame()
    label(s, 24, 38, f"{index:02d}", t["accent"])
    label(s, 386, 38, p["kind"], anchor="end")
    s.text(23, 76, p["name"], "uz-title", 25, t["ink"], tracking=-.4)
    for j, part in enumerate(wrap(p["about"], "uz-sans", 13.5, 362)[:3]):
        s.text(24, 103 + j * 20, part, "uz-sans", 13.5, t["ink2"])
    for j, fact in enumerate(p["facts"]):
        y = 176 + j * 19
        s.add(f'<rect x="24" y="{y - 7.5}" width="5" height="5" fill="{t["accent"]}"/>')
        s.text(37, y, fact, "uz-mono", 11.5, t["ink"])
    x = 24
    for slug, name in p["stack"]:
        if x + chip_width(name, slug, size=11, pad=8) > 386:
            raise ValueError(f"{p['name']}: the stack chips do not fit on the card")
        x += chip(s, x, 206, name, slug, size=11, h=24, pad=8) + 5
    return s.render()


STACK = [
    ("Languages", [("dart", "Dart", 0), ("typescript", "TypeScript", 1), ("python", "Python", 0), ("kotlin", "Kotlin", 0),
                   ("openjdk", "Java", 0), ("postgresql", "SQL", 0)]),
    ("Mobile", [("flutter", "Flutter", 0), (None, "MVVM and Provider", 0), (None, "BLoC", 0), ("sqlite", "Drift", 0),
                ("bluetooth", "Bluetooth LE", 0), ("google", "Google Maps", 0)]),
    ("Web", [("nextdotjs", "Next.js", 1), ("react", "React", 1), ("tailwindcss", "Tailwind CSS", 1), ("zod", "Zod", 1),
             (None, "Hexagonal architecture", 1)]),
    ("Data", [("supabase", "Supabase", 1), ("postgresql", "PostgreSQL", 1), ("drizzle", "Drizzle ORM", 1),
              ("firebase", "Firebase", 0), ("sqlite", "SQLite", 0)]),
    ("Testing", [("vitest", "Vitest", 1), (None, "Playwright", 1), ("flutter", "flutter_test", 0), ("junit5", "JUnit", 0),
                 ("eslint", "ESLint boundaries", 1)]),
    ("Delivery", [("docker", "Docker", 0), ("githubactions", "GitHub Actions", 0), ("vercel", "Vercel", 1),
                  ("pnpm", "pnpm", 1), ("turborepo", "Turborepo", 1)]),
    ("AI", [("google", "Gemma on device", 0), ("python", "Python automation", 1), ("claude", "Claude Code", 1)]),
]


def stack(theme: str) -> str:
    rows, x0, right = [], 168, 812
    for name, items in STACK:  # Lay out first, so the height fits.
        lines, line, x = [], [], x0
        for item in items:
            w = chip_width(item[1], item[0], bool(item[2]), 12.5)
            if line and x + w > right:
                lines.append(line)
                line, x = [], x0
            line.append(item)
            x += w + 8
        rows.append((name, lines + [line]))
    height = 64 + sum(len(lines) * 36 + 12 for _, lines in rows) + 14
    s = Svg(840, height, theme, "Tech stack, with the tools I learned in 2026 marked")
    t = s.t
    s.frame()
    s.add(f'<circle cx="{812 - width("LEARNED IN 2026", "uz-mono", 10, 1.4) - 14:.1f}" cy="37" r="3.5" fill="{t["accent"]}"/>')
    label(s, 812, 41, "Learned in 2026", anchor="end", size=10)
    label(s, 28, 41, "What I use", size=10)
    y = 64
    for i, (name, lines) in enumerate(rows):
        if i:
            s.add(f'<line x1="28" y1="{y - 6:.1f}" x2="812" y2="{y - 6:.1f}" stroke="{t["grid"]}"/>')
        label(s, 28, y + 22, name, size=10.5)
        for line in lines:
            x = x0
            for slug, text, new in line:
                x += chip(s, x, y + 5, text, slug, bool(new), size=12.5, h=28) + 8
            y += 36
        y += 12
    return s.render()


def activity(theme: str, data: dict) -> str:
    s = Svg(840, 262, theme, f"{data['total']} contributions in the last 12 months")
    t = s.t
    s.frame()
    label(s, 28, 42, "Contributions, last 12 months", size=10.5)
    s.text(26, 92, f"{data['total']:,}", "uz-display", 46, t["ink"], tracking=-1)
    numbers = [("Active days", str(data["active"])), ("Longest streak", f"{data['longest']} days"),
               ("Busiest month", data["busiest_month"]), ("Busiest day", data["busiest_weekday"])]
    for i, (name, value) in enumerate(numbers):
        x = 300 + i * 132
        label(s, x, 58, name, size=9.5)
        s.text(x, 86, value, "uz-title", 19, t["ink"], tracking=-.2)

    days = data["days"]
    first = days[0][0]
    start = first - dt.timedelta(days=(first.weekday() + 1) % 7)  # Columns start on Sunday.
    columns = (days[-1][0] - start).days // 7 + 1
    pitch = (812 - 28) / columns
    gap, x0, y0 = 3, 28, 132
    cell = round(pitch - gap, 2)
    peak = max(n for _, n in days) or 1
    month_seen = set()
    for day, n in days:
        col, row = (day - start).days // 7, (day.weekday() + 1) % 7
        x, y = x0 + col * pitch, y0 + row * (cell + gap)
        level = 0 if n == 0 else min(4, 1 + int(3.999 * (n / peak) ** .5))
        s.add(f'<rect x="{x:.1f}" y="{y:.1f}" width="{cell}" '
              f'height="{cell}" rx="2.5" fill="{t["heat"][level]}"><title>{n} on {day:%d %b %Y}</title></rect>')
        key = day.strftime("%b")
        if day.day <= 7 and row == 0 and key not in month_seen and col < 52:
            month_seen.add(key)
            label(s, x, y0 - 10, key, size=9)
    legend_x = 812 - 5 * pitch - 34
    label(s, legend_x - 8, 248, "Less", anchor="end", size=9)
    for i, color in enumerate(t["heat"]):
        s.add(f'<rect x="{legend_x + i * pitch:.1f}" y="239" width="{cell}" height="{cell}" rx="2.5" fill="{color}"/>')
    label(s, 812, 248, "More", anchor="end", size=9)
    label(s, 28, 248, f"Updated {data['updated']:%d %b %Y} by a GitHub Action", size=9)
    return s.render()


TIMELINE = [
    ("2022", "First Flutter app", "A point-of-sale app. It worked!"),
    ("Jul 2023", "BSc final-year project", "MicroSync, for my dad's pharma company"),
    ("2024", "Flutter in depth", "BLoC, GetX, REST and the Gemini API"),
    ("Apr 2025", "MSc in Frankfurt", "High Integrity Systems at Frankfurt UAS"),
    ("Nov 2025", "CI/CD and Docker", "GitHub Actions for Python, Go and JS"),
    ("Jul 2026", "CareerOS and SymSync", "Next.js, Supabase and a BLE user study"),
    ("Sep 2026", "Werkstudent at Abacus Neo", "Python, AI and automation"),
    ("Nov 2026", "Micro Pharma platform", "Web dashboard and the MicroSync rebuild"),
]


def timeline(theme: str) -> str:
    s = Svg(840, 300, theme, "How I got here, from 2022 to now")
    t = s.t
    s.frame()
    axis, left, right = 150, 64, 776
    s.add(f'<line x1="28" y1="{axis}" x2="812" y2="{axis}" stroke="{t["line"]}" stroke-width="1.5"/>')
    step = (right - left) / (len(TIMELINE) - 1)
    for i, (when, title, sub) in enumerate(TIMELINE):
        x = left + i * step
        up = i % 2 == 0
        last = i == len(TIMELINE) - 1
        tip = axis - 26 if up else axis + 26
        s.add(f'<line x1="{x:.1f}" y1="{axis}" x2="{x:.1f}" y2="{tip}" stroke="{t["line"]}"/>')
        if last:
            s.add(f'<circle class="uz-ring" cx="{x:.1f}" cy="{axis}" r="4" fill="none" stroke="{t["accent"]}"/>')
        s.add(f'<circle cx="{x:.1f}" cy="{axis}" r="{5 if last else 4}" fill="{t["accent"] if last else t["card"]}" '
              f'stroke="{t["accent"]}" stroke-width="1.6"/>')
        lines = wrap(sub, "uz-sans", 11.5, 168)[:2]
        half = max([width(title, "uz-sans-m", 13.5)] + [width(line, "uz-sans", 11.5) for line in lines]) / 2
        anchor = "middle"
        tx = min(max(x, 28 + half), 812 - half)
        if up:
            base = tip - 12 - 17 * len(lines) - 20
        else:
            base = tip + 22
        label(s, tx, base, when, t["accent"], anchor, size=10)
        s.text(tx, base + 20, title, "uz-sans-m", 13.5, t["ink"], anchor)
        for j, part in enumerate(lines):
            s.text(tx, base + 38 + j * 16, part, "uz-sans", 11.5, t["ink2"], anchor)
    return s.render()


LINKS = [("portfolio", "uzairzia.dev"), ("linkedin", "LinkedIn"), ("email", "Email"), ("github", "All repositories")]


def link_pill(theme: str, text: str) -> str:
    w = int(width(text, "uz-sans-m", 13.5) + 64)
    s = Svg(w, 44, theme, text)
    t = s.t
    s.frame(r=12)
    s.text(18, 27, text, "uz-sans-m", 13.5, t["ink"])
    ax = w - 26
    s.add(f'<path d="M{ax} 27 L{ax + 8} 19 M{ax + 2.5} 19 H{ax + 8} V24.5" stroke="{t["accent"]}" '
          f'stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/>')
    return s.render()


# ---------------------------------------------------------------- main

def write(name: str, build) -> None:
    for theme in THEMES:
        (ASSETS / f"{name}-{theme}.svg").write_text(build(theme), encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--calendar", help="read the contribution calendar from this saved GraphQL reply")
    parser.add_argument("--only-activity", action="store_true", help="rebuild only the parts that read the calendar")
    args = parser.parse_args()
    ASSETS.mkdir(exist_ok=True)
    data = stats(load_calendar(args.calendar))
    write("hero", lambda th: hero(th, data))
    write("activity", lambda th: activity(th, data))
    if args.only_activity:
        return
    write("now", now_strip)
    write("stack", stack)
    write("timeline", timeline)
    for i, project in enumerate(PROJECTS, 1):
        write(f"card-{project['slug']}", lambda th, i=i, p=project: project_card(th, i, p))
    for slug, text in LINKS:
        write(f"link-{slug}", lambda th, text=text: link_pill(th, text))
    print(f"Built {len(list(ASSETS.glob('*.svg')))} SVG files from {data['total']} contributions.")


if __name__ == "__main__":
    main()

