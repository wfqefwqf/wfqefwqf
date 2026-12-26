#!/usr/bin/env python3
"""
Generate Neko Cockpit style GitHub Stats & Top Languages SVG cards.
Zero external dependencies (uses Python stdlib only).
Works both locally and inside GitHub Actions with GITHUB_TOKEN.
"""

import html
import json
import os
import subprocess
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

USERNAME = os.environ.get("GH_USERNAME", "wfqefwqf")
ROOT_DIR = Path(__file__).resolve().parent.parent
ASSETS_DIR = ROOT_DIR / "assets"

LANG_COLORS = {
    "TypeScript": "#3178c6",
    "Python": "#3572A5",
    "C": "#A8B9CC",
    "JavaScript": "#f1e05a",
    "CSS": "#563d7c",
    "HTML": "#e34c26",
    "Vue": "#41b883",
    "Shell": "#89e051",
    "Assembly": "#6E4C13",
    "Batchfile": "#C1F12E",
    "Dockerfile": "#384d54",
    "Go": "#00ADD8",
    "Rust": "#dea584",
    "C++": "#f34b7d",
    "Java": "#b07219",
}


def get_token() -> str:
    for key in ("GH_TOKEN", "GITHUB_TOKEN", "STATS_TOKEN"):
        val = os.environ.get(key, "").strip()
        if val:
            return val
    try:
        res = subprocess.run(
            ["gh", "auth", "token"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        if res.returncode == 0 and res.stdout.strip():
            return res.stdout.strip()
    except Exception:
        pass
    return ""


def gh_request(url: str, token: str, method: str = "GET", payload: dict | None = None):
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "neko-cockpit-telemetry-generator",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"
    data = None
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=20) as resp:
        return json.loads(resp.read().decode("utf-8"))


def fetch_metrics(username: str, token: str) -> dict:
    user = gh_request(f"https://api.github.com/users/{username}", token)
    repos = gh_request(
        f"https://api.github.com/users/{username}/repos?per_page=100&type=owner", token
    )

    total_repos = user.get("public_repos", len(repos))
    original_repos = [r for r in repos if not r.get("fork")]
    total_stars = sum(r.get("stargazers_count", 0) for r in repos)
    total_forks = sum(r.get("forks_count", 0) for r in repos)

    # Aggregate language bytes across original (non-fork) repositories
    lang_bytes: dict[str, int] = {}
    for r in original_repos:
        lang_url = r.get("languages_url")
        if not lang_url:
            continue
        try:
            langs = gh_request(lang_url, token)
            for lang, count in langs.items():
                lang_bytes[lang] = lang_bytes.get(lang, 0) + int(count)
        except Exception:
            pass

    # Query GraphQL for contributions / commits / PRs / issues if token is available
    total_commits = 0
    total_prs = 0
    total_issues = 0
    contributed_to = 0

    if token:
        query = """
        query($login: String!) {
          user(login: $login) {
            contributionsCollection {
              totalCommitContributions
              restrictedContributionsCount
            }
            pullRequests(first: 1) { totalCount }
            issues(first: 1) { totalCount }
            repositoriesContributedTo(first: 1, contributionTypes: [COMMIT, ISSUE, PULL_REQUEST, REPOSITORY]) {
              totalCount
            }
          }
        }
        """
        try:
            gql = gh_request(
                "https://api.github.com/graphql",
                token,
                method="POST",
                payload={"query": query, "variables": {"login": username}},
            )
            u = (gql.get("data") or {}).get("user") or {}
            cc = u.get("contributionsCollection") or {}
            total_commits = int(cc.get("totalCommitContributions", 0)) + int(
                cc.get("restrictedContributionsCount", 0)
            )
            total_prs = int((u.get("pullRequests") or {}).get("totalCount", 0))
            total_issues = int((u.get("issues") or {}).get("totalCount", 0))
            contributed_to = int(
                (u.get("repositoriesContributedTo") or {}).get("totalCount", 0)
            )
        except Exception:
            pass

    if total_commits == 0:
        try:
            search = gh_request(
                f"https://api.github.com/search/commits?q=author:{username}", token
            )
            total_commits = int(search.get("total_count", 0))
        except Exception:
            pass

    created_year = (user.get("created_at") or "2021")[:4]

    return {
        "name": user.get("name") or username,
        "username": username,
        "total_repos": total_repos,
        "original_repos": len(original_repos),
        "total_stars": total_stars,
        "total_forks": total_forks,
        "total_commits": total_commits,
        "total_prs": total_prs,
        "total_issues": total_issues,
        "contributed_to": contributed_to,
        "created_year": created_year,
        "lang_bytes": lang_bytes,
    }


def compute_rank(metrics: dict) -> tuple[str, int]:
    score = (
        metrics["total_commits"] * 2
        + metrics["original_repos"] * 8
        + metrics["total_stars"] * 12
        + metrics["total_prs"] * 6
        + metrics["total_repos"] * 2
    )
    if score >= 350:
        return "S", 92
    if score >= 200:
        return "A+", 84
    if score >= 100:
        return "A", 76
    return "B+", 68


def render_stats_svg(m: dict) -> str:
    grade, pct = compute_rank(m)
    circumference = 2 * 3.14159 * 36
    dash = round(circumference * pct / 100, 1)
    updated_str = datetime.now(timezone.utc).strftime("%Y-%m-%d UTC")

    rows = [
        ("★", "#f59e0b", "Total Stars Earned", str(m["total_stars"])),
        ("⌘", "#38bdf8", "Commits (Past Year)", str(m["total_commits"])),
        ("◈", "#34d399", "Public Repositories", f"{m['total_repos']} ({m['original_repos']} orig)"),
        ("⑂", "#a78bfa", "PRs & Forks", f"{m['total_prs']} PRs · {m['total_forks']} Forks"),
        ("✈", "#22d3ee", "Pilot Active Since", f"{m['created_year']} · FL350"),
    ]

    rows_svg = []
    for idx, (icon, color, label, val) in enumerate(rows):
        y = 74 + idx * 25
        rows_svg.append(
            f'  <g transform="translate(26, {y})">\n'
            f'    <text x="0" y="0" class="mono" font-size="13" fill="{color}">{html.escape(icon)}</text>\n'
            f'    <text x="22" y="0" class="sans" font-size="12.5" font-weight="500" fill="#cbd5e1">{html.escape(label)}:</text>\n'
            f'    <text x="285" y="0" text-anchor="end" class="mono" font-size="12.5" font-weight="700" fill="#f8fafc">{html.escape(val)}</text>\n'
            f'  </g>'
        )

    return f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 460 210" width="460" height="210">
  <defs>
    <linearGradient id="cardBg" x1="0%" y1="0%" x2="100%" y2="100%">
      <stop offset="0%" stop-color="#0b1120"/>
      <stop offset="100%" stop-color="#0f172a"/>
    </linearGradient>
    <linearGradient id="ringGrad" x1="0%" y1="0%" x2="100%" y2="100%">
      <stop offset="0%" stop-color="#38bdf8"/>
      <stop offset="100%" stop-color="#34d399"/>
    </linearGradient>
  </defs>
  <style>
    .sans {{ font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif; }}
    .mono {{ font-family: 'JetBrains Mono', 'Fira Code', Consolas, 'Courier New', monospace; }}
  </style>

  <rect x="1" y="1" width="458" height="208" rx="12" fill="url(#cardBg)" stroke="#1e3a5f" stroke-width="1.5"/>

  <!-- Header -->
  <text x="26" y="34" class="sans" font-size="15.5" font-weight="700" fill="#38bdf8">{html.escape(m["name"])}&apos;s Flight Telemetry 🐾</text>
  <text x="434" y="33" text-anchor="end" class="mono" font-size="10" fill="#64748b">SYS // STATS</text>
  <line x1="26" y1="46" x2="434" y2="46" stroke="#1e293b" stroke-width="1"/>

  <!-- Stat Rows -->
{chr(10).join(rows_svg)}

  <!-- Right Rank Gauge -->
  <g transform="translate(376, 118)">
    <circle cx="0" cy="0" r="36" fill="none" stroke="#1e293b" stroke-width="6"/>
    <circle cx="0" cy="0" r="36" fill="none" stroke="url(#ringGrad)" stroke-width="6"
            stroke-linecap="round" stroke-dasharray="{dash} {round(circumference, 1)}"
            transform="rotate(-90)"/>
    <text x="0" y="5" text-anchor="middle" class="mono" font-size="20" font-weight="800" fill="#38bdf8">{grade}</text>
    <text x="0" y="54" text-anchor="middle" class="mono" font-size="9.5" fill="#34d399">NEKO RANK</text>
  </g>

  <!-- Footer -->
  <text x="434" y="198" text-anchor="end" class="mono" font-size="9" fill="#475569">SYNC: {updated_str}</text>
</svg>
'''


def format_size(num_bytes: int) -> str:
    if num_bytes >= 1_000_000:
        return f"{num_bytes / 1_000_000:.1f} MB"
    if num_bytes >= 1_000:
        return f"{num_bytes / 1_000:.1f} KB"
    return f"{num_bytes} B"


def render_langs_svg(m: dict) -> str:
    lang_bytes: dict[str, int] = m["lang_bytes"]
    if not lang_bytes:
        lang_bytes = {"TypeScript": 710, "Python": 328, "C": 189, "JavaScript": 185, "CSS": 166, "HTML": 68}

    sorted_langs = sorted(lang_bytes.items(), key=lambda kv: kv[1], reverse=True)[:6]
    total = sum(v for _, v in sorted_langs) or 1

    bar_x = 26
    bar_w = 408
    bar_segments = []
    cur_x = float(bar_x)
    for idx, (lang, count) in enumerate(sorted_langs):
        seg_w = (count / total) * bar_w
        if idx == len(sorted_langs) - 1:
            seg_w = (bar_x + bar_w) - cur_x
        color = LANG_COLORS.get(lang, "#38bdf8")
        bar_segments.append(
            f'    <rect x="{cur_x:.2f}" y="60" width="{max(seg_w, 2.0):.2f}" height="11" fill="{color}"/>'
        )
        cur_x += seg_w

    legend_items = []
    for idx, (lang, count) in enumerate(sorted_langs):
        col = idx % 2
        row = idx // 2
        lx = 26 + col * 208
        ly = 104 + row * 30
        pct = (count / total) * 100
        color = LANG_COLORS.get(lang, "#38bdf8")
        legend_items.append(
            f'  <g transform="translate({lx}, {ly})">\n'
            f'    <circle cx="6" cy="-4" r="5" fill="{color}"/>\n'
            f'    <text x="18" y="0" class="sans" font-size="12.5" font-weight="600" fill="#e2e8f0">{html.escape(lang)}</text>\n'
            f'    <text x="192" y="0" text-anchor="end" class="mono" font-size="11.5" fill="#94a3b8">{pct:.1f}%</text>\n'
            f'  </g>'
        )

    total_code = format_size(sum(lang_bytes.values()))

    return f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 460 210" width="460" height="210">
  <defs>
    <linearGradient id="cardBgL" x1="0%" y1="0%" x2="100%" y2="100%">
      <stop offset="0%" stop-color="#0b1120"/>
      <stop offset="100%" stop-color="#0f172a"/>
    </linearGradient>
    <clipPath id="barClip">
      <rect x="{bar_x}" y="60" width="{bar_w}" height="11" rx="5.5"/>
    </clipPath>
  </defs>
  <style>
    .sans {{ font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif; }}
    .mono {{ font-family: 'JetBrains Mono', 'Fira Code', Consolas, 'Courier New', monospace; }}
  </style>

  <rect x="1" y="1" width="458" height="208" rx="12" fill="url(#cardBgL)" stroke="#1e3a5f" stroke-width="1.5"/>

  <!-- Header -->
  <text x="26" y="34" class="sans" font-size="15.5" font-weight="700" fill="#38bdf8">Most Used Languages 🧰✨</text>
  <text x="434" y="33" text-anchor="end" class="mono" font-size="10" fill="#64748b">AVIONICS // CODE</text>
  <line x1="26" y1="46" x2="434" y2="46" stroke="#1e293b" stroke-width="1"/>

  <!-- Stacked Language Progress Bar -->
  <rect x="{bar_x}" y="60" width="{bar_w}" height="11" rx="5.5" fill="#1e293b"/>
  <g clip-path="url(#barClip)">
{chr(10).join(bar_segments)}
  </g>

  <!-- 2-Column Language Breakdown -->
{chr(10).join(legend_items)}

  <!-- Footer -->
  <text x="26" y="198" class="mono" font-size="9.5" fill="#475569">ORIGINAL REPOS VOLUME: {total_code}</text>
  <text x="434" y="198" text-anchor="end" class="mono" font-size="9.5" fill="#34d399">NYA~ READY 🐾</text>
</svg>
'''


def main() -> None:
    ASSETS_DIR.mkdir(parents=True, exist_ok=True)
    token = get_token()
    metrics = fetch_metrics(USERNAME, token)

    stats_path = ASSETS_DIR / "stats.svg"
    langs_path = ASSETS_DIR / "top-langs.svg"

    stats_path.write_text(render_stats_svg(metrics), encoding="utf-8")
    langs_path.write_text(render_langs_svg(metrics), encoding="utf-8")
    print(f"Generated {stats_path} and {langs_path} successfully!")
    print("Metrics summary:", json.dumps(metrics, ensure_ascii=False))


if __name__ == "__main__":
    main()
