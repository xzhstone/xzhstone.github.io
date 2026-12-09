/* ============================================
   博客文章加载与渲染
   从 posts/index.json 读取文章元数据，渲染到 .posts-list
   ============================================ */

(async function loadPosts() {
  const listEl = document.querySelector(".posts-list");
  if (!listEl) return;

  try {
    // 加时间戳参数绕过浏览器/CDN 对 index.json 的缓存（max-age=600），
    // 保证每次访问首页都能拿到最新的文章列表
    const res = await fetch("posts/index.json?t=" + Date.now());
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const posts = await res.json();

    posts.sort((a, b) => (a.date < b.date ? 1 : -1));

    listEl.innerHTML = posts.map(renderPostItem).join("");

    const countEl = document.getElementById("post-count");
    if (countEl) countEl.textContent = `${posts.length} 篇文章`;
  } catch (err) {
    console.warn("加载文章列表失败:", err);
    listEl.innerHTML = `<p class="post-empty">暂无文章，敬请期待。</p>`;
  }
})();

function renderPostItem(post) {
  const tags = post.tags.map((t) => `<span class="post-tag" data-tag="${t}">${t}</span>`).join("");
  return `
    <a href="${post.file}" class="post-item" data-tags="${post.tags.join(",")}">
      <div class="post-meta">
        <span class="post-date">${formatDate(post.date)}</span>
        <span class="post-read-time">${estimateReadingTime(post.excerpt)}</span>
        <div class="post-tags">${tags}</div>
      </div>
      <h2>${post.title}</h2>
      <p>${post.excerpt}</p>
    </a>`;
}

function formatDate(dateStr) {
  const d = new Date(dateStr + "T00:00:00+08:00");
  const y = d.getFullYear();
  const m = String(d.getMonth() + 1).padStart(2, "0");
  const day = String(d.getDate()).padStart(2, "0");
  return `${y} 年 ${m} 月 ${day} 日`;
}

function estimateReadingTime(text) {
  // 中文约每分钟 350 字，英文约 200 词
  const chineseChars = (text.match(/[\u4e00-\u9fff]/g) || []).length;
  const englishWords = (text.match(/[a-zA-Z]+/g) || []).length;
  const minutes = Math.max(1, Math.round(chineseChars / 350 + englishWords / 200));
  return `${minutes} 分钟阅读`;
}
