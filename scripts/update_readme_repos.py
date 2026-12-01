"""
自动拉取 GitHub 用户的公开原创仓库列表，并更新 README.md 中标记区块的项目展示。
零第三方依赖，仅使用 Python 3 标准库，适配 GitHub Actions 定时运行。
"""

import json
import os
import re
import urllib.parse
import urllib.request
from pathlib import Path

START_MARKER = "<!-- REPOS:START -->"
END_MARKER = "<!-- REPOS:END -->"
README_PATH = Path("README.md")


def fetch_public_repos(username: str, token: str = "") -> list[dict]:
    """通过 GitHub REST API 分页获取用户所有公开原创、未归档仓库（按最近推送时间倒序）。"""
    repos: list[dict] = []
    page = 1

    while True:
        params = urllib.parse.urlencode(
            {
                "type": "owner",
                "sort": "pushed",
                "direction": "desc",
                "per_page": 100,
                "page": page,
            }
        )
        url = f"https://api.github.com/users/{username}/repos?{params}"
        headers = {
            "Accept": "application/vnd.github+json",
            "User-Agent": f"{username}-Profile-Repo-Sync",
        }
        if token:
            headers["Authorization"] = f"Bearer {token}"

        req = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(req, timeout=20) as resp:
            batch = json.loads(resp.read().decode("utf-8"))

        if not batch:
            break

        for repo in batch:
            # 过滤私有仓库、Fork 仓库、归档仓库以及 Profile 同名仓库本身
            if repo.get("private") or repo.get("fork") or repo.get("archived"):
                continue
            if repo.get("name", "").lower() == username.lower():
                continue
            repos.append(repo)

        if len(batch) < 100:
            break
        page += 1

    # 按最近推送时间倒序排列，确保最新活跃的仓库排在最前面
    repos.sort(key=lambda r: r.get("pushed_at") or "", reverse=True)
    return repos


def render_repo_list(repos: list[dict], max_items: int = 12) -> str:
    """将仓库列表渲染为简洁的 Markdown 列表。"""
    if not repos:
        return "_No public repositories found._"

    lines: list[str] = []
    for repo in repos[:max_items]:
        name = repo["name"]
        url = repo["html_url"]
        desc = (repo.get("description") or "").strip()
        lang = (repo.get("language") or "").strip()
        stars = int(repo.get("stargazers_count") or 0)

        meta_parts: list[str] = []
        if lang:
            meta_parts.append(f"`{lang}`")
        if stars > 0:
            meta_parts.append(f"⭐ {stars}")
        meta = f" ({' · '.join(meta_parts)})" if meta_parts else ""

        if desc:
            lines.append(f"- [{name}]({url}){meta} — {desc}")
        else:
            lines.append(f"- [{name}]({url}){meta}")

    return "\n".join(lines)


def update_readme(readme_path: Path, rendered_block: str) -> bool:
    """替换 README.md 中 START_MARKER 与 END_MARKER 之间的内容，返回是否有变更。"""
    content = readme_path.read_text(encoding="utf-8")
    pattern = re.compile(
        rf"({re.escape(START_MARKER)})(.*?)({re.escape(END_MARKER)})",
        flags=re.DOTALL,
    )
    if not pattern.search(content):
        raise RuntimeError(
            f"{readme_path} 中缺少自动更新标记：{START_MARKER} ... {END_MARKER}"
        )

    replacement = f"{START_MARKER}\n{rendered_block}\n{END_MARKER}"
    updated = pattern.sub(lambda _: replacement, content, count=1)

    if updated == content:
        return False

    readme_path.write_text(updated, encoding="utf-8")
    return True


def main() -> None:
    username = os.environ.get("GITHUB_USERNAME", "Alton-90").strip()
    token = os.environ.get("GITHUB_TOKEN", "").strip()
    max_items = int(os.environ.get("MAX_REPOS", "12"))

    repos = fetch_public_repos(username=username, token=token)
    rendered = render_repo_list(repos, max_items=max_items)
    changed = update_readme(README_PATH, rendered)

    status = "已更新" if changed else "无变化"
    print(f"同步完成（{status}），共收录 {min(len(repos), max_items)}/{len(repos)} 个公开原创仓库。")


if __name__ == "__main__":
    main()
