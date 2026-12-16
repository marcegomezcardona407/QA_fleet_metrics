#!/usr/bin/env python3
"""Release report PDF: GitHub PR/issue counts, issue-based summary, + DC metrics tables (PDF merge)."""

from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

try:
    from dotenv import load_dotenv

    _repo_root = Path(__file__).resolve().parents[1]
    load_dotenv(_repo_root / ".env")
    load_dotenv()
except ImportError:
    pass

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fpdf import FPDF
from fpdf.enums import WrapMode, XPos, YPos
from github import Auth, Github

from qa_tools.prs_merged_issues_closed import (
    TARGET_REPO,
    _parse_date,
    fetch_closed_issues,
    fetch_merged_prs,
)


def _clean_title_light(title: str) -> str:
    """Strip bracket tags for short English-friendly lines."""
    t = title.strip()
    t = re.sub(r"^\s*#?\d+\s*", "", t)
    t = re.sub(r"\[[^\]]+\]\s*", "", t)
    t = re.sub(r"\s+", " ", t).strip(" -:")
    if not t:
        return title.strip()
    return t[0].upper() + t[1:] if len(t) > 1 else t.upper()


def _issues_to_release_summary_bullets(
    closed_issues: list[tuple[int, str, str, str | None]],
    *,
    max_bullets: int = 4,
) -> list[str]:
    """Up to N bullets derived from closed issue titles (no API body; heuristic)."""
    if not closed_issues:
        return []
    bullets: list[str] = []
    seen: set[str] = set()
    for _num, title, _url, _closed in closed_issues:
        cleaned = _clean_title_light(title)
        key = cleaned.lower()[:120]
        if key in seen:
            continue
        seen.add(key)
        bullets.append(f"Addresses work tracked as: {cleaned}.")
        if len(bullets) >= max_bullets:
            break
    return bullets


def _pdf_safe(s: str) -> str:
    """fpdf2 Helvetica: latin-1 only; normalize arrows and smart quotes."""
    if not s:
        return s
    trans = str.maketrans(
        {
            "\u2192": "->",
            "\u2190": "<-",
            "\u2014": "--",
            "\u2013": "-",
            "\u2019": "'",
            "\u2018": "'",
            "\u201c": '"',
            "\u201d": '"',
            "\u2026": "...",
            "\u00a0": " ",
        }
    )
    return s.translate(trans).encode("latin-1", "replace").decode("latin-1")


def _write_release_pdf(
    path: Path,
    *,
    release_title: str,
    repo: str,
    start_label: str,
    end_label: str,
    n_prs: int,
    n_issues: int,
    issue_summary_bullets: list[str],
    pr_lines: list[str],
    issue_lines: list[str],
    has_dc_attachment: bool,
) -> None:
    pdf = FPDF(orientation="P", unit="mm", format="A4")
    pdf.set_auto_page_break(auto=True, margin=15)
    pdf.add_page()
    pdf.set_font("Helvetica", "B", 18)
    pdf.cell(0, 10, _pdf_safe(release_title), new_x=XPos.LMARGIN, new_y=YPos.NEXT, align="C")
    pdf.ln(4)
    pdf.set_font("Helvetica", "", 11)
    pdf.cell(0, 6, _pdf_safe(f"Repository: {repo}"), new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.cell(
        0,
        6,
        _pdf_safe(f"Release window: {start_label}  ->  {end_label}"),
        new_x=XPos.LMARGIN,
        new_y=YPos.NEXT,
    )
    pdf.ln(6)

    pdf.set_font("Helvetica", "B", 14)
    pdf.cell(0, 8, _pdf_safe("Overview"), new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.set_font("Helvetica", "", 11)
    summary = (
        f"This release window includes {n_prs} merged pull request(s) and {n_issues} closed issue(s)."
    )
    pdf.multi_cell(
        0,
        7,
        text=_pdf_safe(summary),
        new_x=XPos.LMARGIN,
        new_y=YPos.NEXT,
    )
    pdf.ln(4)

    pdf.set_font("Helvetica", "B", 14)
    pdf.cell(0, 8, _pdf_safe("What this release is about (from closed issues)"), new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.set_font("Helvetica", "", 11)
    if issue_summary_bullets:
        for b in issue_summary_bullets:
            pdf.multi_cell(
                0,
                7,
                text=_pdf_safe(b),
                new_x=XPos.LMARGIN,
                new_y=YPos.NEXT,
                wrapmode=WrapMode.CHAR,
            )
    else:
        pdf.multi_cell(
            0,
            7,
            text=_pdf_safe("No issues were closed in this window, so no issue-based summary is shown."),
            new_x=XPos.LMARGIN,
            new_y=YPos.NEXT,
        )
    pdf.ln(4)

    pdf.set_font("Helvetica", "B", 14)
    pdf.cell(0, 8, _pdf_safe("Merged pull requests"), new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.set_font("Helvetica", "", 11)

    if not pr_lines:
        pdf.set_font("Helvetica", "I", 11)
        pdf.multi_cell(
            0,
            7,
            text=_pdf_safe("No pull requests were merged in this window."),
            new_x=XPos.LMARGIN,
            new_y=YPos.NEXT,
        )
        pdf.ln(2)
    else:
        pdf.set_font("Helvetica", "", 11)
        for line in pr_lines:
            pdf.multi_cell(
                0,
                7,
                text=_pdf_safe(line),
                new_x=XPos.LMARGIN,
                new_y=YPos.NEXT,
                wrapmode=WrapMode.CHAR,
            )
        pdf.ln(2)

    if issue_lines:
        pdf.set_font("Helvetica", "B", 13)
        pdf.cell(0, 8, _pdf_safe("Closed issues (reference)"), new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        pdf.set_font("Helvetica", "", 11)
        pdf.ln(1)
        for line in issue_lines:
            pdf.multi_cell(
                0,
                7,
                text=_pdf_safe(line),
                new_x=XPos.LMARGIN,
                new_y=YPos.NEXT,
                wrapmode=WrapMode.CHAR,
            )
        pdf.ln(2)

    pdf.set_font("Helvetica", "B", 14)
    pdf.cell(0, 8, _pdf_safe("Autonomy Trial (DC) metrics"), new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.set_font("Helvetica", "", 11)
    if has_dc_attachment:
        pdf.multi_cell(
            0,
            7,
            text=_pdf_safe(
                "From the following page, this document includes DC metric tables for the robots and time range "
                "you specified when generating the report."
            ),
            new_x=XPos.LMARGIN,
            new_y=YPos.NEXT,
        )
    else:
        pdf.multi_cell(
            0,
            7,
            text=_pdf_safe(
                "No DC tables are attached. Re-run with DC enabled interactively, or pass --robots "
                "(and optionally --metrics-start / --metrics-end), or use --no-prompt with --robots."
            ),
            new_x=XPos.LMARGIN,
            new_y=YPos.NEXT,
        )

    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        path.unlink()
    pdf.output(str(path))


def _merge_pdfs(paths_in_order: list[Path], out_path: Path) -> None:
    try:
        from pypdf import PdfReader, PdfWriter
    except ImportError as e:
        print("Instala pypdf: pip install pypdf", file=sys.stderr)
        raise e

    writer = PdfWriter()
    for p in paths_in_order:
        if not p.exists():
            raise FileNotFoundError(p)
        reader = PdfReader(str(p))
        for page in reader.pages:
            writer.add_page(page)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    if out_path.exists():
        out_path.unlink()
    with open(out_path, "wb") as f:
        writer.write(f)


def _prompt_dc_config(
    release_start: str,
    release_end: str,
    *,
    metrics_start: str | None,
    metrics_end: str | None,
) -> tuple[str, str, str]:
    """Returns (robots_csv, metrics_start, metrics_end). robots may be empty."""
    print("\n--- Autonomy Trial (DC) metrics ---")
    ans = input("Attach DC metric tables to this PDF? [y/N]: ").strip().lower()
    if ans not in ("s", "si", "sí", "y", "yes"):
        return "", release_start, release_end

    robots_in = input("Robot IDs (comma-separated, e.g. R101,R102): ").strip()
    if not robots_in:
        print("No robots entered; PDF will not include DC tables.", file=sys.stderr)
        return "", release_start, release_end

    d_start = (metrics_start or release_start).strip()
    d_end = (metrics_end or release_end).strip()
    hint_start = d_start or release_start
    hint_end = d_end or release_end
    ms = input(f"DC window - start [Enter = {hint_start}]: ").strip()
    if ms:
        d_start = ms
    me = input(f"DC window - end [Enter = {hint_end}]: ").strip()
    if me:
        d_end = me
    return robots_in, d_start, d_end


def main() -> None:
    p = argparse.ArgumentParser(
        description="Release report PDF: PR/issue counts, issue-based summary, optional DC tables (merged PDF)."
    )
    p.add_argument("--start", required=True, help="GitHub window start (YYYY-MM-DD or with time)")
    p.add_argument("--end", required=True, help="GitHub window end")
    p.add_argument("--repo", default=TARGET_REPO, help="Repo owner/name (default: QA_TARGET_REPO)")
    p.add_argument("--title", default="Release report", help="Cover title for the PDF")
    p.add_argument("-o", "--output", default="out/release_report.pdf", help="PDF final")
    p.add_argument(
        "--robots",
        default=None,
        help="Comma-separated robots for DC; if set, runs run_all_metrics_to_pdf and merges it.",
    )
    p.add_argument(
        "--metrics-start",
        default=None,
        help="DC metrics window start (default: same as --start)",
    )
    p.add_argument(
        "--metrics-end",
        default=None,
        help="DC metrics window end (default: same as --end)",
    )
    p.add_argument(
        "--metrics-csv-dir",
        default=None,
        help="Folder with robot_state_events.csv and bot_events.csv (e.g. from the fleet simulator). "
        "Builds the DC tables from those files instead of BigQuery; --robots becomes optional.",
    )
    p.add_argument("--max-bullets", type=int, default=40, help="Max PRs and issues listed (default 40)")
    p.add_argument(
        "--no-prompt",
        action="store_true",
        help="Non-interactive: no DC prompt; use --robots to attach DC (for CI).",
    )
    args = p.parse_args()
    if not args.repo:
        p.error("Pass --repo owner/name or set QA_TARGET_REPO.")

    token = (os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN") or "").strip().lstrip("\ufeff")
    if not token:
        print("Set GITHUB_TOKEN (or GH_TOKEN).", file=sys.stderr)
        sys.exit(1)

    robots = (args.robots or "").strip()
    metrics_start = args.metrics_start
    metrics_end = args.metrics_end

    # Preguntar por DC antes de llamar a GitHub/BQ (solo en terminal interactiva y sin --robots).
    interactive_dc = not args.no_prompt and sys.stdin.isatty() and not robots and not args.metrics_csv_dir
    if interactive_dc:
        robots, metrics_start, metrics_end = _prompt_dc_config(
            args.start,
            args.end,
            metrics_start=args.metrics_start,
            metrics_end=args.metrics_end,
        )
    elif not robots and (args.metrics_start or args.metrics_end):
        print(
            "You passed --metrics-start/--metrics-end without --robots; DC will not be generated.",
            file=sys.stderr,
        )

    if metrics_start is None:
        metrics_start = args.start
    if metrics_end is None:
        metrics_end = args.end

    start_gh = _parse_date(args.start)
    end_gh = _parse_date(args.end)
    repo = args.repo.strip()

    g = Github(auth=Auth.Token(token))
    merged_prs = fetch_merged_prs(g, repo, start_gh, end_gh)
    closed_issues = fetch_closed_issues(g, repo, start_gh, end_gh)

    n_prs = len(merged_prs)
    n_issues = len(closed_issues)

    pr_lines: list[str] = []
    for i, (num, title, _url, _closed) in enumerate(merged_prs[: max(0, args.max_bullets)], start=1):
        pr_lines.append(f"{i}. PR #{num}: {title.strip()}")

    issue_summary_bullets = _issues_to_release_summary_bullets(closed_issues, max_bullets=4)

    issue_lines: list[str] = []
    for i, (num, title, _url, _closed) in enumerate(closed_issues[: max(0, args.max_bullets)], start=1):
        issue_lines.append(f"{i}. Issue #{num}: {title.strip()}")

    dc_pdf: Path | None = None

    root = Path(__file__).resolve().parents[1]
    out_final = Path(args.output).expanduser()
    out_final.parent.mkdir(parents=True, exist_ok=True)
    tmp_dir = Path(tempfile.mkdtemp(prefix="release_report_"))
    cover_pdf = tmp_dir / "cover.pdf"

    try:
        if args.metrics_csv_dir:
            from scripts.run_metrics_from_csv import build_pdf

            csv_dir = Path(args.metrics_csv_dir).expanduser()
            dc_pdf = build_pdf(
                csv_dir / "robot_state_events.csv",
                csv_dir / "bot_events.csv",
                tmp_dir / "dc_metrics.pdf",
                robots=[r.strip().upper() for r in robots.split(",") if r.strip()] or None,
                start=args.metrics_start,
                end=args.metrics_end,
            )
        elif robots:
            dc_pdf = tmp_dir / "dc_metrics.pdf"
            cmd = [
                sys.executable,
                str(root / "scripts" / "run_all_metrics_to_pdf.py"),
                "--robots",
                robots,
                "--start",
                metrics_start,
                "--end",
                metrics_end,
                "-o",
                str(dc_pdf),
            ]
            subprocess.run(cmd, check=True, cwd=str(root))

        _write_release_pdf(
            cover_pdf,
            release_title=args.title,
            repo=repo,
            start_label=args.start,
            end_label=args.end,
            n_prs=n_prs,
            n_issues=n_issues,
            issue_summary_bullets=issue_summary_bullets,
            pr_lines=pr_lines,
            issue_lines=issue_lines,
            has_dc_attachment=dc_pdf is not None,
        )

        if dc_pdf is not None:
            _merge_pdfs([cover_pdf, dc_pdf], out_final)
        else:
            cover_pdf.replace(out_final)
    finally:
        import shutil

        shutil.rmtree(tmp_dir, ignore_errors=True)

    print(f"Wrote {out_final}")


if __name__ == "__main__":
    main()
