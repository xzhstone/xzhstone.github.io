#!/usr/bin/env python3
"""
publish_report.py —— 把竞品日报 HTML 转换为博客文章并发布到 GitHub Pages。

用法：
  python3 scripts/publish_report.py <报告.html> [--date YYYY-MM-DD] [--tags 标签1,标签2] [--no-push]

做四件事：
  1. 把报告正文转成博客文章模板（posts/竞品日报_YYYYMMDD.html）
  2. 在 posts/index.json 顶部插入元数据（同 id 已存在则覆盖）
  3. git commit
  4. git push origin master（HTTPS 常超时，固定走 SSH 密钥 ~/.ssh/github-blog）

仅依赖 Python 标准库。
"""
import argparse
import html
import json
import os
import re
import subprocess
import sys
from datetime import datetime
from html.parser import HTMLParser
from pathlib import Path

BLOG_ROOT = Path(__file__).resolve().parent.parent
POSTS_DIR = BLOG_ROOT / "posts"
INDEX_JSON = POSTS_DIR / "index.json"
SSH_KEY = Path.home() / ".ssh" / "github-blog"

DEFAULT_TAGS = ["日报"]
POST_ID_PREFIX = "competitor-daily-"

# 报告中需要剔除的内部章节（含监控名单、配置路径、收件人说明等）
SECTION_TITLE_BLACKLIST = re.compile(r"监控名单|维护方式|配置说明")


def log(msg: str) -> None:
    print(f"[publish] {msg}", flush=True)


# ----------------------------------------------------------------------------
# 第一步：把报告 HTML 解析为结构化的中间表示
# ----------------------------------------------------------------------------

class ReportParser(HTMLParser):
    """
    只提取 <div class="page"> 内的内容，转成块列表：
      ("h2", text)                  章节标题
      ("brief", inner_html)         要闻速览（保留 <b> 与 <br>）
      ("item", dict)                一条动态：head / meta[] / summary / insight / links[]
      ("note", text)                条目后的补充说明
      ("caliber", inner_html)       口径说明（保留 <b> 与 <br>）
      ("disclaimer", text)          免责声明

    实现方式：维护一个 open tag 栈；进入带目标 class 的元素时记录其在栈中的深度，
    离开该深度时把累积的文本收束成一个块。章节黑名单只跳过到下一个 <h2> 为止。
    """

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.blocks: list[tuple[str, object]] = []
        self._stack: list[str] = []           # 当前打开的标签名
        self._in_page = False
        self._skipping_section = False

        self._block_kind: str | None = None   # 当前正在收集的块类型
        self._block_depth: int = 0            # 该块对应元素的栈深度
        self._text: list[str] = []            # 普通文本累积
        self._inner: list[str] = []           # 需要 <b>/<br> 的内部 HTML 累积

        self._item: dict[str, object] | None = None
        self._sub_kind: str | None = None     # item 内部子块：head/meta/summary/insight/link
        self._sub_depth: int = 0
        self._sub_text: list[str] = []

    # ---- 工具 ----
    def _classes(self, attrs: list[tuple[str, str | None]]) -> list[str]:
        return (dict(attrs).get("class") or "").split()

    def _finish_block(self) -> None:
        text = "".join(self._text).strip()
        inner = "".join(self._inner)
        kind, self._block_kind = self._block_kind, None
        self._text, self._inner = [], []
        if kind == "h2":
            if SECTION_TITLE_BLACKLIST.search(text):
                self._skipping_section = True
                log(f"跳过内部章节：{text}")
            else:
                self.blocks.append(("h2", text))
        elif kind == "brief":
            self.blocks.append(("brief", inner))
        elif kind == "caliber":
            self.blocks.append(("caliber", inner))
        elif kind in ("note", "disclaimer"):
            self.blocks.append((kind, text))
        elif kind == "item":
            if self._item and self._item.get("head"):
                self.blocks.append(("item", self._item))
            self._item = None

    def _finish_sub(self) -> None:
        text = "".join(self._sub_text).strip()
        sub, self._sub_kind = self._sub_kind, None
        self._sub_text = []
        if not (self._item and text):
            return
        if sub == "item-head":
            self._item["head"] = re.sub(r"^\d+\.\s*", "", text)
        elif sub == "item-meta":
            for part in re.split(r"\s*\|\s*", text):
                if part.strip():
                    self._item["meta"].append(part.strip())
        elif sub == "summary":
            self._item["summary"] = re.sub(r"^要点总结[：:]\s*", "", text)
        elif sub == "insight":
            self._item["insight"] = re.sub(r"^看点提示[：:]\s*", "", text)
        elif sub == "link":
            self._item["links"].append(text)

    # ---- 事件 ----
    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        classes = self._classes(attrs)
        if not self._in_page:
            if tag == "div" and "page" in classes:
                self._in_page = True
                self._stack.append(tag)
            return

        if self._skipping_section:
            if tag == "h2":
                self._skipping_section = False
                self._start_block("h2")
            self._stack.append(tag)
            return

        # 正在收集 item 子块时，子块内部只可能有 <span>/<a>/<b>，直接进栈
        if self._sub_kind:
            if tag == "br":
                self._sub_text.append(" ")
            self._stack.append(tag)
            return

        # 正在收集块时，遇到目标子元素（summary 在报告中是 <p class="summary">，其余为 <div>）
        if self._block_kind == "item" and tag in ("div", "p"):
            sub_map = {
                "item-head": "item-head", "item-meta": "item-meta",
                "summary": "summary", "insight": "insight", "link": "link",
            }
            for cls, name in sub_map.items():
                if cls in classes:
                    self._sub_kind, self._sub_depth = name, len(self._stack) + 1
                    self._sub_text = []
                    break
            self._stack.append(tag)
            return

        if tag == "h2":
            self._finish_block()
            self._start_block("h2")
        elif tag == "div" and "brief-box" in classes:
            self._finish_block(); self._start_block("brief")
        elif tag == "div" and "caliber" in classes:
            self._finish_block(); self._start_block("caliber")
        elif tag == "div" and "footer-note" in classes:
            self._finish_block(); self._start_block("disclaimer")
        elif tag == "div" and "item" in classes:
            self._finish_block()
            self._start_block("item")
            self._item = {"meta": [], "links": []}
        elif tag == "p" and "none-note" in classes:
            self._finish_block(); self._start_block("note")
        elif tag == "br" and self._block_kind in ("brief", "caliber"):
            self._inner.append("<br>")

        # <b> 在 brief/caliber 中需要保留
        if tag == "b" and self._block_kind in ("brief", "caliber"):
            self._inner.append("<b>")

        self._stack.append(tag)

    def _start_block(self, kind: str) -> None:
        self._block_kind = kind
        self._block_depth = len(self._stack) + 1
        self._text, self._inner = [], []

    def handle_endtag(self, tag: str) -> None:
        if not self._in_page or not self._stack:
            return

        if self._sub_kind and tag in ("div", "p") and len(self._stack) == self._sub_depth:
            self._stack.pop()
            self._finish_sub()
            return

        # item-meta 内的多个 <span> 以竖线分隔，便于后续切分
        if self._sub_kind == "item-meta" and tag == "span":
            self._sub_text.append(" | ")
            self._stack.pop()
            return

        # item-head 内的公司 chip 后补空格，避免「300124.SZ盘后公告」粘连
        if self._sub_kind == "item-head" and tag == "span":
            self._sub_text.append(" ")
            self._stack.pop()
            return

        if tag == "b" and self._block_kind in ("brief", "caliber"):
            self._inner.append("</b>")

        if self._block_kind and len(self._stack) == self._block_depth and tag in ("div", "h2", "p"):
            self._stack.pop()
            self._finish_block()
            return

        self._stack.pop()

    def handle_data(self, data: str) -> None:
        if not self._in_page or self._skipping_section:
            return
        if self._sub_kind:
            self._sub_text.append(data)
        elif self._block_kind:
            self._text.append(data)
            if self._block_kind in ("brief", "caliber"):
                self._inner.append(html.escape(data, quote=False))


# ----------------------------------------------------------------------------
# 第二步：生成博客文章 HTML
# ----------------------------------------------------------------------------

NAV_BLOCK = """  <!-- 导航栏 -->
  <nav class="nav">
    <div class="container container-wide nav-inner">
      <a href="../index.html" class="nav-logo">Stone</a>
      <ul class="nav-links">
        <li><a href="../index.html">首页</a></li>
        <li><a href="../about.html">关于</a></li>
      </ul>
      <div class="nav-deco">
        <button id="theme-toggle" class="theme-toggle" aria-label="切换主题">&#127769;</button>
        <button id="mobile-menu-btn" class="mobile-menu-btn" aria-expanded="false" aria-label="菜单">&#9776;</button>
      </div>
    </div>
  </nav>"""

FOOTER_BLOCK = """  <!-- 页脚 -->
  <footer class="footer">
    <div class="container">
      <div class="footer-deco">&#10024;  &#10024;  &#10024;</div>
      <p>&copy; 2026 Stone · 用 &#10084; 和 &#9749; 写成</p>
    </div>
  </footer>

  <script src="../js/main.js"></script>"""


def render_item(idx: int, item: dict) -> str:
    """把一条动态渲染成博客样式的卡片。"""
    meta_html = "".join(f"<span>{html.escape(m)}</span>" for m in item.get("meta", []) if m)
    parts = [f'<section class="report-item">',
             f'<h3>{idx}. {html.escape(item["head"])}</h3>',
             f'<div class="report-item-meta">{meta_html}</div>',
             f'<p>{html.escape(item.get("summary", ""))}</p>']
    if item.get("insight"):
        parts.append(f'<blockquote><p>{html.escape(item["insight"])}</p></blockquote>')
    links = []
    for raw in item.get("links", []):
        for url in re.findall(r"https?://[^\s；;]+", raw):
            links.append(f'<a href="{html.escape(url)}" target="_blank" rel="noopener">{html.escape(url)}</a>')
    if links:
        parts.append('<div class="report-links">原文：' + " · ".join(links) + "</div>")
    parts.append("</section>")
    return "\n        ".join(parts)


def convert_brief(inner_html: str) -> str:
    """brief-box 内部是 <b>【公司】</b>文字<br> 的结构，转成 <p><strong>…</strong>…</p>。"""
    parts = re.split(r"<br\s*/?>", inner_html)
    out = []
    for p in parts:
        p = p.strip()
        if not p:
            continue
        p = re.sub(r"<b>(.*?)</b>", r"<strong>\1</strong>", p, flags=re.S)
        out.append(f"<p>{p}</p>")
    return "\n        ".join(out)


def convert_caliber(inner_html: str) -> str:
    """caliber 说明块：<br> 分隔条目，<b>① xxx：</b> 结构保留。"""
    parts = re.split(r"<br\s*/?>", inner_html)
    out = []
    for p in parts:
        p = p.strip()
        if p:
            p = re.sub(r"<b>(.*?)</b>", r"<strong>\1</strong>", p, flags=re.S)
            out.append(f"<p>{p}</p>")
    return "\n        ".join(out)


def build_post_html(title: str, date_cn: str, tags: list[str], body_blocks: list[str]) -> str:
    tags_html = "".join(
        f'<span class="post-tag" data-tag="{html.escape(t)}">{html.escape(t)}</span>' for t in tags
    )
    body = "\n\n        ".join(body_blocks)
    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <meta name="description" content="{html.escape(title)}">
  <title>{html.escape(title)} · Stone 博客</title>
  <link rel="stylesheet" href="../css/style.css">
</head>
<body>

{NAV_BLOCK}

  <!-- 博文正文 -->
  <article class="post-page">
    <div class="container">
      <a href="../index.html" class="back-home">&larr; 返回首页</a>

      <header class="post-header">
        <h1>{html.escape(title)}</h1>
        <div class="post-meta">
          <span>{date_cn}</span>
          <span class="post-tags">
            {tags_html}
          </span>
        </div>
      </header>

      <div class="post-body">
        {body}
      </div>
    </div>
  </article>

    <!-- 文章底部 -->
  <div class="post-footer">
    <div class="post-author-card">
      <div class="post-author-avatar">S</div>
      <div class="post-author-info">
        <h4>Stone</h4>
        <p>热爱技术、设计和生活的写作者。用文字记录思考，用代码表达想法。</p>
      </div>
    </div>
  </div>

{FOOTER_BLOCK}
</body>
</html>
"""


# ----------------------------------------------------------------------------
# 第三步：更新 index.json
# ----------------------------------------------------------------------------

def update_index(entry: dict) -> bool:
    posts = json.loads(INDEX_JSON.read_text(encoding="utf-8"))
    kept = [p for p in posts if p.get("id") != entry["id"]]
    existed = len(kept) != len(posts)
    kept.insert(0, entry)
    INDEX_JSON.write_text(
        json.dumps(kept, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return existed


def git(args: list[str], check: bool = True) -> subprocess.CompletedProcess:
    env = os.environ.copy()
    if SSH_KEY.exists():
        env["GIT_SSH_COMMAND"] = f'ssh -i "{SSH_KEY}" -o BatchMode=yes'
    return subprocess.run(["git", *args], cwd=BLOG_ROOT, env=env, check=check,
                          capture_output=True, text=True)


# ----------------------------------------------------------------------------
# 主流程
# ----------------------------------------------------------------------------

def main() -> int:
    ap = argparse.ArgumentParser(description="发布竞品日报到博客")
    ap.add_argument("report", help="报告 HTML 路径")
    ap.add_argument("--date", help="报告口径日期 YYYY-MM-DD（默认从文件名解析）")
    ap.add_argument("--tags", help="逗号分隔的标签，默认「日报」")
    ap.add_argument("--no-push", action="store_true", help="只提交不推送")
    ap.add_argument("--dry-run", action="store_true", help="只生成文章文件，不提交")
    args = ap.parse_args()

    report_path = Path(args.report).expanduser().resolve()
    if not report_path.exists():
        log(f"找不到报告文件：{report_path}")
        return 1

    # 日期：优先参数，其次从文件名 竞品每日动态_YYYYMMDD.html 解析
    if args.date:
        date = args.date
    else:
        m = re.search(r"(\d{4})(\d{2})(\d{2})", report_path.stem)
        if not m:
            log("无法从文件名解析日期，请用 --date 指定")
            return 1
        date = f"{m.group(1)}-{m.group(2)}-{m.group(3)}"
    date_compact = date.replace("-", "")
    date_cn = f"{date[:4]} 年 {date[5:7]} 月 {date[8:10]} 日"
    tags = [t.strip() for t in args.tags.split(",")] if args.tags else DEFAULT_TAGS

    # 解析报告
    parser = ReportParser()
    parser.feed(report_path.read_text(encoding="utf-8"))
    parser.close()

    items = [b[1] for b in parser.blocks if b[0] == "item"]
    brief = next((b[1] for b in parser.blocks if b[0] == "brief"), "")
    if not items:
        log("报告里没有解析到任何动态条目，终止")
        return 1

    title = f"竞品日报 · {date}"
    post_id = POST_ID_PREFIX + date_compact
    out_file = POSTS_DIR / f"竞品日报_{date_compact}.html"

    # 组装正文
    body: list[str] = []
    if brief:
        body.append('<div class="report-brief">\n        ' + convert_brief(brief) + "\n      </div>")
    body.append("<h2>动态详情</h2>")
    for i, it in enumerate(items, 1):
        body.append(render_item(i, it))
    note = next((b[1] for b in parser.blocks if b[0] == "note"), None)
    if note:
        body.append(f'<p class="report-note">{html.escape(note)}</p>')
    caliber = next((b[1] for b in parser.blocks if b[0] == "caliber"), None)
    if caliber:
        body.append("<h2>口径说明</h2>")
        body.append('<div class="report-caliber">\n        ' + convert_caliber(caliber) + "\n      </div>")
    disclaimer = next((b[1] for b in parser.blocks if b[0] == "disclaimer"), None)
    if disclaimer:
        # 公开发布：把「仅供内部参考」改成对外措辞
        public = disclaimer.replace("仅供内部参考", "仅供个人学习记录")
        body.append(f'<p class="report-disclaimer">{html.escape(public)}</p>')

    post_html = build_post_html(title, date_cn, tags, body)
    excerpt_src = items[0].get("head", "")
    excerpt = f"{len(items)} 条动态。{excerpt_src}"[:120]

    log(f"文章：{out_file.name}  标题「{title}」  {len(items)} 条动态  标签 {tags}")
    if args.dry_run:
        Path("/tmp").joinpath(out_file.name).write_text(post_html, encoding="utf-8")
        log(f"[dry-run] 已写到 /tmp/{out_file.name}，未改动仓库")
        return 0

    out_file.write_text(post_html, encoding="utf-8")
    existed = update_index({
        "id": post_id,
        "title": title,
        "date": date,
        "tags": tags,
        "excerpt": excerpt,
        "file": f"posts/{out_file.name}",
    })
    log(f"index.json 已更新（{'覆盖' if existed else '新增'}条目）")

    # 提交
    git(["add", str(out_file.relative_to(BLOG_ROOT)), str(INDEX_JSON.relative_to(BLOG_ROOT))])
    git(["commit", "-m", f"feat: 添加竞品日报 {date}"])
    log("已提交")
    if args.no_push:
        log("按 --no-push 跳过推送")
        return 0

    r = git(["push", "origin", "master"], check=False)
    if r.returncode != 0:
        log("推送失败：\n" + (r.stderr or r.stdout)[-800:])
        return 2
    log("已推送到 origin/master，GitHub Pages 将在 1–2 分钟后生效")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except subprocess.CalledProcessError as e:
        log(f"git 命令失败：{e}\n{e.stderr}")
        sys.exit(2)
