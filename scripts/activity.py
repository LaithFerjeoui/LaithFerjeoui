"""Draws the contribution activity graph for the profile README, in the banner's palette, and the
badge with the overall number of contributions.

usage: python3 scripts/activity.py <username> <activity.svg> [<contributions-badge.svg>]

With GITHUB_TOKEN set (as in the workflow) it reads the contribution calendar from GitHub's GraphQL
API; without one it reads the public calendar on the user's GitHub page. Standard library only.
On any failure it exits without touching the existing files, so the README keeps the last good ones.
"""
import datetime as dt
import html
import json
import os
import re
import sys
import urllib.parse
import urllib.request

BG, INK, MUTED, GRID = '#07070a', '#fff3d6', '#8b949e', '#ffffff12'
LINE, GLOW, POINT = '#8fb4ff', '#8fb4ff', '#ffc874'
FONT = "ui-monospace,SFMono-Regular,'SF Mono',Menlo,Consolas,'Liberation Mono',monospace"
W, H = 1000, 250
LEFT, RIGHT, TOP, BOTTOM = 52, 28, 64, 40


def fetch(url, data=None, headers=None):
    req = urllib.request.Request(url, data=data, headers={'User-Agent': 'profile-activity-graph', **(headers or {})})
    with urllib.request.urlopen(req, timeout=30) as res:
        return res.read().decode('utf8')


def graphql(token, query, login):
    body = json.dumps({'query': query, 'variables': {'login': login}}).encode()
    data = json.loads(fetch('https://api.github.com/graphql', body, {'Authorization': f'bearer {token}', 'Content-Type': 'application/json'}))
    if data.get('errors'):
        raise RuntimeError(data['errors'][0].get('message', 'GraphQL error'))
    return data['data']['user']


def years_since(created):
    """(year, from, to) for every calendar year from the account's creation to today; GitHub counts a year at a time."""
    today = dt.date.today()
    for year in range(int(created[:4]), today.year + 1):
        end = min(dt.date(year, 12, 31), today)
        yield year, f'{year}-01-01', end.isoformat()


def from_api(login, token):
    """The last year's days, and the overall number of contributions since the account was made."""
    user = graphql(token, 'query($login:String!){user(login:$login){createdAt contributionsCollection{contributionCalendar{weeks{contributionDays{date contributionCount}}}}}}', login)
    weeks = user['contributionsCollection']['contributionCalendar']['weeks']
    days = [(d['date'], d['contributionCount']) for w in weeks for d in w['contributionDays']]
    years = ' '.join(f'y{y}:contributionsCollection(from:"{a}T00:00:00Z",to:"{b}T23:59:59Z"){{contributionCalendar{{totalContributions}}}}'
                     for y, a, b in years_since(user['createdAt']))
    per_year = graphql(token, f'query($login:String!){{user(login:$login){{{years}}}}}', login)
    return days, sum(v['contributionCalendar']['totalContributions'] for v in per_year.values())


def calendar_page(login, query='', least=300):
    """Day -> contributions from the public calendar on the user's GitHub page."""
    page = fetch(f'https://github.com/users/{login}/contributions{query}')
    dates = {cell: date for date, cell in re.findall(r'data-date="(\d{4}-\d\d-\d\d)"\s+id="([^"]+)"', page)}
    days = {}
    for cell, text in re.findall(r'<tool-tip[^>]*\bfor="([^"]+)"[^>]*>([^<]*)</tool-tip>', page):
        if cell in dates:
            m = re.match(r'\s*(\d+) contributions?', text)
            days[dates[cell]] = int(m.group(1)) if m else 0
    if len(days) < least:
        raise RuntimeError(f'could only read {len(days)} days from the public calendar')
    return days


def from_page(login):
    """The same as from_api, read from the public pages."""
    days = calendar_page(login)
    created = json.loads(fetch(f'https://api.github.com/users/{login}'))['created_at']
    overall = 0
    for year, a, b in years_since(created):
        overall += sum(c for d, c in calendar_page(login, f'?from={a}&to={b}', least=1).items() if d.startswith(str(year)))
    return sorted(days.items()), overall


def weekly(days):
    """Contributions per week (Sunday to Saturday, like GitHub's calendar), oldest first."""
    weeks = {}
    for date, count in days:
        d = dt.date.fromisoformat(date)
        start = d - dt.timedelta(days=(d.weekday() + 1) % 7)
        weeks[start] = weeks.get(start, 0) + count
    return sorted(weeks.items())


def smooth(points):
    """A Catmull-Rom curve through the points, as cubic Béziers that never dip below the baseline."""
    base = H - BOTTOM
    path = [f'M{points[0][0]:.1f},{points[0][1]:.1f}']
    for i in range(len(points) - 1):
        p0 = points[max(0, i - 1)]
        p1, p2 = points[i], points[i + 1]
        p3 = points[min(len(points) - 1, i + 2)]
        c1 = (p1[0] + (p2[0] - p0[0]) / 6, min(base, p1[1] + (p2[1] - p0[1]) / 6))
        c2 = (p2[0] - (p3[0] - p1[0]) / 6, min(base, p2[1] - (p3[1] - p1[1]) / 6))
        path.append(f'C{c1[0]:.1f},{c1[1]:.1f} {c2[0]:.1f},{c2[1]:.1f} {p2[0]:.1f},{p2[1]:.1f}')
    return ' '.join(path)


def render(login, weeks, overall):
    total = sum(c for _, c in weeks)
    peak = max(1, max(c for _, c in weeks))
    top = max(4, -(-peak // 4) * 4)  # round the scale up to a multiple of 4
    cw, ch = W - LEFT - RIGHT, H - TOP - BOTTOM
    x = lambda i: LEFT + cw * i / max(1, len(weeks) - 1)
    y = lambda c: TOP + ch * (1 - c / top)
    pts = [(x(i), y(c)) for i, (_, c) in enumerate(weeks)]
    line = smooth(pts)
    area = f'{line} L{pts[-1][0]:.1f},{H - BOTTOM} L{pts[0][0]:.1f},{H - BOTTOM} Z'

    out = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" role="img" aria-labelledby="t">',
           f'<title id="t">{html.escape(login)}: {overall:,} contributions overall, {total:,} in the last year, by week</title>',
           f'<style>text{{font-family:{FONT};fill:{MUTED};font-size:11px}}.h{{fill:{INK};font-size:14px;font-weight:600}}</style>',
           '<defs><linearGradient id="g" x1="0" y1="0" x2="0" y2="1">'
           f'<stop offset="0" stop-color="{GLOW}" stop-opacity=".32"/><stop offset="1" stop-color="{GLOW}" stop-opacity="0"/></linearGradient></defs>',
           f'<rect width="{W}" height="{H}" rx="10" fill="{BG}"/>',
           f'<text class="h" x="{LEFT}" y="34">Contribution activity</text>',
           f'<text x="{W - RIGHT}" y="34" text-anchor="end"><tspan fill="{INK}">{overall:,}</tspan> overall &#183; '
           f'<tspan fill="{INK}">{total:,}</tspan> in the last year</text>']
    for k in range(5):
        v = top * k / 4
        gy = y(v)
        out.append(f'<line x1="{LEFT}" x2="{W - RIGHT}" y1="{gy:.1f}" y2="{gy:.1f}" stroke="{GRID}"/>')
        out.append(f'<text x="{LEFT - 12}" y="{gy + 4:.1f}" text-anchor="end">{v:g}</text>')
    # A label where each month begins, kept clear of the previous one (the first week is often a partial month).
    seen, last_x = None, -1e9
    for i, (start, _) in enumerate(weeks):
        month = (start + dt.timedelta(days=3)).strftime('%b')
        if month != seen and x(i) - last_x >= 44 and i < len(weeks) - 2:
            out.append(f'<text x="{x(i):.1f}" y="{H - 14}" text-anchor="middle">{month}</text>')
            last_x = x(i)
        seen = month
    out.append(f'<path d="{area}" fill="url(#g)"/>')
    out.append(f'<path d="{line}" fill="none" stroke="{LINE}" stroke-width="2" stroke-linejoin="round" stroke-linecap="round"/>')
    lx, ly = pts[-1]
    out.append(f'<circle cx="{lx:.1f}" cy="{ly:.1f}" r="7" fill="{POINT}" opacity=".18"/><circle cx="{lx:.1f}" cy="{ly:.1f}" r="3.2" fill="{POINT}"/>')
    out.append('</svg>')
    return '\n'.join(out)


def badge(overall, path):
    """The overall number as a badge matching the README's other counters (shields.io, flat), kept in the repo."""
    message = urllib.parse.quote(f'{overall:,}')
    svg = fetch(f'https://img.shields.io/badge/contributions-{message}-ff7eb6?labelColor=07070a&style=flat')
    if not svg.lstrip().startswith('<svg'):
        raise RuntimeError('shields.io did not return a badge')
    write(path, svg)


def write(path, text):
    os.makedirs(os.path.dirname(path) or '.', exist_ok=True)
    with open(path, 'w', encoding='utf8') as f:
        f.write(text)


def main():
    login, path = sys.argv[1], sys.argv[2]
    badge_path = sys.argv[3] if len(sys.argv) > 3 else None
    token = os.environ.get('GITHUB_TOKEN')
    days, overall = from_api(login, token) if token else from_page(login)
    weeks = weekly(days)[-52:]
    write(path, render(login, weeks, overall))
    print(f'{path}: {len(weeks)} weeks, {sum(c for _, c in weeks)} contributions in the last year, {overall} overall')
    if badge_path:
        badge(overall, badge_path)
        print(f'{badge_path}: {overall:,} contributions')


if __name__ == '__main__':
    main()
