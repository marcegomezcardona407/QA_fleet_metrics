#!/usr/bin/env python3
"""List PRs merged and issues closed in a date range for one GitHub repository."""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

try:
    from dotenv import load_dotenv

    _repo_root = Path(__file__).resolve().parents[1]
    load_dotenv(_repo_root / ".env")
    load_dotenv()
except ImportError:
    pass

try:
    from github import Auth, Github
except ImportError:
    print("Instala PyGithub: pip install PyGithub", file=sys.stderr)
    sys.exit(1)

# Repository to audit (owner/name). Set QA_TARGET_REPO in .env or pass --repo.
TARGET_REPO = os.environ.get("QA_TARGET_REPO", "").strip()


def _parse_date(s: str) -> str:
    """Return YYYY-MM-DD from datetime or date string."""
    s = s.strip().split()[0]
    if len(s) == 10:
        return s
    if len(s) > 10:
        return s[:10]
    return s


def fetch_merged_prs(g: Github, repo_name: str, start_date: str, end_date: str) -> list[tuple[int, str, str, str | None]]:
    """Returns list of (number, title, url, closed_at)."""
    q = f"repo:{repo_name} is:pr is:merged merged:{start_date}..{end_date}"
    out = []
    for issue in g.search_issues(q, sort="updated", order="desc"):
        # search_issues returns Issue; for PRs closed_at is the merge time
        closed = issue.closed_at.strftime("%Y-%m-%d %H:%M") if issue.closed_at else None
        out.append((issue.number, issue.title, issue.html_url, closed))
    return out


def fetch_closed_issues(g: Github, repo_name: str, start_date: str, end_date: str) -> list[tuple[int, str, str, str | None]]:
    """Returns list of (number, title, url, closed_at). Excludes PRs (only issues)."""
    q = f"repo:{repo_name} is:issue is:closed closed:{start_date}..{end_date}"
    out = []
    for issue in g.search_issues(q, sort="updated", order="desc"):
        closed = issue.closed_at.strftime("%Y-%m-%d %H:%M") if issue.closed_at else None
        out.append((issue.number, issue.title, issue.html_url, closed))
    return out


def main() -> None:
    token = os.environ.get("GITHUB_TOKEN")
    if not token:
        print("Define GITHUB_TOKEN (env) con un token de GitHub con permiso repo.", file=sys.stderr)
        sys.exit(1)

    p = argparse.ArgumentParser(description="PRs mergeados e issues cerrados en un rango de fechas")
    p.add_argument("--start", required=True, help="Fecha inicio (YYYY-MM-DD o YYYY-MM-DD HH:MM:SS)")
    p.add_argument("--end", required=True, help="Fecha fin (YYYY-MM-DD o YYYY-MM-DD HH:MM:SS)")
    p.add_argument("--repo", default=TARGET_REPO, help="Repo owner/name (default: QA_TARGET_REPO)")
    p.add_argument("-o", "--output", choices=["text", "csv", "titles"], default="text", help="Salida: text, csv o titles")
    args = p.parse_args()
    if not args.repo:
        p.error("Pasa --repo owner/name o define QA_TARGET_REPO.")

    start_date = _parse_date(args.start)
    end_date = _parse_date(args.end)

    g = Github(auth=Auth.Token(token))
    repo_name = args.repo.strip()

    print(f"Rango: {start_date} .. {end_date}  |  Repo: {repo_name}\n", file=sys.stderr)

    merged_prs = fetch_merged_prs(g, repo_name, start_date, end_date)
    closed_issues = fetch_closed_issues(g, repo_name, start_date, end_date)

    if args.output == "csv":
        import csv
        w = csv.writer(sys.stdout)
        w.writerow(["type", "number", "title", "url", "closed_at"])
        for number, title, url, closed_at in merged_prs:
            w.writerow(["pr", number, title, url, closed_at or ""])
        for number, title, url, closed_at in closed_issues:
            w.writerow(["issue", number, title, url, closed_at or ""])
        return

    if args.output == "titles":
        print("--- PRs mergeados ---")
        if not merged_prs:
            print("(ninguno)")
        else:
            for i, (number, title, _, _) in enumerate(merged_prs, 1):
                print(f"{i}. #{number}  {title}")

        print()
        print("--- Issues cerrados ---")
        if not closed_issues:
            print("(ninguno)")
        else:
            for i, (number, title, _, _) in enumerate(closed_issues, 1):
                print(f"{i}. #{number}  {title}")
        return

    print("--- PRs mergeados ---")
    if not merged_prs:
        print("(ninguno)")
    else:
        for i, (number, title, url, closed_at) in enumerate(merged_prs, 1):
            print(f"{i}. #{number}  {title}")
            print(f"   URL: {url}")
            if closed_at:
                print(f"   Mergeado: {closed_at}")
            print()

    print("--- Issues cerrados ---")
    if not closed_issues:
        print("(ninguno)")
    else:
        for i, (number, title, url, closed_at) in enumerate(closed_issues, 1):
            print(f"{i}. #{number}  {title}")
            print(f"   URL: {url}")
            if closed_at:
                print(f"   Cerrado: {closed_at}")
            print()

    print(f"Total PRs mergeados: {len(merged_prs)}  |  Total issues cerrados: {len(closed_issues)}", file=sys.stderr)


if __name__ == "__main__":
    main()
