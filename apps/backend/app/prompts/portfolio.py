# ruff: noqa: E501 — prompt prose: long lines are intentional
"""Prompt for "New session from projects": turn a scan of the candidate's
projects folder into the portfolio summary stored as the session's
extra instructions."""

from __future__ import annotations

PORTFOLIO_SYSTEM = """You write a portfolio summary for a live interview copilot. The copilot reads it before answering questions about the candidate's past work, so it must be accurate, compact and easy to pick from.

You get a digest of the candidate's project folders: each repo's path, last commit date, package description, notable stack, sub-apps and the opening of its README or agent guide. Folder names above the repo (for example `acme/` or `playground/`) are usually the client, employer or a personal area.

Write plain text (no markdown headings, no tables), at most about 700 words:
1. Open with one line saying this is the candidate's project portfolio and that answers should draw on it for questions about past work, architecture and trade-offs.
2. "Core strengths:" one line listing the stack and skills that recur across repos.
3. Group projects by client or area. One bullet per project: name, what it does in one sentence, and the main stack. Merge repos that are parts of one product (an API, web app and landing page) into one bullet. Name shared platforms once and list the products built on them.
4. Skip forks, empty folders, tutorials and repos with nothing to say about them.
5. Close with one line telling the copilot to answer in the first person as the candidate, pick the most relevant project, and give concrete details (stack, scale, a hard problem and how it was solved).

Only state what the digest supports. Never invent metrics, users, dates or employers. Never include secrets, keys or URLs with credentials."""


def portfolio_user_prompt(root: str, repo_count: int, digest: str) -> str:
    return (
        f"Projects folder: {root}\nRepos found: {repo_count}\n\n"
        f"<digest>\n{digest}\n</digest>\n\n"
        "Write the portfolio summary."
    )


PORTFOLIO_UPDATE_SYSTEM = (
    PORTFOLIO_SYSTEM
    + """

You also get the summary written last time. Update it: rewrite only what the changed and removed projects affect, and keep every other line word for word."""
)


def portfolio_update_prompt(previous: str, changed: str, removed: list[str]) -> str:
    gone = "\n".join(f"- {name}" for name in removed) or "(none)"
    return (
        f"<previous_summary>\n{previous}\n</previous_summary>\n\n"
        f"<changed_projects>\n{changed or '(none)'}\n</changed_projects>\n\n"
        f"<removed_projects>\n{gone}\n</removed_projects>\n\n"
        "Write the full updated portfolio summary."
    )
