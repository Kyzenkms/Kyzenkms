"""Generate custom futuristic aerospace/HUD SVGs from live GitHub & npm telemetry."""
from __future__ import annotations

import html
import json
import math
import os
import subprocess
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

USERNAME = os.environ.get("PROFILE_USERNAME", "Kyzenkms").strip() or "Kyzenkms"
ROOT = Path(__file__).resolve().parents[2]
ASSETS_DIR = ROOT / "assets"
CACHE_PATH = ROOT / ".github" / "telemetry-cache.json"

LANG_COLORS = {
    "TypeScript": "#38BDF8",
    "JavaScript": "#FBBF24",
    "Python": "#34D399",
    "HTML": "#FB7185",
    "CSS": "#A78BFA",
    "SCSS": "#F472B6",
    "Shell": "#2DD4BF",
    "PowerShell": "#60A5FA",
}

FLAGSHIP_META = [
    {
        "repo": "spicetify-jam",
        "svg": "card-spicetify-jam.svg",
        "code": "SYS-01 // AUDIO SYNC",
        "title": "Spicetify Jam",
        "accent": "#10B981",
        "accent_soft": "#064E3B",
        "desc1": "Listen to Spotify together with real-time playback",
        "desc2": "sync, shared queue, guest controls & live avatars.",
        "tags": ["TypeScript", "Spicetify", "Real-Time"],
        "glyph": "wave",
        "extra_label": None,
    },
    {
        "repo": "solisk-pc-mcp",
        "svg": "card-solisk-mcp.svg",
        "code": "SYS-02 // MCP CONTROL",
        "title": "Solisk PC MCP",
        "accent": "#00E5FF",
        "accent_soft": "#083344",
        "desc1": "97 approval-gated PC control tools for AI clients",
        "desc2": "across files, shell, GUI, Windows app & cloud relay.",
        "tags": ["MCP Registry", "97 Tools", "solisk.org"],
        "glyph": "shield",
        "extra_label": "npm_solisk",
    },
    {
        "repo": "studypilot",
        "svg": "card-studypilot.svg",
        "code": "SYS-03 // AUTONOMOUS AGENT",
        "title": "StudyPilot",
        "accent": "#818CF8",
        "accent_soft": "#1E1B4B",
        "desc1": "Layered autonomous revision agent: BM25 RAG, SM-2",
        "desc2": "cadence & SHA-256 hash-chained trap-safe verifier.",
        "tags": ["Python", "Agentware 2026", "Zero-Leak"],
        "glyph": "chain",
        "extra_label": "100% Grounded",
    },
    {
        "repo": "kakumei-streaming",
        "svg": "card-kakumei.svg",
        "code": "SYS-04 // MEDIA ENGINE",
        "title": "Kakumei",
        "accent": "#F59E0B",
        "accent_soft": "#451A03",
        "desc1": "Cross-platform movies, series & anime streaming",
        "desc2": "across Web, Windows & Android with watch parties.",
        "tags": ["18 Themes", "No Account", "kyzenhub.site"],
        "glyph": "prism",
        "extra_label": "Web + Win + APK",
    },
]

NODE_CHIPS = [
    ("node-solisk.svg", "NODE // MCP HOST", "solisk.org", "#00E5FF"),
    ("node-kakumei.svg", "NODE // STREAMING", "stream.kyzenhub.site", "#F59E0B"),
    ("node-ai-relays.svg", "NODE // BENCHMARK", "ai.solisk.org", "#818CF8"),
    ("node-npm.svg", "PACKAGE // CLI", "npm: solisk", "#10B981"),
]


def _resolve_token() -> str:
    tok = os.environ.get("GITHUB_TOKEN", "").strip() or os.environ.get("GH_TOKEN", "").strip()
    if tok:
        return tok
    try:
        out = subprocess.check_output(["gh", "auth", "token"], text=True, timeout=4).strip()
        if out:
            return out
    except Exception:
        pass
    return ""


def _fetch_json(url: str, headers: dict[str, str] | None = None) -> object | None:
    req = urllib.request.Request(url, headers=headers or {})
    try:
        with urllib.request.urlopen(req, timeout=12) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, ValueError):
        return None


def collect_telemetry() -> dict:
    token = _resolve_token()
    gh_headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": f"{USERNAME}-profile-sync",
    }
    if token:
        gh_headers["Authorization"] = f"Bearer {token}"

    cached = {}
    if CACHE_PATH.exists():
        try:
            cached = json.loads(CACHE_PATH.read_text(encoding="utf-8"))
        except Exception:
            cached = {}

    user = _fetch_json(f"https://api.github.com/users/{USERNAME}", gh_headers)
    if not isinstance(user, dict):
        user = cached.get("user") or {"login": USERNAME, "public_repos": 18, "followers": 2}

    repos_raw = _fetch_json(
        f"https://api.github.com/users/{USERNAME}/repos?per_page=100&type=owner&sort=pushed",
        gh_headers,
    )
    if isinstance(repos_raw, list):
        repos = [r for r in repos_raw if isinstance(r, dict) and not r.get("fork")]
    else:
        repos = cached.get("repos") or []

    # Aggregate byte-accurate language usage across non-fork owned repos.
    lang_bytes: dict[str, int] = {}
    for repo in repos:
        lang_url = repo.get("languages_url")
        if not lang_url:
            continue
        langs = _fetch_json(str(lang_url), gh_headers)
        if isinstance(langs, dict):
            for lname, lbytes in langs.items():
                if isinstance(lbytes, int) and lbytes > 0:
                    lang_bytes[lname] = lang_bytes.get(lname, 0) + lbytes
    if not lang_bytes and isinstance(cached.get("lang_bytes"), dict):
        lang_bytes = cached["lang_bytes"]
    if not lang_bytes:
        # Clean fallback proportional to primary repo languages if rate-limited
        for repo in repos:
            pl = repo.get("language")
            if pl:
                lang_bytes[pl] = lang_bytes.get(pl, 0) + max(1, int(repo.get("size", 10)))

    events_raw = _fetch_json(
        f"https://api.github.com/users/{USERNAME}/events/public?per_page=60",
        gh_headers,
    )
    events = events_raw if isinstance(events_raw, list) else (cached.get("events") or [])

    # Hydrate top PushEvents missing inline commits (GitHub REST v3 omits commits on some events).
    enriched = 0
    for ev in events[:12]:
        if enriched >= 6 or not isinstance(ev, dict) or ev.get("type") != "PushEvent":
            continue
        pl = ev.get("payload") or {}
        if pl.get("commits"):
            continue
        head_sha = str(pl.get("head") or "").strip()
        repo_full = str((ev.get("repo") or {}).get("name") or "").strip()
        if head_sha and repo_full:
            cobj = _fetch_json(f"https://api.github.com/repos/{repo_full}/commits/{head_sha}", gh_headers)
            if isinstance(cobj, dict):
                msg = str(((cobj.get("commit") or {}).get("message") or "")).splitlines()[0].strip()
                if msg:
                    pl["commits"] = [{"message": msg}]
                    ev["payload"] = pl
                    enriched += 1

    npm_data = _fetch_json("https://api.npmjs.org/downloads/point/last-month/solisk", {
        "User-Agent": f"{USERNAME}-profile-sync"
    })
    if isinstance(npm_data, dict) and isinstance(npm_data.get("downloads"), int):
        solisk_npm_30d = int(npm_data["downloads"])
    else:
        solisk_npm_30d = int(cached.get("solisk_npm_30d", 0))

    now_utc = datetime.now(timezone.utc)
    payload = {
        "generated_at": now_utc.strftime("%Y-%m-%d %H:%M UTC"),
        "user": user,
        "repos": repos,
        "lang_bytes": lang_bytes,
        "events": events[:60],
        "solisk_npm_30d": solisk_npm_30d,
    }
    CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
    CACHE_PATH.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return payload


def _esc(value: object) -> str:
    return html.escape(str(value or ""), quote=True)


def _fmt_num(n: int) -> str:
    if n >= 1000:
        return f"{n / 1000:.1f}k"
    return str(n)


def _truncate(text: str, limit: int) -> str:
    t = " ".join((text or "").split())
    if len(t) <= limit:
        return t
    return t[: max(1, limit - 1)].rstrip() + "…"


def _format_event_row(ev: dict) -> tuple[str, str, str, str]:
    etype = str(ev.get("type", "Event"))
    repo = str((ev.get("repo") or {}).get("name") or USERNAME)
    short_repo = repo.split("/", 1)[-1]
    created = str(ev.get("created_at") or "")
    stamp = created[5:16].replace("T", " ") if len(created) >= 16 else "RECENT"
    pl = ev.get("payload") or {}
    if etype == "PushEvent":
        commits = pl.get("commits") or []
        msg = commits[-1].get("message", "").splitlines()[0] if commits else ""
        detail = msg or f"pushed to {str(pl.get('ref', 'main')).split('/')[-1]}"
        return stamp, "PUSH", short_repo, _truncate(detail, 46)
    if etype == "IssuesEvent":
        action = str(pl.get("action") or "updated")
        title = str((pl.get("issue") or {}).get("title") or "issue update")
        return stamp, "ISSUE", short_repo, _truncate(f"{action}: {title}", 46)
    if etype == "IssueCommentEvent":
        title = str((pl.get("issue") or {}).get("title") or "discussion")
        return stamp, "NOTE", short_repo, _truncate(f"commented on {title}", 46)
    if etype == "PullRequestEvent":
        action = str(pl.get("action") or "updated")
        title = str((pl.get("pull_request") or {}).get("title") or "pull request")
        return stamp, "PR", short_repo, _truncate(f"{action}: {title}", 46)
    if etype == "CreateEvent":
        ref_type = str(pl.get("ref_type") or "ref")
        return stamp, "INIT", short_repo, _truncate(f"created {ref_type} {pl.get('ref') or ''}", 46)
    if etype == "ReleaseEvent":
        tag = str((pl.get("release") or {}).get("tag_name") or "release")
        return stamp, "REL", short_repo, _truncate(f"released {tag}", 46)
    return stamp, etype.replace("Event", "").upper()[:5], short_repo, "repository activity"


def _compute_daily_pulse(events: list[dict], days: int = 14) -> list[int]:
    today = datetime.now(timezone.utc).date()
    counts = {(today - timedelta(days=offset)).isoformat(): 0 for offset in range(days - 1, -1, -1)}
    for ev in events:
        created = str(ev.get("created_at") or "")[:10]
        if created in counts:
            counts[created] += 1
    return list(counts.values())


def render_hero_banner(data: dict) -> str:
    repos = data["repos"]
    user = data["user"]
    total_stars = sum(int(r.get("stargazers_count", 0)) for r in repos)
    public_repos = int(user.get("public_repos") or len(repos))
    npm_dl = int(data.get("solisk_npm_30d", 0))
    sync_label = _esc(data["generated_at"])

    gauges = [
        ("01", "TOTAL STARS", _fmt_num(total_stars), "OWNED PUBLIC REPOS", "#00E5FF"),
        ("02", "REPOSITORIES", _fmt_num(public_repos), "SHIPPED & ACTIVE", "#10B981"),
        ("03", "SOLISK MCP", "97", "APPROVAL-GATED TOOLS", "#818CF8"),
        ("04", "NPM / 30D", _fmt_num(npm_dl), "SOLISK DOWNLOADS", "#F59E0B"),
    ]
    gauge_svg = []
    for idx, (num, label, val, sub, color) in enumerate(gauges):
        gx = 220 + idx * 156
        gauge_svg.append(
            f"""
  <g transform="translate({gx}, 158)">
    <rect width="144" height="62" rx="10" fill="#0B1320" fill-opacity="0.92" stroke="#1B2E46" stroke-width="1"/>
    <rect x="0" y="10" width="2.5" height="42" rx="1.2" fill="{color}"/>
    <text x="14" y="19" fill="#6F86A4" font-size="9.5" font-weight="600" letter-spacing="1.2" font-family="ui-monospace, SFMono-Regular, Menlo, Consolas, monospace">[{_esc(num)}] {_esc(label)}</text>
    <text x="14" y="42" fill="#F3F8FF" font-size="20" font-weight="700" font-family="ui-sans-serif, system-ui, -apple-system, Segoe UI, sans-serif">{_esc(val)}</text>
    <text x="14" y="54" fill="#5D7491" font-size="8.5" font-weight="500" letter-spacing="0.8" font-family="ui-monospace, SFMono-Regular, Menlo, Consolas, monospace">{_esc(sub)}</text>
  </g>"""
        )

    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="880" height="248" viewBox="0 0 880 248" role="img" aria-label="Kyzen futuristic profile header">
  <defs>
    <linearGradient id="hero-bg" x1="0" y1="0" x2="1" y2="1">
      <stop offset="0%" stop-color="#05080F"/>
      <stop offset="55%" stop-color="#08101C"/>
      <stop offset="100%" stop-color="#050912"/>
    </linearGradient>
    <radialGradient id="core-glow" cx="0.16" cy="0.54" r="0.35">
      <stop offset="0%" stop-color="#00E5FF" stop-opacity="0.22"/>
      <stop offset="55%" stop-color="#10B981" stop-opacity="0.06"/>
      <stop offset="100%" stop-color="#05080F" stop-opacity="0"/>
    </radialGradient>
    <linearGradient id="core-stroke" x1="0" y1="0" x2="1" y2="1">
      <stop offset="0%" stop-color="#00E5FF"/>
      <stop offset="100%" stop-color="#10B981"/>
    </linearGradient>
    <linearGradient id="scan-beam" x1="0" y1="0" x2="1" y2="0">
      <stop offset="0%" stop-color="#00E5FF" stop-opacity="0"/>
      <stop offset="50%" stop-color="#00E5FF" stop-opacity="0.14"/>
      <stop offset="100%" stop-color="#00E5FF" stop-opacity="0"/>
    </linearGradient>
    <pattern id="hud-dots" width="22" height="22" patternUnits="userSpaceOnUse">
      <circle cx="2" cy="2" r="0.9" fill="#1C314A" fill-opacity="0.55"/>
    </pattern>
    <clipPath id="hero-clip">
      <rect x="1" y="1" width="878" height="246" rx="16"/>
    </clipPath>
  </defs>

  <g clip-path="url(#hero-clip)">
    <rect width="880" height="248" fill="url(#hero-bg)"/>
    <rect width="880" height="248" fill="url(#hud-dots)"/>
    <rect width="880" height="248" fill="url(#core-glow)"/>

    <!-- Subtle sweep scan beam -->
    <rect x="-140" y="0" width="120" height="248" fill="url(#scan-beam)">
      <animateTransform attributeName="transform" type="translate" from="0 0" to="1160 0" dur="8s" repeatCount="indefinite"/>
    </rect>

    <!-- Top telemetry strip -->
    <line x1="24" y1="38" x2="856" y2="38" stroke="#15263B" stroke-width="1"/>
    <circle cx="32" cy="22" r="4" fill="#10B981">
      <animate attributeName="opacity" values="1;0.35;1" dur="2.2s" repeatCount="indefinite"/>
    </circle>
    <text x="44" y="25.5" fill="#90A7C4" font-size="10.5" font-weight="600" letter-spacing="1.4" font-family="ui-monospace, SFMono-Regular, Menlo, Consolas, monospace">NODE // KYZENKMS · AUTONOMOUS &amp; REAL-TIME SYSTEMS</text>
    <text x="854" y="25.5" text-anchor="end" fill="#5D7491" font-size="10" font-weight="500" letter-spacing="1.1" font-family="ui-monospace, SFMono-Regular, Menlo, Consolas, monospace">TELEMETRY SYNC · {sync_label}</text>

    <!-- Custom Vector Aerospace Core Emblem -->
    <g transform="translate(116, 138)">
      <circle r="64" fill="none" stroke="#14283E" stroke-width="1"/>
      <g>
        <circle r="54" fill="none" stroke="#1F4263" stroke-width="1.5" stroke-dasharray="18 8 4 8"/>
        <animateTransform attributeName="transform" type="rotate" from="0" to="360" dur="30s" repeatCount="indefinite"/>
      </g>
      <g>
        <path d="M 0 -43 A 43 43 0 0 1 39 -18" fill="none" stroke="#00E5FF" stroke-width="2.2" stroke-linecap="round"/>
        <path d="M 0 43 A 43 43 0 0 1 -39 18" fill="none" stroke="#10B981" stroke-width="2.2" stroke-linecap="round"/>
        <animateTransform attributeName="transform" type="rotate" from="360" to="0" dur="18s" repeatCount="indefinite"/>
      </g>
      <polygon points="0,-32 28,-16 28,16 0,32 -28,16 -28,-16" fill="#0B1320" stroke="url(#core-stroke)" stroke-width="1.6"/>
      <path d="M -11 -14 L -11 14 M -11 0 L 9 -14 M -3 0 L 12 14" fill="none" stroke="#F0F7FF" stroke-width="3" stroke-linecap="round" stroke-linejoin="round"/>
      <circle cx="12" cy="-14" r="2.6" fill="#00E5FF"/>
      <circle cx="12" cy="14" r="2.6" fill="#10B981"/>
    </g>

    <!-- Hero Title & Descriptor -->
    <text x="220" y="96" fill="#F6FAFF" font-size="36" font-weight="800" letter-spacing="2.5" font-family="ui-sans-serif, system-ui, -apple-system, Segoe UI, sans-serif">KYZEN</text>
    <rect x="366" y="72" width="140" height="24" rx="6" fill="#0C1C2E" stroke="#1E4163" stroke-width="1"/>
    <text x="436" y="87.5" text-anchor="middle" fill="#00E5FF" font-size="10.5" font-weight="600" letter-spacing="1.2" font-family="ui-monospace, SFMono-Regular, Menlo, Consolas, monospace">@KYZENKMS · LIVE</text>

    <text x="220" y="124" fill="#B2C4DA" font-size="14.5" font-weight="500" font-family="ui-sans-serif, system-ui, -apple-system, Segoe UI, sans-serif">Building approval-gated AI agents, MCP infrastructure &amp; real-time web software.</text>
    <text x="220" y="143" fill="#6D85A3" font-size="11.5" font-family="ui-monospace, SFMono-Regular, Menlo, Consolas, monospace">solisk.org  ·  stream.kyzenhub.site  ·  ai.solisk.org  ·  github.com/Kyzenkms</text>

    {''.join(gauge_svg)}
  </g>

  <!-- Crisp outer border & glowing corner brackets -->
  <rect x="1" y="1" width="878" height="246" rx="16" fill="none" stroke="#1B2F48" stroke-width="1.2"/>
  <path d="M 1 20 L 1 9 A 8 8 0 0 1 9 1 L 20 1" fill="none" stroke="#00E5FF" stroke-width="2" stroke-linecap="round"/>
  <path d="M 860 1 L 871 1 A 8 8 0 0 1 879 9 L 879 20" fill="none" stroke="#00E5FF" stroke-width="2" stroke-linecap="round"/>
  <path d="M 1 228 L 1 239 A 8 8 0 0 0 9 247 L 20 247" fill="none" stroke="#10B981" stroke-width="2" stroke-linecap="round"/>
  <path d="M 860 247 L 871 247 A 8 8 0 0 0 879 239 L 879 228" fill="none" stroke="#10B981" stroke-width="2" stroke-linecap="round"/>
</svg>
"""


def render_telemetry_hud(data: dict) -> str:
    repos = data["repos"]
    user = data["user"]
    events = data["events"]
    lang_bytes: dict[str, int] = data["lang_bytes"]

    pulse = _compute_daily_pulse(events, days=14)
    max_p = max(max(pulse), 1)
    max_sqrt = math.sqrt(max_p)
    chart_x0, chart_y0, chart_w, chart_h = 24, 54, 384, 78
    pts = []
    for i, val in enumerate(pulse):
        px = chart_x0 + (chart_w * i) / max(len(pulse) - 1, 1)
        norm = (math.sqrt(val) / max_sqrt) if val > 0 else 0.0
        py = chart_y0 + chart_h - (norm * (chart_h - 12)) - 2
        pts.append((px, py, val))
    line_d = " ".join(f"{'M' if i == 0 else 'L'} {px:.1f} {py:.1f}" for i, (px, py, _) in enumerate(pts))
    area_d = f"{line_d} L {pts[-1][0]:.1f} {chart_y0 + chart_h} L {pts[0][0]:.1f} {chart_y0 + chart_h} Z"
    dots_svg = "\n".join(
        f'<circle cx="{px:.1f}" cy="{py:.1f}" r="{"3.2" if val > 0 else "1.8"}" fill="{"#00E5FF" if val > 0 else "#253D59"}"/>'
        for px, py, val in pts
    )

    total_forks = sum(int(r.get("forks_count", 0)) for r in repos)
    followers = int(user.get("followers") or 0)
    ev_count = len(events)

    # Top 5 languages by exact byte share
    sorted_langs = sorted(lang_bytes.items(), key=lambda kv: kv[1], reverse=True)[:5]
    total_bytes = sum(v for _, v in sorted_langs) or 1
    lang_rows = []
    for idx, (lname, lval) in enumerate(sorted_langs):
        pct = (lval / total_bytes) * 100.0
        y = 58 + idx * 33
        bar_w = max(8.0, min(384.0, (pct / 100.0) * 384.0))
        color = LANG_COLORS.get(lname, "#64748B")
        lang_rows.append(
            f"""
    <g transform="translate(24, {y})">
      <circle cx="5" cy="7" r="4" fill="{color}"/>
      <text x="16" y="10.5" fill="#DCE8F8" font-size="11.5" font-weight="600" font-family="ui-sans-serif, system-ui, -apple-system, Segoe UI, sans-serif">{_esc(lname)}</text>
      <text x="384" y="10.5" text-anchor="end" fill="#8BA2BF" font-size="11" font-weight="600" font-family="ui-monospace, SFMono-Regular, Menlo, Consolas, monospace">{pct:.1f}%</text>
      <rect x="0" y="17" width="384" height="6" rx="3" fill="#0F1B2B"/>
      <rect x="0" y="17" width="{bar_w:.1f}" height="6" rx="3" fill="{color}"/>
    </g>"""
        )

    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="880" height="236" viewBox="0 0 880 236" role="img" aria-label="Live telemetry and language stack distribution">
  <defs>
    <linearGradient id="panel-bg" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0%" stop-color="#070C15"/>
      <stop offset="100%" stop-color="#05080F"/>
    </linearGradient>
    <linearGradient id="pulse-fill" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0%" stop-color="#00E5FF" stop-opacity="0.28"/>
      <stop offset="100%" stop-color="#00E5FF" stop-opacity="0.01"/>
    </linearGradient>
  </defs>

  <!-- Left Panel: Signal Activity -->
  <g transform="translate(0, 0)">
    <rect x="1" y="1" width="430" height="234" rx="14" fill="url(#panel-bg)" stroke="#192C44" stroke-width="1.2"/>
    <circle cx="24" cy="26" r="4" fill="#00E5FF"/>
    <text x="36" y="29.5" fill="#9CB3CE" font-size="10.5" font-weight="600" letter-spacing="1.2" font-family="ui-monospace, SFMono-Regular, Menlo, Consolas, monospace">SIGNAL TELEMETRY // 14-DAY PULSE</text>
    <text x="408" y="29.5" text-anchor="end" fill="#5D7491" font-size="10" font-family="ui-monospace, SFMono-Regular, Menlo, Consolas, monospace">PEAK {max_p}/DAY</text>

    <line x1="24" y1="80" x2="408" y2="80" stroke="#111F31" stroke-dasharray="3 4"/>
    <line x1="24" y1="106" x2="408" y2="106" stroke="#111F31" stroke-dasharray="3 4"/>
    <line x1="24" y1="132" x2="408" y2="132" stroke="#162941"/>
    <path d="{area_d}" fill="url(#pulse-fill)"/>
    <path d="{line_d}" fill="none" stroke="#00E5FF" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/>
    {dots_svg}
    <text x="24" y="149" fill="#4D6480" font-size="8.5" font-family="ui-monospace, SFMono-Regular, Menlo, Consolas, monospace">14D AGO</text>
    <text x="216" y="149" text-anchor="middle" fill="#4D6480" font-size="8.5" font-family="ui-monospace, SFMono-Regular, Menlo, Consolas, monospace">7D AGO</text>
    <text x="408" y="149" text-anchor="end" fill="#00E5FF" font-size="8.5" font-weight="600" font-family="ui-monospace, SFMono-Regular, Menlo, Consolas, monospace">TODAY</text>

    <g transform="translate(24, 166)">
      <rect width="120" height="48" rx="8" fill="#0B1320" stroke="#172A40"/>
      <text x="12" y="17" fill="#647D9C" font-size="9" font-weight="600" letter-spacing="1" font-family="ui-monospace, SFMono-Regular, Menlo, Consolas, monospace">RECENT EVENTS</text>
      <text x="12" y="38" fill="#F2F7FF" font-size="18" font-weight="700" font-family="ui-sans-serif, system-ui, sans-serif">{ev_count}</text>

      <rect x="132" width="120" height="48" rx="8" fill="#0B1320" stroke="#172A40"/>
      <text x="144" y="17" fill="#647D9C" font-size="9" font-weight="600" letter-spacing="1" font-family="ui-monospace, SFMono-Regular, Menlo, Consolas, monospace">TOTAL FORKS</text>
      <text x="144" y="38" fill="#F2F7FF" font-size="18" font-weight="700" font-family="ui-sans-serif, system-ui, sans-serif">{total_forks}</text>

      <rect x="264" width="120" height="48" rx="8" fill="#0B1320" stroke="#172A40"/>
      <text x="276" y="17" fill="#647D9C" font-size="9" font-weight="600" letter-spacing="1" font-family="ui-monospace, SFMono-Regular, Menlo, Consolas, monospace">FOLLOWERS</text>
      <text x="276" y="38" fill="#F2F7FF" font-size="18" font-weight="700" font-family="ui-sans-serif, system-ui, sans-serif">{followers}</text>
    </g>
  </g>

  <!-- Right Panel: Runtime Stack Distribution -->
  <g transform="translate(448, 0)">
    <rect x="1" y="1" width="430" height="234" rx="14" fill="url(#panel-bg)" stroke="#192C44" stroke-width="1.2"/>
    <circle cx="24" cy="26" r="4" fill="#10B981"/>
    <text x="36" y="29.5" fill="#9CB3CE" font-size="10.5" font-weight="600" letter-spacing="1.2" font-family="ui-monospace, SFMono-Regular, Menlo, Consolas, monospace">STACK MATRIX // BYTE DISTRIBUTION</text>
    <text x="408" y="29.5" text-anchor="end" fill="#5D7491" font-size="10" font-family="ui-monospace, SFMono-Regular, Menlo, Consolas, monospace">LIVE API</text>
    {''.join(lang_rows)}
  </g>
</svg>
"""


def _card_glyph(kind: str, accent: str) -> str:
    if kind == "wave":
        return f"""
    <g transform="translate(362, 42)">
      <rect width="46" height="46" rx="10" fill="#0B1622" stroke="#1B3548"/>
      <rect x="11" y="20" width="4" height="14" rx="2" fill="{accent}">
        <animate attributeName="height" values="10;22;10" dur="1.4s" repeatCount="indefinite"/>
        <animate attributeName="y" values="24;12;24" dur="1.4s" repeatCount="indefinite"/>
      </rect>
      <rect x="18" y="13" width="4" height="24" rx="2" fill="#00E5FF">
        <animate attributeName="height" values="24;12;24" dur="1.1s" repeatCount="indefinite"/>
        <animate attributeName="y" values="11;21;11" dur="1.1s" repeatCount="indefinite"/>
      </rect>
      <rect x="25" y="17" width="4" height="18" rx="2" fill="{accent}">
        <animate attributeName="height" values="12;24;12" dur="1.6s" repeatCount="indefinite"/>
        <animate attributeName="y" values="22;11;22" dur="1.6s" repeatCount="indefinite"/>
      </rect>
      <rect x="32" y="22" width="4" height="10" rx="2" fill="#38BDF8"/>
    </g>"""
    if kind == "shield":
        return f"""
    <g transform="translate(362, 42)">
      <rect width="46" height="46" rx="10" fill="#0A1724" stroke="#18394F"/>
      <path d="M 23 10 L 34 15 V 24 C 34 31 28.5 36 23 38 C 17.5 36 12 31 12 24 V 15 Z" fill="none" stroke="{accent}" stroke-width="2"/>
      <path d="M 18 24 L 22 28 L 29 19" fill="none" stroke="#10B981" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/>
    </g>"""
    if kind == "chain":
        return f"""
    <g transform="translate(362, 42)">
      <rect width="46" height="46" rx="10" fill="#111329" stroke="#282E5C"/>
      <circle cx="15" cy="16" r="4" fill="none" stroke="{accent}" stroke-width="2"/>
      <circle cx="31" cy="23" r="4" fill="none" stroke="#00E5FF" stroke-width="2"/>
      <circle cx="15" cy="31" r="4" fill="none" stroke="#10B981" stroke-width="2"/>
      <line x1="18.6" y1="17.8" x2="27.4" y2="21.4" stroke="#64748B" stroke-width="1.6"/>
      <line x1="27.4" y1="24.8" x2="18.6" y2="29.2" stroke="#64748B" stroke-width="1.6"/>
    </g>"""
    return f"""
    <g transform="translate(362, 42)">
      <rect width="46" height="46" rx="10" fill="#1C140A" stroke="#473114"/>
      <polygon points="18,14 33,23 18,32" fill="none" stroke="{accent}" stroke-width="2.2" stroke-linejoin="round"/>
      <circle cx="23" cy="23" r="15" fill="none" stroke="{accent}" stroke-opacity="0.3" stroke-dasharray="6 4"/>
    </g>"""


def render_project_card(meta: dict, repo_obj: dict | None, npm_dl: int) -> str:
    stars = int((repo_obj or {}).get("stargazers_count", 0))
    forks = int((repo_obj or {}).get("forks_count", 0))
    pushed = str((repo_obj or {}).get("pushed_at") or "")[:10] or "ACTIVE"
    accent = meta["accent"]

    if meta["extra_label"] == "npm_solisk":
        stat_text = f"npm {npm_dl}/30d  ·  {stars} ★" if stars > 0 else f"npm {npm_dl}/30d  ·  MCP v1"
    elif meta["extra_label"]:
        stat_text = f"{meta['extra_label']}  ·  {stars} ★" if stars > 0 else meta["extra_label"]
    else:
        stat_text = f"{stars} ★  ·  {forks} FORKS"

    tag_pills = []
    tx = 22
    for tag in meta["tags"]:
        pw = max(68, len(tag) * 7 + 18)
        tag_pills.append(
            f'<rect x="{tx}" y="128" width="{pw}" height="22" rx="6" fill="#0D1726" stroke="#1D314B"/>'
            f'<text x="{tx + pw / 2:.1f}" y="142.5" text-anchor="middle" fill="#9DB4D0" font-size="10" font-weight="600" font-family="ui-monospace, SFMono-Regular, Menlo, Consolas, monospace">{_esc(tag)}</text>'
        )
        tx += pw + 8

    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="432" height="168" viewBox="0 0 432 168" role="img" aria-label="{_esc(meta['title'])} system card">
  <defs>
    <linearGradient id="cbg-{meta['repo']}" x1="0" y1="0" x2="1" y2="1">
      <stop offset="0%" stop-color="#070C15"/>
      <stop offset="100%" stop-color="#0A1220"/>
    </linearGradient>
  </defs>
  <rect x="1" y="1" width="430" height="166" rx="14" fill="url(#cbg-{meta['repo']})" stroke="#192C44" stroke-width="1.2"/>
  <rect x="1" y="20" width="3" height="44" rx="1.5" fill="{accent}"/>

  <text x="22" y="26" fill="{accent}" font-size="10" font-weight="700" letter-spacing="1.2" font-family="ui-monospace, SFMono-Regular, Menlo, Consolas, monospace">{_esc(meta['code'])}</text>
  <text x="410" y="26" text-anchor="end" fill="#8BA2BF" font-size="10.5" font-weight="600" font-family="ui-monospace, SFMono-Regular, Menlo, Consolas, monospace">{_esc(stat_text)}</text>

  <text x="22" y="56" fill="#F4F8FF" font-size="20" font-weight="700" font-family="ui-sans-serif, system-ui, -apple-system, Segoe UI, sans-serif">{_esc(meta['title'])}</text>
  <text x="22" y="84" fill="#9FB3CC" font-size="12" font-family="ui-sans-serif, system-ui, -apple-system, Segoe UI, sans-serif">{_esc(meta['desc1'])}</text>
  <text x="22" y="102" fill="#9FB3CC" font-size="12" font-family="ui-sans-serif, system-ui, -apple-system, Segoe UI, sans-serif">{_esc(meta['desc2'])}</text>

  {_card_glyph(meta['glyph'], accent)}
  {''.join(tag_pills)}

  <text x="410" y="142.5" text-anchor="end" fill="#5D7491" font-size="9.5" font-weight="600" font-family="ui-monospace, SFMono-Regular, Menlo, Consolas, monospace">UPD {_esc(pushed)} ↗</text>
</svg>
"""


def render_flight_recorder(data: dict) -> str:
    unique_rows: list[tuple[str, str, str, str]] = []
    seen_keys: set[tuple[str, str, str]] = set()
    for ev in data["events"]:
        row = _format_event_row(ev)
        dedupe_key = (row[1], row[2], row[3])
        if dedupe_key in seen_keys:
            continue
        seen_keys.add(dedupe_key)
        unique_rows.append(row)
        if len(unique_rows) >= 5:
            break

    badge_colors = {
        "PUSH": "#00E5FF",
        "ISSUE": "#F59E0B",
        "NOTE": "#A78BFA",
        "PR": "#10B981",
        "REL": "#10B981",
        "INIT": "#38BDF8",
    }
    rows_svg = []
    for i, (stamp, kind, short_repo, detail) in enumerate(unique_rows):
        y = 58 + i * 29
        col = badge_colors.get(kind, "#94A3B8")
        rows_svg.append(
            f"""
  <g transform="translate(24, {y})">
    <text x="0" y="13" fill="#5B7290" font-size="10.5" font-family="ui-monospace, SFMono-Regular, Menlo, Consolas, monospace">{_esc(stamp)}</text>
    <rect x="94" y="0" width="52" height="18" rx="4" fill="#0D1928" stroke="{col}" stroke-opacity="0.55"/>
    <text x="120" y="12.5" text-anchor="middle" fill="{col}" font-size="9.5" font-weight="700" font-family="ui-monospace, SFMono-Regular, Menlo, Consolas, monospace">{_esc(kind)}</text>
    <text x="160" y="13" fill="#E6F0FC" font-size="11.5" font-weight="600" font-family="ui-monospace, SFMono-Regular, Menlo, Consolas, monospace">{_esc(_truncate(short_repo, 20))}</text>
    <text x="344" y="13" fill="#8CA3BF" font-size="11.5" font-family="ui-sans-serif, system-ui, -apple-system, Segoe UI, sans-serif">{_esc(detail)}</text>
  </g>"""
        )

    if not rows_svg:
        rows_svg.append(
            '<text x="24" y="88" fill="#6D85A3" font-size="12" font-family="ui-monospace, monospace">No public events returned in this window.</text>'
        )

    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="880" height="214" viewBox="0 0 880 214" role="img" aria-label="Live GitHub flight recorder feed">
  <rect x="1" y="1" width="878" height="212" rx="14" fill="#060A12" stroke="#192C44" stroke-width="1.2"/>
  <line x1="24" y1="42" x2="856" y2="42" stroke="#142438" stroke-width="1"/>
  <circle cx="28" cy="24" r="4" fill="#10B981">
    <animate attributeName="opacity" values="1;0.3;1" dur="1.8s" repeatCount="indefinite"/>
  </circle>
  <text x="40" y="27.5" fill="#A6BCD6" font-size="10.5" font-weight="600" letter-spacing="1.2" font-family="ui-monospace, SFMono-Regular, Menlo, Consolas, monospace">FLIGHT RECORDER // RECENT REPOSITORY SIGNALS</text>
  <text x="842" y="27.5" text-anchor="end" fill="#5D7491" font-size="10" font-family="ui-monospace, SFMono-Regular, Menlo, Consolas, monospace">AUTO-SYNC · 6H CRON</text>
  <rect x="848" y="17" width="6" height="13" rx="1" fill="#00E5FF">
    <animate attributeName="opacity" values="1;0;1" dur="1.1s" repeatCount="indefinite"/>
  </rect>
  {''.join(rows_svg)}
</svg>
"""


def render_node_chip(tag: str, host: str, accent: str) -> str:
    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="208" height="54" viewBox="0 0 208 54" role="img" aria-label="{_esc(host)}">
  <rect x="1" y="1" width="206" height="52" rx="11" fill="#070C15" stroke="#1A2E47" stroke-width="1.2"/>
  <rect x="1" y="12" width="2.5" height="30" rx="1.2" fill="{accent}"/>
  <circle cx="188" cy="18" r="3" fill="{accent}"/>
  <text x="16" y="21" fill="#677F9E" font-size="9" font-weight="600" letter-spacing="1.1" font-family="ui-monospace, SFMono-Regular, Menlo, Consolas, monospace">{_esc(tag)}</text>
  <text x="16" y="39" fill="#EDF4FF" font-size="12.5" font-weight="700" font-family="ui-monospace, SFMono-Regular, Menlo, Consolas, monospace">{_esc(host)}</text>
</svg>
"""


def main() -> int:
    ASSETS_DIR.mkdir(parents=True, exist_ok=True)
    data = collect_telemetry()
    repo_map = {str(r.get("name", "")).lower(): r for r in data["repos"]}
    npm_dl = int(data.get("solisk_npm_30d", 0))

    (ASSETS_DIR / "hero-banner.svg").write_text(render_hero_banner(data), encoding="utf-8")
    (ASSETS_DIR / "telemetry-hud.svg").write_text(render_telemetry_hud(data), encoding="utf-8")
    for meta in FLAGSHIP_META:
        svg_text = render_project_card(meta, repo_map.get(meta["repo"].lower()), npm_dl)
        (ASSETS_DIR / meta["svg"]).write_text(svg_text, encoding="utf-8")
    (ASSETS_DIR / "flight-recorder.svg").write_text(render_flight_recorder(data), encoding="utf-8")
    for fname, tag, host, accent in NODE_CHIPS:
        (ASSETS_DIR / fname).write_text(render_node_chip(tag, host, accent), encoding="utf-8")

    print(
        f"Synced {USERNAME}: {len(data['repos'])} non-fork repos, "
        f"{sum(int(r.get('stargazers_count', 0)) for r in data['repos'])} stars, "
        f"{len(data['lang_bytes'])} languages, solisk_npm_30d={npm_dl}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
