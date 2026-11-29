"""
自动拉取 GitHub 最近 31 天贡献数据并生成深/浅色双主题 SVG 折线面积图。
零第三方依赖，仅使用 Python 3 标准库，适配 GitHub Actions 定时运行。
"""

import json
import math
import os
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

GRAPHQL_URL = "https://api.github.com/graphql"
QUERY = """
query($login: String!, $from: DateTime!, $to: DateTime!) {
  user(login: $login) {
    contributionsCollection(from: $from, to: $to) {
      contributionCalendar {
        weeks {
          contributionDays {
            date
            contributionCount
          }
        }
      }
    }
  }
}
"""

THEMES = {
    "dark": {
        "bg": "#0d1117",
        "title": "#a78bfa",
        "text": "#8b949e",
        "grid": "#21262d",
        "line": "#a855f7",
        "area_top": "#a855f7",
        "area_bottom": "#0d1117",
        "point_fill": "#ffffff",
        "point_stroke": "#a855f7",
        "out": "profile/activity-graph-dark.svg",
    },
    "light": {
        "bg": "#ffffff",
        "title": "#6d28d9",
        "text": "#6b7280",
        "grid": "#e5e7eb",
        "line": "#8b5cf6",
        "area_top": "#8b5cf6",
        "area_bottom": "#ffffff",
        "point_fill": "#4c1d95",
        "point_stroke": "#ffffff",
        "out": "profile/activity-graph-light.svg",
    },
}


def fetch_contributions(username: str, token: str, days: int = 31) -> list[tuple[str, int]]:
    """通过 GitHub GraphQL API 获取最近 N 天每日贡献数。"""
    now = datetime.now(timezone.utc)
    start = now - timedelta(days=days - 1)
    payload = json.dumps(
        {
            "query": QUERY,
            "variables": {
                "login": username,
                "from": start.strftime("%Y-%m-%dT00:00:00Z"),
                "to": now.strftime("%Y-%m-%dT23:59:59Z"),
            },
        }
    ).encode("utf-8")

    req = urllib.request.Request(
        GRAPHQL_URL,
        data=payload,
        headers={
            "Authorization": f"bearer {token}",
            "Content-Type": "application/json",
            "User-Agent": "Alton-90-Activity-Graph",
        },
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        data = json.loads(resp.read().decode("utf-8"))

    if "errors" in data:
        raise RuntimeError(f"GraphQL API 返回错误: {data['errors']}")

    weeks = data["data"]["user"]["contributionsCollection"]["contributionCalendar"]["weeks"]
    flat = []
    for w in weeks:
        for d in w["contributionDays"]:
            flat.append((d["date"], int(d["contributionCount"])))
    return flat[-days:]


def build_smooth_path(pts: list[tuple[float, float]]) -> str:
    """生成平滑 Catmull-Rom 转三次贝塞尔曲线路径。"""
    if not pts:
        return ""
    if len(pts) == 1:
        return f"M {pts[0][0]:.2f} {pts[0][1]:.2f}"
    cmds = [f"M {pts[0][0]:.2f} {pts[0][1]:.2f}"]
    for i in range(len(pts) - 1):
        p0 = pts[i - 1] if i > 0 else pts[i]
        p1 = pts[i]
        p2 = pts[i + 1]
        p3 = pts[i + 2] if i + 2 < len(pts) else p2
        c1x = p1[0] + (p2[0] - p0[0]) / 6.0
        c1y = p1[1] + (p2[1] - p0[1]) / 6.0
        c2x = p2[0] - (p3[0] - p1[0]) / 6.0
        c2y = p2[1] - (p3[1] - p1[1]) / 6.0
        # 防止贝塞尔过冲到基准线下方
        max_y = max(p1[1], p2[1])
        c1y = min(c1y, max_y)
        c2y = min(c2y, max_y)
        cmds.append(f"C {c1x:.2f} {c1y:.2f}, {c2x:.2f} {c2y:.2f}, {p2[0]:.2f} {p2[1]:.2f}")
    return " ".join(cmds)


def render_svg(username: str, data: list[tuple[str, int]], theme: dict, theme_key: str) -> str:
    """渲染高颜值 SVG 折线面积图。"""
    width, height = 900, 300
    pad_l, pad_r, pad_t, pad_b = 58, 34, 62, 48
    plot_w = width - pad_l - pad_r
    plot_h = height - pad_t - pad_b

    counts = [c for _, c in data]
    total = sum(counts)
    raw_max = max(counts) if counts else 0
    # 选择整洁的 Y 轴上限
    y_max = max(4, int(math.ceil(raw_max / 4.0) * 4))
    y_ticks = 4

    n = len(data)
    pts: list[tuple[float, float]] = []
    for idx, (_, c) in enumerate(data):
        x = pad_l + (plot_w * idx / max(1, n - 1))
        y = pad_t + plot_h * (1.0 - c / y_max)
        pts.append((x, y))

    line_d = build_smooth_path(pts)
    base_y = pad_t + plot_h
    area_d = f"{line_d} L {pts[-1][0]:.2f} {base_y:.2f} L {pts[0][0]:.2f} {base_y:.2f} Z"

    # Y 轴网格线与刻度
    grid_lines = []
    for i in range(y_ticks + 1):
        val = int(y_max * i / y_ticks)
        y = pad_t + plot_h * (1.0 - i / y_ticks)
        grid_lines.append(
            f'<line x1="{pad_l}" y1="{y:.2f}" x2="{width - pad_r}" y2="{y:.2f}" '
            f'stroke="{theme["grid"]}" stroke-width="1" stroke-dasharray="4 4" />'
        )
        grid_lines.append(
            f'<text x="{pad_l - 12}" y="{y + 4:.2f}" text-anchor="end" '
            f'fill="{theme["text"]}" font-size="11">{val}</text>'
        )

    # X 轴日期标签（每 5 天取一个）
    x_labels = []
    for idx, (dt, _) in enumerate(data):
        if idx % 5 == 0 or idx == n - 1:
            x = pts[idx][0]
            short_dt = dt[5:]  # MM-DD
            x_labels.append(
                f'<text x="{x:.2f}" y="{height - 18}" text-anchor="middle" '
                f'fill="{theme["text"]}" font-size="11">{short_dt}</text>'
            )

    # 数据点圆圈
    circles = []
    for idx, (dt, c) in enumerate(data):
        x, y = pts[idx]
        circles.append(
            f'<circle cx="{x:.2f}" cy="{y:.2f}" r="3.4" fill="{theme["point_fill"]}" '
            f'stroke="{theme["point_stroke"]}" stroke-width="1.8">'
            f"<title>{dt}: {c} contributions</title></circle>"
        )

    grad_id = f"areaGrad-{theme_key}"
    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">
  <defs>
    <linearGradient id="{grad_id}" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0%" stop-color="{theme['area_top']}" stop-opacity="0.35" />
      <stop offset="100%" stop-color="{theme['area_bottom']}" stop-opacity="0.02" />
    </linearGradient>
  </defs>
  <rect width="100%" height="100%" rx="10" fill="{theme['bg']}" />
  <g font-family="-apple-system, BlinkMacSystemFont, 'Segoe UI', Helvetica, Arial, sans-serif">
    <text x="{pad_l}" y="34" fill="{theme['title']}" font-size="17" font-weight="700">{username}'s Contribution Activity (Last {n} Days)</text>
    <text x="{width - pad_r}" y="34" text-anchor="end" fill="{theme['text']}" font-size="12">Total: {total} contributions</text>
    {"".join(grid_lines)}
    <path d="{area_d}" fill="url(#{grad_id})" />
    <path d="{line_d}" fill="none" stroke="{theme['line']}" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round" />
    {"".join(circles)}
    {"".join(x_labels)}
  </g>
</svg>
"""


def main() -> None:
    username = os.environ.get("GITHUB_USERNAME") or os.environ.get("GITHUB_REPOSITORY_OWNER") or "Alton-90"
    token = os.environ.get("GITHUB_TOKEN", "").strip()
    if not token:
        raise SystemExit("缺少 GITHUB_TOKEN 环境变量")

    data = fetch_contributions(username, token, days=31)
    for key, theme in THEMES.items():
        out_path = Path(theme["out"])
        out_path.parent.mkdir(parents=True, exist_ok=True)
        svg = render_svg(username, data, theme, key)
        out_path.write_text(svg, encoding="utf-8")
        print(f"Generated {out_path} ({len(svg)} bytes)")


if __name__ == "__main__":
    main()
