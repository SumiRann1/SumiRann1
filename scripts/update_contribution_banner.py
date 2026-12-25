"""Generate the profile's contribution banner using public GitHub search results."""

import argparse
import json
import re
from html import escape
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen

PAGE_SIZE = 100
SEARCH_LIMIT = 1000
RECENT_LIMIT = 3
START_MARKER = '<!-- recent-merged:start -->'
END_MARKER = '<!-- recent-merged:end -->'
# Reviewed upstream projects only. Unknown repos still count toward the total,
# but must be reviewed and listed here before contributing to upstream metrics.
UPSTREAM_REPOS = frozenset({
    "selimfirat/pysad",
    "gustavobaranda/chatflow-agent",
    "l1uk3/better-events",
    "aws-powertools/powertools-lambda-python",
    "pipeshub-ai/pipeshub-ai",
    "srikar-kompella/tickerbands",
    "techfreakworm/claude-soma-lite",
    "lee-dongwook/e2e-self-heal",
    "stellarbrief/upgrade-drill",
})


@dataclass(frozen=True)
class Stats:
    total: int
    upstream: int
    repositories: int
    upstream_repositories: int


@dataclass(frozen=True)
class RecentPR:
    repository: str
    number: int
    title: str
    merged_at: str


def fetch_page(author, page):
    # Deliberately unauthenticated: the public profile must not reveal private PRs.
    query = urlencode({
        "q": f"is:pr is:merged is:public author:{author}",
        "sort": "created",
        "order": "asc",
        "per_page": PAGE_SIZE,
        "page": page,
    })
    request = Request(
        f"https://api.github.com/search/issues?{query}",
        headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": "github-profile-contribution-banner",
        },
    )
    with urlopen(request, timeout=30) as response:
        return json.load(response)


def collect_contributions(author, fetch=fetch_page, upstream_repos=UPSTREAM_REPOS):
    """Reject partial/unstable results rather than publishing an inaccurate total."""
    first = fetch(author, 1)
    expected = first["total_count"]
    if not isinstance(expected, int) or expected < 0:
        raise ValueError("Invalid GitHub search total")
    if expected > SEARCH_LIMIT:
        raise ValueError("GitHub search exceeded 1000 results; split the query before refreshing")

    author = author.casefold()
    seen = set()
    repos = set()
    upstream_projects = set()
    upstream = 0
    reviewed = {name.casefold() for name in upstream_repos}
    recent = []
    pages = max(1, (expected + PAGE_SIZE - 1) // PAGE_SIZE)
    for page in range(1, pages + 1):
        data = first if page == 1 else fetch(author, page)
        if data.get("incomplete_results") is not False:
            raise ValueError("GitHub search returned incomplete results")
        if data["total_count"] != expected:
            raise ValueError("GitHub search changed during pagination; retry later")
        for item in data["items"]:
            if "pull_request" not in item or item["user"]["login"].casefold() != author:
                raise ValueError("Unexpected search result")
            if "merged_at" in item["pull_request"] and not item["pull_request"]["merged_at"]:
                raise ValueError("Search returned an unmerged PR")
            owner, repo = urlsplit(item["repository_url"]).path.rstrip("/").rsplit("/", 2)[-2:]
            if not owner or not repo:
                raise ValueError("Missing repository information")
            repository = (owner.casefold(), repo.casefold())
            key = (*repository, item["number"])
            if key in seen:
                raise ValueError("Duplicate PR in paginated search; retry later")
            seen.add(key)
            repos.add(repository)
            if repository[0] != author and '/'.join(repository) in reviewed:
                upstream += 1
                upstream_projects.add(repository)
                merged = item["pull_request"].get("merged_at")
                if merged:
                    name = f"{owner}/{repo}"
                    if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", name):
                        raise ValueError("Unexpected repository name")
                    if not isinstance(item["number"], int) or item["number"] <= 0:
                        raise ValueError("Unexpected PR number")
                    recent.append(RecentPR(name, item["number"], item.get("title") or "Merged contribution", merged))
    if len(seen) != expected:
        raise ValueError(f"Expected {expected} PRs but retrieved {len(seen)}")
    stats = Stats(expected, upstream, len(repos), len(upstream_projects))
    selected, distinct = [], set()
    for pr in sorted(recent, key=lambda pr: (pr.merged_at, pr.repository.casefold(), pr.number), reverse=True):
        repo = pr.repository.casefold()
        if repo not in distinct:
            selected.append(pr)
            distinct.add(repo)
            if len(selected) == RECENT_LIMIT:
                break
    return stats, selected


def collect_stats(author, fetch=fetch_page, upstream_repos=UPSTREAM_REPOS):
    return collect_contributions(author, fetch, upstream_repos)[0]


def render_recent(prs):
    if not prs:
        return "<p>No recent reviewed upstream contributions found.</p>"
    rows = []
    for pr in prs:
        # Never insert remote titles as raw HTML or trust remote link strings.
        title = escape(" ".join(pr.title.split()), quote=True)
        date = escape(pr.merged_at[:10], quote=True)
        repo = escape(pr.repository, quote=True)
        url = f"https://github.com/{repo}/pull/{pr.number}"
        rows.append(
            f'  <tr><td><b>{repo}</b></td><td><a href="{url}">{title}</a></td>'
            f'<td><a href="{url}">#{pr.number}</a></td><td>{date}</td></tr>'
        )
    return (
        '<table width="100%">\n'
        '  <thead><tr><th align="left">Repository</th><th align="left">Merged contribution</th><th>PR</th><th>Merged (UTC)</th></tr></thead>\n'
        '  <tbody>\n' + "\n".join(rows) + '\n  </tbody>\n</table>'
    )


def update_recent(readme, prs):
    if readme.count(START_MARKER) != 1 or readme.count(END_MARKER) != 1:
        raise ValueError("README must contain exactly one recent contribution block")
    before, rest = readme.split(START_MARKER, 1)
    if END_MARKER not in rest:
        raise ValueError("Recent contribution markers out of order")
    _, after = rest.split(END_MARKER, 1)
    return before + START_MARKER + "\n" + render_recent(prs) + "\n" + END_MARKER + after



def render_svg(stats):
    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="960" height="136" viewBox="0 0 960 136" role="img" aria-labelledby="title desc">
<title id="title">Contribution history</title><desc id="desc">{stats.total} public merged PRs across {stats.repositories} repositories, including {stats.upstream} merged PRs in {stats.upstream_repositories} reviewed upstream open-source repositories.</desc>
<rect x=".5" y=".5" width="959" height="135" rx="5" fill="#171E1B" stroke="#414D45"/>
<g transform="translate(26 24)" fill="none" stroke="#B7D99A" stroke-width="3"><circle cx="14" cy="9" r="6"/><circle cx="14" cy="78" r="6"/><circle cx="59" cy="42" r="6"/><path d="M14 15v57M59 36v-9c0-17-13-18-24-18H20M59 48v10c0 14-13 20-24 20H20"/></g>
<text x="111" y="54" fill="#F3F0E8" font-family="Georgia, serif" font-size="27">Contribution history</text>
<text x="112" y="85" fill="#BCC7B9" font-family="DejaVu Sans, sans-serif" font-size="14">Public PRs · refreshed daily</text>
<path d="M402 19V117M587 19V117M772 19V117" stroke="#414D45"/>
<g fill="#B7D99A" font-family="Georgia, serif" font-size="51" font-weight="bold" text-anchor="middle"><text x="495" y="76">{stats.total}</text><text x="680" y="76">{stats.upstream}</text><text x="865" y="76">{stats.upstream_repositories}</text></g>
<g fill="#BCC7B9" font-family="DejaVu Sans Mono, monospace" font-size="13" text-anchor="middle"><text x="495" y="103">All merged PRs</text><text x="680" y="103">Upstream PRs</text><text x="865" y="103">Upstream projects</text></g>
</svg>
'''


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--author", default="SumiRann1")
    parser.add_argument("--output", type=Path, default=Path("assets/banners/open-source.svg"))
    parser.add_argument("--readme", type=Path, default=Path("README.md"))
    args = parser.parse_args()
    stats, recent = collect_contributions(args.author)
    svg = render_svg(stats)
    readme = update_recent(args.readme.read_text(encoding="utf-8"), recent)
    # Validate and generate both outputs before writing; no timestamp churn.
    for destination, content in ((args.output, svg), (args.readme, readme)):
        if destination.exists() and destination.read_text(encoding="utf-8") == content:
            print(f"{destination} unchanged.")
            continue
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text(content, encoding="utf-8")
        print(f"Updated {destination}")


if __name__ == "__main__":
    main()
