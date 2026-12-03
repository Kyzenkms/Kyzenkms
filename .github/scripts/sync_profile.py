"""Sync live GitHub & npm telemetry into obsidian editorial SVGs and README signal log."""
from __future__ import annotations

import base64
import html
import json
import math
import os
import re
import subprocess
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

USERNAME = os.environ.get("PROFILE_USERNAME", "Kyzenkms").strip() or "Kyzenkms"
ROOT = Path(__file__).resolve().parents[2]
ASSETS_DIR = ROOT / "assets"
CACHE_PATH = ROOT / ".github" / "telemetry-cache.json"
README_PATH = ROOT / "README.md"

LANG_COLORS = {
    "TypeScript": "#3B82F6",
    "JavaScript": "#EAB308",
    "Python": "#10B981",
    "HTML": "#F97316",
    "CSS": "#8B5CF6",
    "SCSS": "#EC4899",
    "Shell": "#14B8A6",
    "PowerShell": "#60A5FA",
}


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
        for repo in repos:
            pl = repo.get("language")
            if pl:
                lang_bytes[pl] = lang_bytes.get(pl, 0) + max(1, int(repo.get("size", 10)))

    events_raw = _fetch_json(
        f"https://api.github.com/users/{USERNAME}/events/public?per_page=60",
        gh_headers,
    )
    events = events_raw if isinstance(events_raw, list) else (cached.get("events") or [])

    enriched = 0
    for ev in events[:14]:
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

    npm_data = _fetch_json(
        "https://api.npmjs.org/downloads/point/last-month/solisk",
        {"User-Agent": f"{USERNAME}-profile-sync"},
    )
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


def _truncate(text: str, limit: int) -> str:
    t = " ".join((text or "").split())
    if len(t) <= limit:
        return t
    return t[: max(1, limit - 1)].rstrip() + "…"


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

    monolith_path = ASSETS_DIR / "hero-monolith.jpg"
    img_b64 = ""
    if monolith_path.exists():
        img_b64 = base64.b64encode(monolith_path.read_bytes()).decode("ascii")

    img_node = (
        f'<image x="140" y="0" width="740" height="352" preserveAspectRatio="xMaxYMid slice" href="data:image/jpeg;base64,{img_b64}"/>'
        if img_b64
        else '<rect x="0" y="0" width="880" height="352" fill="#090B0D"/>'
    )

    metrics = [
        ("Stars", str(total_stars)),
        ("Repositories", str(public_repos)),
        ("Solisk tools", "97"),
        ("npm / 30d", str(npm_dl)),
    ]
    metric_nodes = []
    mx = 44
    for label, val in metrics:
        metric_nodes.append(
            f'<text x="{mx}" y="274" fill="#6F7785" font-size="11" font-family="ui-sans-serif, system-ui, -apple-system, Segoe UI, sans-serif">{_esc(label)}</text>'
            f'<text x="{mx}" y="299" fill="#F4F5F7" font-size="19" font-weight="600" font-family="ui-monospace, SFMono-Regular, Menlo, Consolas, monospace">{_esc(val)}</text>'
        )
        mx += 108

    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="880" height="352" viewBox="0 0 880 352" role="img" aria-label="Kyzen engineering profile header">
  <defs>
    <linearGradient id="left-fade" x1="0" y1="0" x2="1" y2="0">
      <stop offset="0%" stop-color="#090B0D" stop-opacity="1"/>
      <stop offset="46%" stop-color="#090B0D" stop-opacity="0.98"/>
      <stop offset="68%" stop-color="#090B0D" stop-opacity="0.45"/>
      <stop offset="100%" stop-color="#090B0D" stop-opacity="0.05"/>
    </linearGradient>
    <clipPath id="hero-frame">
      <rect x="0.5" y="0.5" width="879" height="351" rx="12"/>
    </clipPath>
  </defs>

  <g clip-path="url(#hero-frame)">
    <rect width="880" height="352" fill="#090B0D"/>
    {img_node}
    <rect width="880" height="352" fill="url(#left-fade)"/>

    <text x="44" y="106" fill="#F4F5F7" font-size="48" font-weight="700" letter-spacing="-1.2" font-family="ui-sans-serif, system-ui, -apple-system, Segoe UI, sans-serif">Kyzen</text>
    <text x="44" y="144" fill="#9FA6B2" font-size="15.5" font-weight="400" font-family="ui-sans-serif, system-ui, -apple-system, Segoe UI, sans-serif">Approval-gated AI agents, MCP control servers,</text>
    <text x="44" y="166" fill="#9FA6B2" font-size="15.5" font-weight="400" font-family="ui-sans-serif, system-ui, -apple-system, Segoe UI, sans-serif">and real-time software.</text>

    <text x="44" y="206" fill="#5EEAD4" font-size="12.5" font-weight="500" font-family="ui-monospace, SFMono-Regular, Menlo, Consolas, monospace">solisk.org  /  stream.kyzenhub.site</text>

    <line x1="44" y1="244" x2="462" y2="244" stroke="#22262E" stroke-width="1"/>
    {''.join(metric_nodes)}
  </g>

  <rect x="0.5" y="0.5" width="879" height="351" rx="12" fill="none" stroke="#22262E" stroke-width="1"/>
</svg>
"""


def render_telemetry_strip(data: dict) -> str:
    events = data["events"]
    lang_bytes: dict[str, int] = data["lang_bytes"]

    pulse = _compute_daily_pulse(events, days=14)
    max_p = max(max(pulse), 1)
    max_sqrt = math.sqrt(max_p)
    x0, y0, w, h = 24, 50, 392, 58
    pts = []
    for i, val in enumerate(pulse):
        px = x0 + (w * i) / max(len(pulse) - 1, 1)
        norm = (math.sqrt(val) / max_sqrt) if val > 0 else 0.0
        py = y0 + h - (norm * (h - 6))
        pts.append((px, py))
    line_d = " ".join(f"{'M' if i == 0 else 'L'} {px:.1f} {py:.1f}" for i, (px, py) in enumerate(pts))
    area_d = f"{line_d} L {pts[-1][0]:.1f} {y0 + h} L {pts[0][0]:.1f} {y0 + h} Z"

    sorted_langs = sorted(lang_bytes.items(), key=lambda kv: kv[1], reverse=True)[:5]
    total_bytes = sum(v for _, v in sorted_langs) or 1

    # Single unified proportional segmented bar (width=392, height=8)
    bar_parts = []
    legend_parts = []
    bx = 464.0
    bar_total_w = 392.0
    for idx, (lname, lval) in enumerate(sorted_langs):
        pct = (lval / total_bytes) * 100.0
        seg_w = max(4.0, (lval / total_bytes) * bar_total_w)
        col = LANG_COLORS.get(lname, "#64748B")
        bar_parts.append(f'<rect x="{bx:.1f}" y="58" width="{max(1.0, seg_w - 1.5):.1f}" height="8" rx="1.5" fill="{col}"/>')
        bx += seg_w

        # Two clean rows of tabular legend items under the bar
        col_i = idx % 3
        row_i = idx // 3
        lx = 464 + col_i * 134
        ly = 90 + row_i * 22
        legend_parts.append(
            f'<rect x="{lx}" y="{ly - 7}" width="7" height="7" rx="1.5" fill="{col}"/>'
            f'<text x="{lx + 13}" y="{ly}" fill="#D6DCE5" font-size="11" font-family="ui-sans-serif, system-ui, -apple-system, Segoe UI, sans-serif">{_esc(lname)}</text>'
            f'<text x="{lx + 116}" y="{ly}" text-anchor="end" fill="#6F7785" font-size="10.5" font-family="ui-monospace, SFMono-Regular, Menlo, Consolas, monospace">{pct:.1f}%</text>'
        )

    sync_ts = _esc(data["generated_at"])

    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="880" height="148" viewBox="0 0 880 148" role="img" aria-label="14-day GitHub activity cadence and language distribution">
  <defs>
    <linearGradient id="cadence-fill" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0%" stop-color="#5EEAD4" stop-opacity="0.18"/>
      <stop offset="100%" stop-color="#5EEAD4" stop-opacity="0"/>
    </linearGradient>
  </defs>

  <rect x="0.5" y="0.5" width="879" height="147" rx="12" fill="#0B0D10" stroke="#21262E" stroke-width="1"/>
  <line x1="440" y1="16" x2="440" y2="132" stroke="#1E232B" stroke-width="1"/>

  <text x="24" y="30" fill="#D6DCE5" font-size="12" font-weight="600" font-family="ui-sans-serif, system-ui, -apple-system, Segoe UI, sans-serif">Public activity cadence</text>
  <text x="416" y="30" text-anchor="end" fill="#6F7785" font-size="11" font-family="ui-monospace, SFMono-Regular, Menlo, Consolas, monospace">peak {max_p}/d</text>

  <line x1="24" y1="108" x2="416" y2="108" stroke="#1D222A" stroke-width="1"/>
  <path d="{area_d}" fill="url(#cadence-fill)"/>
  <path d="{line_d}" fill="none" stroke="#5EEAD4" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/>
  <text x="24" y="128" fill="#606773" font-size="10" font-family="ui-monospace, SFMono-Regular, Menlo, Consolas, monospace">14d ago</text>
  <text x="220" y="128" text-anchor="middle" fill="#606773" font-size="10" font-family="ui-monospace, SFMono-Regular, Menlo, Consolas, monospace">7d ago</text>
  <text x="416" y="128" text-anchor="end" fill="#9FA6B2" font-size="10" font-family="ui-monospace, SFMono-Regular, Menlo, Consolas, monospace">today</text>

  <text x="464" y="30" fill="#D6DCE5" font-size="12" font-weight="600" font-family="ui-sans-serif, system-ui, -apple-system, Segoe UI, sans-serif">Stack distribution by bytes</text>
  <text x="856" y="30" text-anchor="end" fill="#6F7785" font-size="10.5" font-family="ui-monospace, SFMono-Regular, Menlo, Consolas, monospace">{sync_ts}</text>

  <rect x="464" y="58" width="392" height="8" rx="2" fill="#171B22"/>
  {''.join(bar_parts)}
  {''.join(legend_parts)}
</svg>
"""


def _format_event_markdown(ev: dict) -> tuple[str, str, str, str]:
    etype = str(ev.get("type", "Event"))
    repo_full = str((ev.get("repo") or {}).get("name") or USERNAME)
    short_repo = repo_full.split("/", 1)[-1]
    created = str(ev.get("created_at") or "")
    stamp = created[:16].replace("T", " ") if len(created) >= 16 else "recent"
    pl = ev.get("payload") or {}
    if etype == "PushEvent":
        commits = pl.get("commits") or []
        msg = commits[-1].get("message", "").splitlines()[0] if commits else ""
        detail = msg or f"Pushed to `{str(pl.get('ref', 'main')).split('/')[-1]}`"
        return stamp, "Push", repo_full, _truncate(detail, 72)
    if etype == "IssuesEvent":
        action = str(pl.get("action") or "updated")
        title = str((pl.get("issue") or {}).get("title") or "issue")
        return stamp, "Issue", repo_full, _truncate(f"{action}: {title}", 72)
    if etype == "IssueCommentEvent":
        title = str((pl.get("issue") or {}).get("title") or "discussion")
        return stamp, "Comment", repo_full, _truncate(f"Commented on {title}", 72)
    if etype == "PullRequestEvent":
        action = str(pl.get("action") or "updated")
        title = str((pl.get("pull_request") or {}).get("title") or "pull request")
        return stamp, "PR", repo_full, _truncate(f"{action}: {title}", 72)
    if etype == "CreateEvent":
        ref_type = str(pl.get("ref_type") or "ref")
        return stamp, "Create", repo_full, _truncate(f"Created {ref_type} {pl.get('ref') or ''}", 72)
    if etype == "ReleaseEvent":
        tag = str((pl.get("release") or {}).get("tag_name") or "release")
        return stamp, "Release", repo_full, _truncate(f"Published {tag}", 72)
    return stamp, etype.replace("Event", ""), repo_full, short_repo


def update_readme_signal(data: dict) -> None:
    if not README_PATH.exists():
        return
    content = README_PATH.read_text(encoding="utf-8")

    # 1. Inject live repository signal rows between anchors
    rows: list[str] = []
    seen: set[tuple[str, str, str]] = set()
    for ev in data["events"]:
        stamp, kind, repo_full, detail = _format_event_markdown(ev)
        key = (kind, repo_full, detail)
        if key in seen:
            continue
        seen.add(key)
        short = repo_full.split("/", 1)[-1]
        safe_detail = detail.replace("|", "\\|")
        rows.append(f"| `{stamp}` | {kind} | [`{short}`](https://github.com/{repo_full}) | {safe_detail} |")
        if len(rows) >= 5:
            break

    if not rows:
        rows.append("| — | — | — | No public events recorded in this window |")

    signal_block = "\n".join([
        "<!-- SIGNAL:START -->",
        "| UTC | Activity | Repository | Detail |",
        "| :--- | :--- | :--- | :--- |",
        *rows,
        "<!-- SIGNAL:END -->",
    ])
    content = re.sub(
        r"<!-- SIGNAL:START -->.*?<!-- SIGNAL:END -->",
        signal_block,
        content,
        flags=re.DOTALL,
    )

    # 2. Inject dynamic solisk npm download count & spicetify stars in prose anchors if present
    repo_map = {str(r.get("name", "")).lower(): r for r in data["repos"]}
    jam_stars = int((repo_map.get("spicetify-jam") or {}).get("stargazers_count", 33))
    npm_dl = int(data.get("solisk_npm_30d", 0))
    content = re.sub(
        r"<!-- NPM_SOLISK:START -->.*?<!-- NPM_SOLISK:END -->",
        f"<!-- NPM_SOLISK:START --><strong>{npm_dl}</strong> installs in the last 30 days<!-- NPM_SOLISK:END -->",
        content,
        flags=re.DOTALL,
    )
    content = re.sub(
        r"<!-- JAM_STARS:START -->.*?<!-- JAM_STARS:END -->",
        f"<!-- JAM_STARS:START --><strong>{jam_stars}</strong> stars<!-- JAM_STARS:END -->",
        content,
        flags=re.DOTALL,
    )
    README_PATH.write_text(content, encoding="utf-8")


def main() -> int:
    ASSETS_DIR.mkdir(parents=True, exist_ok=True)
    data = collect_telemetry()
    (ASSETS_DIR / "hero-banner.svg").write_text(render_hero_banner(data), encoding="utf-8")
    (ASSETS_DIR / "telemetry-strip.svg").write_text(render_telemetry_strip(data), encoding="utf-8")
    update_readme_signal(data)
    print(
        f"Synced {USERNAME}: {len(data['repos'])} non-fork repos, "
        f"{sum(int(r.get('stargazers_count', 0)) for r in data['repos'])} stars, "
        f"{len(data['lang_bytes'])} languages, solisk_npm_30d={data['solisk_npm_30d']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
