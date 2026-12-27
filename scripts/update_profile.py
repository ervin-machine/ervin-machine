#!/usr/bin/env python3
"""Refresh the numbers on the profile README.

Reads public data from the GitHub API, redraws four SVG cards in assets/
(header, languages, momentum, trail) and updates the text between the
<!--name--> ... <!--/name--> markers in README.md. Standard library only.
"""
import datetime as dt
import html
import json
import os
import re
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
GLYPHS = json.loads((HERE / "glyphs.json").read_text())

BG, INK, MUTED, BLUE, TEAL, LINE = "#070B1A", "#EAF0FF", "#93A3CC", "#7EA2FF", "#5FD9C4", "#1D2950"
BAR_COLORS = [BLUE, TEAL, "#B79BFF"] + ["#DCE6FF"] * 3


# ---------------------------------------------------------------- GitHub API

def api(url, payload=None):
    request = urllib.request.Request(
        url,
        data=json.dumps(payload).encode() if payload else None,
        headers={
            "Authorization": f"Bearer {os.environ['GITHUB_TOKEN']}",
            "Accept": "application/vnd.github+json",
            "User-Agent": "profile-readme",
        },
    )
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.load(response)


def fetch(user):
    rest = os.environ.get("GITHUB_API_URL", "https://api.github.com")
    graphql = os.environ.get("GITHUB_GRAPHQL_URL", "https://api.github.com/graphql")

    repos, page = [], 1
    while True:
        batch = api(f"{rest}/users/{user}/repos?per_page=100&page={page}")
        repos += batch
        if len(batch) < 100:
            break
        page += 1
    repos = [r for r in repos if not r.get("private")]

    # Forks and this profile repo would misrepresent the language mix.
    own = [r for r in repos if not r["fork"] and r["name"].lower() != user.lower()]
    languages, counted = {}, 0
    for repo in own:
        sizes = api(f"{rest}/repos/{repo['full_name']}/languages")
        counted += bool(sizes)
        for name, size in sizes.items():
            languages[name] = languages.get(name, 0) + size

    query = """query($login: String!) { user(login: $login) { contributionsCollection {
      contributionCalendar { weeks { contributionDays { date contributionCount } } } } } }"""
    reply = api(graphql, {"query": query, "variables": {"login": user}})
    if reply.get("errors"):
        raise SystemExit(f"GitHub GraphQL error: {reply['errors']}")
    weeks = reply["data"]["user"]["contributionsCollection"]["contributionCalendar"]["weeks"]
    days = {d["date"]: d["contributionCount"] for w in weeks for d in w["contributionDays"]}

    return {"unit": "contribution", "repos": len(repos), "languages": languages,
            "language_repos": counted, "days": days}


# ------------------------------------------------------------------- drawing

def text(s, x, y, size, fill=INK, font="regular", anchor="start"):
    """Draw text as outlines, so it looks the same without the font installed."""
    glyphs = GLYPHS[font]
    k, advance = size / GLYPHS["units"], GLYPHS["advance"]
    x -= {"start": 0, "middle": 0.5, "end": 1}[anchor] * len(s) * advance * k
    paths = "".join(
        f'<path transform="translate({i * advance})" d="{glyphs.get(c, glyphs["?"])}"/>'
        for i, c in enumerate(s) if c != " ")
    return f'<g transform="translate({x:.1f} {y}) scale({k:.5f} {-k:.5f})" fill="{fill}">{paths}</g>'


def card(height, title, css, label, heading, body):
    w = 840
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {height}" width="{w}" height="{height}" role="img">'
        f"<title>{html.escape(title)}</title><style>{css}"
        ".dash{animation:dash 3s linear infinite}@keyframes dash{to{stroke-dashoffset:-36}}"
        "@media(prefers-reduced-motion:reduce){*{animation:none!important}}</style>"
        f'<rect x="1" y="1" width="{w - 2}" height="{height - 2}" rx="17" fill="{BG}" stroke="{LINE}" stroke-width="2"/>'
        + text(label, 36, 48, 16, MUTED) + text(heading, 36, 88, 28, INK, "bold")
        + f'<path class="dash" d="M36 114H804" stroke="{LINE}" stroke-width="2" stroke-dasharray="10 8"/>'
        + body + "</svg>\n")


def plural(n, word):
    return f"{n:,} {word}" + ("" if n == 1 else "s")


def header(stats):
    out = ""
    for i, (value, label) in enumerate(stats):
        x = 36 + i * 196
        out += (f'<circle class="bl" style="animation-delay:{i * .5}s" cx="{x + 5}" cy="390" r="4.5" fill="{TEAL}"/>'
                + text(label, x + 18, 396, 16, MUTED) + text(value, x, 440, 34, INK, "bold"))
    return (HERE / "header.template.svg").read_text().replace("{{STATS}}", out)


def languages_card(shares, repo_count):
    css = (".b{transform-origin:220px 0;animation:b 9s cubic-bezier(.2,.8,.2,1) infinite}"
           "@keyframes b{0%{transform:scaleX(0)}16%,94%{transform:none;opacity:1}100%{transform:none;opacity:0}}")
    body = ""
    for i, (name, share) in enumerate(shares):
        y = 140 + i * 36
        body += (text(name[:16], 36, y + 16, 19)
                 + f'<rect x="220" y="{y}" width="500" height="18" rx="4" fill="#101832"/>'
                 f'<rect class="b" style="animation-delay:{i * .12:.2f}s" x="220" y="{y}" width="{max(share * 5, 3):.0f}" height="18" rx="4" fill="{BAR_COLORS[i]}"/>'
                 + text(f"{share:.1f}%", 804, y + 16, 19, MUTED, anchor="end"))
    foot = 168 + len(shares) * 36
    body += text(f"Share of code by size in {plural(repo_count, 'public repo')}", 36, foot, 16, MUTED)
    title = "Languages: " + ", ".join(f"{n} {s:.1f}%" for n, s in shares)
    return card(foot + 24, title, css, "TECHNOLOGY SPECTRUM", "The tools behind the work", body), title


def momentum_card(days, today, unit):
    months = [((today.year * 12 + today.month - 1 - k) // 12, (today.month - 1 - k) % 12 + 1) for k in range(11, -1, -1)]
    values = [sum(n for d, n in days.items() if (d.year, d.month) == m) for m in months]
    top = max(values) or 1
    points = [(60 + i * 65.4, 300 - v * 140 / top) for i, v in enumerate(values)]
    line = "M" + "L".join(f"{x:.1f} {y:.1f}" for x, y in points)
    css = (".dr{animation:dr 10s linear infinite}@keyframes dr{0%{stroke-dashoffset:100}20%,100%{stroke-dashoffset:0}}"
           ".nd{transform-box:fill-box;transform-origin:50% 100%;animation:nd 10s infinite both}"
           "@keyframes nd{0%,8%,100%{transform:none}4%{transform:scale(1.35)}}"
           ".ar{animation:ar 10s infinite}@keyframes ar{0%,14%{opacity:0}24%,100%{opacity:.55}}")
    body = (f'<path d="M36 300H804" stroke="{LINE}" stroke-width="2"/>'
            f'<path d="{line}" fill="none" stroke="#2C3E78" stroke-width="3" stroke-linejoin="round"/>'
            f'<path class="ar" d="{line}L{points[-1][0]:.1f} 300L60 300Z" fill="#14305A" opacity=".55"/>'
            f'<path class="dr" pathLength="100" stroke-dasharray="100" d="{line}" fill="none" stroke="{BLUE}" stroke-width="4" stroke-linejoin="round" stroke-linecap="round"/>')
    for i, ((x, y), (_, month), value) in enumerate(zip(points, months, values)):
        body += text("JFMAMJJASOND"[month - 1], x, 328, 17, MUTED, anchor="middle")
        if value:
            body += (f'<g class="nd" style="animation-delay:{i * .16:.2f}s"><circle cx="{x:.1f}" cy="{y:.1f}" r="7" fill="{TEAL}"/>'
                     + text(str(value), x, round(y - 15, 1), 19, INK, "bold", "middle") + "</g>")
    title = f"{unit.capitalize()}s per month, last 12 months: " + ", ".join(map(str, values))
    return card(354, title, css, f"{unit.upper()}S PER MONTH, LAST 12", "Momentum, made visible", body), title


def trail_card(days, unit):
    first, busiest = min(days), max(days.values()) or 1
    sunday = first - dt.timedelta((first.weekday() + 1) % 7)
    dots = stars = ""
    for day, count in sorted(days.items()):
        week, row = divmod((day - sunday).days, 7)
        x, y = 44 + week * 14.4, 142 + row * 21
        if not count:
            dots += f"M{x - 1.3:.1f} {y - 1.3:.1f}h2.6v2.6h-2.6z"
            continue
        r = 4.5 + 4.5 * (count / busiest) ** 0.5
        a = r * 1.7
        stars += (f'<g class="tw" style="animation-delay:{week * .11:.2f}s"><path d="M{x:.1f} {y - a:.1f}Q{x:.1f} {y} {x + a:.1f} {y}Q{x:.1f} {y} {x:.1f} {y + a:.1f}'
                  f'Q{x:.1f} {y} {x - a:.1f} {y}Q{x:.1f} {y} {x:.1f} {y - a:.1f}Z" fill="{INK}"/><circle cx="{x:.1f}" cy="{y}" r="{r * .62:.1f}" fill="{TEAL}"/></g>')
    css = (".sc{animation:sc 7s linear infinite}@keyframes sc{0%{transform:none;opacity:0}5%{opacity:.7}"
           "83%{transform:translateX(770px);opacity:.7}84%,100%{transform:translateX(770px);opacity:0}}"
           ".tw{transform-box:fill-box;transform-origin:center;animation:tw 7s infinite}"
           "@keyframes tw{0%{transform:scale(1)}3%{transform:scale(1.9)}14%,100%{transform:scale(1)}}")
    summary = f"{plural(sum(days.values()), unit)} on {plural(sum(1 for n in days.values() if n), 'day')}"
    body = (f'<rect class="sc" x="30" y="128" width="3" height="150" fill="{BLUE}" opacity=".7"/><path d="{dots}" fill="#4A5A8C"/>{stars}'
            + text(f"{summary}. Bigger stars mark busier days.", 36, 320, 18, MUTED))
    return card(346, f"{summary} in the last 12 months", css, "LAST 12 MONTHS", f"Every {unit} leaves a trace", body), f"{summary} in the last 12 months"


# -------------------------------------------------------------------- output

def render(data, root=ROOT):
    days = {dt.date.fromisoformat(d): n for d, n in data["days"].items()}
    today, unit = max(days), data["unit"]
    total, active = sum(days.values()), sum(1 for n in days.values() if n)
    size = sum(data["languages"].values()) or 1
    shares = sorted(((n, s * 100 / size) for n, s in data["languages"].items()), key=lambda p: -p[1])[:6]
    top_name, top_share = shares[0] if shares else ("Code", 0)

    langs, langs_alt = languages_card(shares, data["language_repos"])
    momentum, momentum_alt = momentum_card(days, today, unit)
    trail, trail_alt = trail_card(days, unit)
    files = {
        "header": header([(f"{data['repos']:,}", "PUBLIC REPOS"), (f"{total:,}", f"{unit.upper()}S"),
                          (str(active), "ACTIVE DAYS"), (f"{top_share:.0f}%", top_name.upper()[:14])]),
        "languages": langs, "momentum": momentum, "trail": trail,
    }
    header_alt = (f"Ervin, @ervin-machine. {plural(data['repos'], 'public repo')}, {plural(total, unit)} "
                  f"on {plural(active, 'day')} in the last year, {top_share:.0f}% {top_name}.")

    def img(name, alt):
        return f'<img src="./assets/{name}.svg" width="100%" alt="{html.escape(alt)}">'

    blocks = {
        "header": img("header", header_alt),
        "stats": (f"\n`{today:%B %Y}`\n\n**{data['repos']:,}** public repos<br>\n**{total:,}** {unit}s in 12 months<br>\n"
                  f"**{active}** active days\n").replace(f"`{today:%B %Y}`", f"`{today:%B %Y}`".upper()),
        "languages": img("languages", langs_alt),
        "momentum": img("momentum", momentum_alt),
        "trail": img("trail", trail_alt),
    }
    readme = root / "README.md"
    page = readme.read_text(encoding="utf-8")
    for name, block in blocks.items():
        page = re.sub(rf"(<!--{name}-->).*?(<!--/{name}-->)", lambda m: m[1] + block + m[2], page, flags=re.S)

    # Everything is built before anything is written, so a failure changes nothing.
    for name, svg in files.items():
        (root / "assets" / f"{name}.svg").write_text(svg, encoding="utf-8")
    readme.write_text(page, encoding="utf-8")
    print(header_alt)


if __name__ == "__main__":
    render(fetch(os.environ["GITHUB_REPOSITORY_OWNER"]))
