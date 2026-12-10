/* ============================================
   个人博客 - main.js
   主题切换、标签筛选、移动端菜单、
   阅读进度条、返回顶部
   ============================================ */

document.addEventListener("DOMContentLoaded", () => {
  initTheme();
  initMobileMenu();
  initTagFilter();
  initReadingProgress();
  initBackToTop();
});

/* ---------- 注册 Service Worker：离线缓存，缓解跨境访问慢 ---------- */
// sw.js 放在站点根目录。这里从 main.js 自身的加载地址反推站点根，
// 兼容根页面（js/main.js）与文章子页（../js/main.js）两种引用方式。
if ("serviceWorker" in navigator) {
  const selfSrc = document.currentScript && document.currentScript.src;
  window.addEventListener("load", () => {
    if (!selfSrc) return;
    // main.js 的 URL 形如 .../js/main.js，去掉 /js/main.js 即站点根
    const rootUrl = new URL("../", selfSrc);
    const swUrl = new URL("sw.js", rootUrl).href;
    navigator.serviceWorker
      .register(swUrl, { scope: rootUrl.pathname })
      .catch((err) => console.warn("Service Worker 注册失败:", err));
  });
}

/* ---------- 工具：scroll 事件按帧节流 ---------- */
function onScroll(callback) {
  let ticking = false;
  window.addEventListener("scroll", () => {
    if (ticking) return;
    ticking = true;
    window.requestAnimationFrame(() => {
      callback();
      ticking = false;
    });
  });
}

/* ---------- 明暗主题切换 ---------- */
function initTheme() {
  const btn = document.getElementById("theme-toggle");
  if (!btn) return;

  const saved = localStorage.getItem("blog-theme");
  const prefersDark = window.matchMedia("(prefers-color-scheme: dark)").matches;
  const isDark = saved === "dark" || (!saved && prefersDark);

  // 必须同时写两个类：:root.light / :root.dark 都是手动覆盖层，
  // 残留另一个类会让两套变量按源码顺序互相覆盖。
  document.documentElement.classList.toggle("dark", isDark);
  document.documentElement.classList.toggle("light", !isDark);

  btn.addEventListener("click", () => {
    const nowDark = !document.documentElement.classList.contains("dark");
    document.documentElement.classList.toggle("dark", nowDark);
    document.documentElement.classList.toggle("light", !nowDark);
    localStorage.setItem("blog-theme", nowDark ? "dark" : "light");
  });
}

/* ---------- 移动端菜单 ---------- */
function initMobileMenu() {
  const btn = document.getElementById("mobile-menu-btn");
  const links = document.querySelector(".nav-links");
  if (!btn || !links) return;

  btn.addEventListener("click", () => {
    links.classList.toggle("open");
    btn.setAttribute("aria-expanded", links.classList.contains("open"));
  });

  document.addEventListener("click", (e) => {
    if (!btn.contains(e.target) && !links.contains(e.target)) {
      links.classList.remove("open");
      btn.setAttribute("aria-expanded", "false");
    }
  });
}

/* ---------- 标签筛选 ----------
   文章列表由 posts.js 异步渲染，DOMContentLoaded 时还不存在，
   因此这里用事件委托，并从 .post-item 的 data-tags 属性读取标签。 */
function initTagFilter() {
  const filter = document.getElementById("tags-filter");
  if (!filter) return;

  filter.addEventListener("click", (e) => {
    const btn = e.target.closest("button[data-tag]");
    if (!btn) return;

    filter.querySelectorAll("button").forEach((b) => b.classList.remove("active"));
    btn.classList.add("active");

    const tag = btn.dataset.tag;
    let count = 0;

    document.querySelectorAll(".post-item").forEach((item) => {
      const tags = (item.dataset.tags || "").split(",").filter(Boolean);
      const show = tag === "all" || tags.includes(tag);
      item.hidden = !show;
      if (show) count++;
    });

    const countEl = document.getElementById("post-count");
    if (countEl) countEl.textContent = `${count} 篇文章`;
  });
}

/* ---------- 阅读进度条（仅文章页） ---------- */
function initReadingProgress() {
  if (!document.querySelector(".post-body")) return;

  const bar = document.createElement("div");
  bar.className = "reading-progress";
  document.body.prepend(bar);

  onScroll(() => {
    const docHeight = document.documentElement.scrollHeight - window.innerHeight;
    const progress = docHeight > 0 ? Math.min((window.scrollY / docHeight) * 100, 100) : 0;
    bar.style.width = progress + "%";
  });
}

/* ---------- 返回顶部按钮 ---------- */
function initBackToTop() {
  const btn = document.createElement("button");
  btn.className = "back-to-top";
  btn.innerHTML = "&#8593;";
  btn.setAttribute("aria-label", "返回顶部");
  document.body.appendChild(btn);

  onScroll(() => {
    btn.classList.toggle("visible", window.scrollY > 400);
  });

  btn.addEventListener("click", () => {
    window.scrollTo({ top: 0, behavior: "smooth" });
  });
}
