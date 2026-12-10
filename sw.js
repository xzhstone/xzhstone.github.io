/* ============================================
   sw.js — Service Worker 离线缓存
   目的：缓解 GitHub Pages 在国内跨境访问慢的问题。
   策略：
     - 页面导航：network-first，失败回退缓存（保证内容可更新、离线可看）
     - 静态资源（css/js/图片）：stale-while-revalidate（先给缓存、后台更新）
     - 文章列表 posts/index.json：不缓存，始终走网络（保证列表最新）
   ============================================ */

const CACHE_VERSION = "v1-2026-12-10";
const CACHE_NAME = "stone-blog-" + CACHE_VERSION;

// 预缓存的核心资源（首次安装时下载）
const PRECACHE_URLS = [
  "/",
  "/index.html",
  "/about.html",
  "/css/style.css",
  "/js/main.js",
  "/js/posts.js",
  "/images/anna-avatar.jpg",
];

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches
      .open(CACHE_NAME)
      .then((cache) =>
        // allSettled：个别资源失败也不影响整体安装
        Promise.allSettled(PRECACHE_URLS.map((url) => cache.add(url)))
      )
      .then(() => self.skipWaiting())
  );
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches
      .keys()
      .then((keys) =>
        Promise.all(
          keys.filter((k) => k !== CACHE_NAME).map((k) => caches.delete(k))
        )
      )
      .then(() => self.clients.claim())
  );
});

self.addEventListener("fetch", (event) => {
  const req = event.request;

  // 只处理 GET
  if (req.method !== "GET") return;

  const url = new URL(req.url);

  // 只处理同源请求，第三方资源交给浏览器默认处理
  if (url.origin !== self.location.origin) return;

  // 文章列表必须实时：直接走网络，不拦截、不缓存
  // （posts.js 已用 ?t=时间戳 请求，这里放行让浏览器走网络）
  if (url.pathname.endsWith("/posts/index.json")) {
    return;
  }

  // 页面导航：network-first，失败回退缓存
  if (req.mode === "navigate") {
    event.respondWith(
      fetch(req)
        .then((res) => {
          const copy = res.clone();
          caches.open(CACHE_NAME).then((c) => c.put(req, copy));
          return res;
        })
        .catch(() =>
          caches
            .match(req)
            .then((cached) => cached || caches.match("/index.html"))
        )
    );
    return;
  }

  // 静态资源：stale-while-revalidate（先给缓存，后台静默更新）
  event.respondWith(
    caches.match(req).then((cached) => {
      const network = fetch(req)
        .then((res) => {
          if (res && res.status === 200 && res.type === "basic") {
            const copy = res.clone();
            caches.open(CACHE_NAME).then((c) => c.put(req, copy));
          }
          return res;
        })
        .catch(() => cached);
      return cached || network;
    })
  );
});
