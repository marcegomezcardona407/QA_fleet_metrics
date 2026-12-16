#!/usr/bin/env python3
"""List open PRs that have state_ready_to_test and lack state_tech_check, with reviewers (excluding you)."""

from __future__ import annotations

import json
import os
import sys
import urllib.request
from pathlib import Path

try:
    from slack_sdk import WebClient  # type: ignore
except ImportError:
    WebClient = None

try:
    from dotenv import load_dotenv

    _repo_root = Path(__file__).resolve().parents[1]
    load_dotenv(_repo_root / ".env")
    load_dotenv()
except ImportError:
    pass

try:
    from github import Auth, BadCredentialsException, Github
except ImportError:
    print("Instala PyGithub: pip install PyGithub", file=sys.stderr)
    sys.exit(1)

# Repository to audit (owner/name). Set QA_TARGET_REPO in .env.
TARGET_REPO = os.environ.get("QA_TARGET_REPO", "").strip()
LABEL_HAVE = "state_ready_to_test"  # el PR debe tener este label
LABEL_MISSING = "state_tech_check"  # y no tener este
# Tu propio login (no te listas como reviewer). Varios separados por coma.
EXCLUDE_REVIEWERS = {x.strip().lower() for x in os.environ.get("QA_EXCLUDE_REVIEWERS", "marcegomezcardona407").split(",") if x.strip()}


def _load_reviewer_names() -> dict[str, str]:
    """GitHub login -> nombre para mostrar en Slack.

    Se lee de un JSON local que no se sube al repo (por defecto reviewers.json en la raíz;
    otra ruta con QA_REVIEWERS_FILE). Ver reviewers.example.json.
    """
    path = Path(os.environ.get("QA_REVIEWERS_FILE") or Path(__file__).resolve().parents[1] / "reviewers.json")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return {str(k).lower(): str(v) for k, v in data.items()} if isinstance(data, dict) else {}


GITHUB_TO_NAME: dict[str, str] = _load_reviewer_names()


def _reviewers_to_mentions(reviewers: list[str]) -> str:
    """Convierte logins GitHub a @nombre (como quieres que salga al copiar/pegar)."""
    out = []
    for login in reviewers:
        name = GITHUB_TO_NAME.get(login.lower())
        out.append(f"@{name}" if name else f"@{login}")
    return " ".join(out) if out else "(sin otros reviewers)"


def _build_slack_text(matching: list[tuple[int, str, str, list[str]]]) -> str:
    lines = [
        f"*PRs con `{LABEL_HAVE}` y sin `{LABEL_MISSING}` ({len(matching)}):*",
        "",
    ]
    for i, (number, title, url, reviewers) in enumerate(matching, 1):
        rev_str = _reviewers_to_mentions(reviewers)
        lines.append(f"{i}. <{url}|#{number} {title}>")
        lines.append(f"   Reviewers: {rev_str}")
        lines.append("")
    return "\n".join(lines)


def _send_slack_webhook(webhook_url: str, matching: list[tuple[int, str, str, list[str]]]) -> None:
    """Envía resumen a Slack vía Incoming Webhook."""
    body = json.dumps({"text": _build_slack_text(matching)}).encode("utf-8")
    req = urllib.request.Request(
        webhook_url,
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=10) as r:
        if r.status != 200:
            raise RuntimeError(f"Slack webhook returned {r.status}")


def _normalize_github_token(raw: str) -> str:
    """Quita BOM, \\r (Windows), saltos y comillas típicas del .env/editor."""
    t = raw.strip().lstrip("\ufeff").replace("\r", "").replace("\n", "")
    if len(t) >= 2 and t[0] == t[-1] and t[0] in "\"'":
        t = t[1:-1].strip().replace("\r", "")
    return t


def _send_slack_token(token: str, channel: str, matching: list[tuple[int, str, str, list[str]]]) -> None:
    """Envía resumen a Slack usando Web API (bot token)."""
    if WebClient is None:
        raise RuntimeError("slack_sdk no instalado")
    client = WebClient(token=token)
    client.chat_postMessage(channel=channel, text=_build_slack_text(matching))


def main() -> None:
    # .env debe mandar sobre un GITHUB_TOKEN viejo en la shell (causa típica de 401 tras rotar token).
    try:
        from dotenv import load_dotenv

        load_dotenv(Path(__file__).resolve().parents[1] / ".env", override=True)
    except ImportError:
        pass

    token = _normalize_github_token(
        os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN") or ""
    )
    if not token or token in ("ghp_omit", "your_token_here"):
        print(
            "Falta token: exporta GITHUB_TOKEN (o GH_TOKEN) con un PAT válido.\n"
            "Tip: ponlo en la raíz del repo en .env como GITHUB_TOKEN=ghp_...\n"
            "Classic PAT: scope repo. Fine-grained: lectura de pull requests del repo en QA_TARGET_REPO.",
            file=sys.stderr,
        )
        sys.exit(1)

    if not TARGET_REPO:
        print("Define QA_TARGET_REPO=owner/name en .env (el repo a revisar).", file=sys.stderr)
        sys.exit(1)

    g = Github(auth=Auth.Token(token))
    try:
        repo = g.get_repo(TARGET_REPO)
    except BadCredentialsException:
        env_file = Path(__file__).resolve().parents[1] / ".env"
        prefix = token[:7] if len(token) >= 7 else token
        print(
            "GitHub 401 Bad credentials: GitHub rechazó el PAT (no es válido o fue revocado).\n"
            f"Diagnóstico (sin filtrar secreto): len={len(token)} prefijo={prefix!r} .env existe={env_file.is_file()}\n"
            "- Rota el token en GitHub y pega el nuevo en .env (raíz del repo), formato: GITHUB_TOKEN=ghp_...\n"
            "- Sin comillas ni espacios alrededor del =.\n"
            "- Classic: scope **repo** (repo privado). Fine-grained: org + repo de QA_TARGET_REPO + lectura de PRs.\n"
            "- Org con SSO: en el PAT → Configure SSO → Authorize.\n"
            "- Prueba con el mismo valor que .env:\n"
            f"  export GITHUB_TOKEN=$(grep '^GITHUB_TOKEN=' {env_file} | cut -d= -f2-)\n"
            '  curl -sS -H "Authorization: Bearer $GITHUB_TOKEN" https://api.github.com/user | head -c 120; echo\n',
            file=sys.stderr,
        )
        sys.exit(1)
    prs = repo.get_pulls(state="open")

    matching = []
    for pr in prs:
        labels = [lb.name for lb in pr.get_labels()]
        if LABEL_HAVE not in labels or LABEL_MISSING in labels:
            continue
        reviewers = [r.login for r in pr.requested_reviewers if r.login not in EXCLUDE_REVIEWERS]
        matching.append((pr.number, pr.title, pr.html_url, reviewers))

    slack_token = os.environ.get("SLACK_BOT_TOKEN")
    slack_channel = os.environ.get("SLACK_CHANNEL")
    webhook = os.environ.get("SLACK_WEBHOOK_URL")

    if not matching:
        print(f"No hay PRs con label '{LABEL_HAVE}' y sin '{LABEL_MISSING}'.")
        text = f"Nada pendiente: todos los PRs con `{LABEL_HAVE}` tienen `{LABEL_MISSING}`."
        try:
            if slack_token and slack_channel:
                _send_slack_token(slack_token, slack_channel, [])
            elif webhook:
                body = json.dumps({"text": text}).encode("utf-8")
                req = urllib.request.Request(webhook, data=body, headers={"Content-Type": "application/json"}, method="POST")
                urllib.request.urlopen(req, timeout=10)
        except Exception as e:
            print(f"Slack: {e}", file=sys.stderr)
        return

    print(f"PRs con '{LABEL_HAVE}' y sin '{LABEL_MISSING}' ({len(matching)}):\n")
    for i, (number, title, url, reviewers) in enumerate(matching, 1):
        rev_str = _reviewers_to_mentions(reviewers)
        print(f"{i}. #{number}  {title}")
        print(f"   URL: {url}")
        print(f"   Reviewer(s): {rev_str}")
        print()

    try:
        if slack_token and slack_channel:
            _send_slack_token(slack_token, slack_channel, matching)
            print("Enviado a Slack (bot token).")
        elif webhook:
            _send_slack_webhook(webhook, matching)
            print("Enviado a Slack (webhook).")
    except Exception as e:
        print(f"Slack: {e}", file=sys.stderr)


if __name__ == "__main__":
    main()
