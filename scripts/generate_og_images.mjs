/**
 * Generate per-page Open Graph images (1200x630 JPEG) for the official website.
 * Usage (from products/ai-portal): node scripts/generate_og_images.mjs
 * Requires frontend/node_modules/playwright (dev/browser tooling, not runtime).
 * Reads content/website-v1/bundle.json and writes frontend/public/assets/brand/og/<slug>.jpg
 * Home ("/") keeps the default OG image og-default.png.
 */
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { chromium } from "../frontend/node_modules/playwright/index.mjs";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const ROOT = path.resolve(__dirname, "..");
const BRAND_DIR = path.join(ROOT, "frontend/public/assets/brand");
const OUT_DIR = path.join(BRAND_DIR, "og");
fs.mkdirSync(OUT_DIR, { recursive: true });

const bundle = JSON.parse(fs.readFileSync(path.join(ROOT, "content/website-v1/bundle.json"), "utf8"));
const pages = bundle.sites[0].pages;

function sectionFor(route) {
  if (route.startsWith("/products")) return "产品";
  if (route.startsWith("/solutions")) return "解决方案";
  if (route.startsWith("/industries")) return "行业应用";
  if (route.startsWith("/cases")) return "客户案例";
  if (route.startsWith("/insights")) return "新闻与洞察";
  if (route === "/about") return "关于我们";
  if (route === "/contact") return "联系我们";
  return "法律与合规";
}

function truncate(text, max) {
  const value = String(text || "").replace(/\s+/g, " ").trim();
  return value.length > max ? value.slice(0, max - 1) + "…" : value;
}

function htmlFor(route) {
  const page = pages[route];
  const hero = page.blocks.find((b) => b.type === "hero");
  const title = truncate(hero?.title || page.seo.title.split("｜")[0], 26);
  const body = truncate(hero?.body || page.seo.description, 66);
  const kicker = truncate(hero?.kicker || `知习行 · ${sectionFor(route)}`, 34);
  const size = title.length <= 10 ? 72 : title.length <= 16 ? 60 : title.length <= 22 ? 52 : 46;
  // Inline the official SVGs as data URIs so setContent (about:blank) can render them without file:// access.
  const fileUrl = (name) => "data:image/svg+xml;base64," + fs.readFileSync(path.join(BRAND_DIR, name)).toString("base64");
  return `<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8"><style>
*{box-sizing:border-box;margin:0;padding:0}
body{width:1200px;height:630px;overflow:hidden;font-family:"Microsoft YaHei","PingFang SC","Noto Sans SC",sans-serif;background:linear-gradient(135deg,#0b1f47 0%,#123c92 48%,#0b5bff 100%);color:#fff;position:relative}
.grid{position:absolute;inset:0;background-image:radial-gradient(rgba(255,255,255,.14) 1.2px,transparent 1.2px);background-size:34px 34px;opacity:.55}
.glow{position:absolute;width:680px;height:680px;right:-180px;top:-220px;border-radius:50%;background:radial-gradient(circle,rgba(0,178,255,.55),rgba(0,178,255,0) 68%)}
.mark{position:absolute;right:46px;bottom:-24px;width:430px;opacity:.2;filter:drop-shadow(0 20px 50px rgba(0,0,0,.3))}
.wrap{position:relative;z-index:2;height:100%;display:flex;flex-direction:column;justify-content:space-between;padding:60px 72px 54px}
.logo img{height:62px;width:auto;display:block}
.kicker{font-size:22px;letter-spacing:.1em;color:#9fe3ff;margin-top:52px;font-weight:600}
h1{font-size:${size}px;line-height:1.2;font-weight:800;letter-spacing:-.01em;margin:16px 0 0;max-width:900px;text-wrap:balance}
.sub{font-size:26px;line-height:1.6;color:#dbe9ff;margin-top:20px;max-width:820px}
.foot{display:flex;justify-content:space-between;align-items:center;font-size:22px;color:#d7e6ff}
.foot .site{font-weight:700;color:#fff;letter-spacing:.03em}
.badge{display:inline-flex;gap:10px;align-items:center;padding:10px 20px;border:1px solid rgba(255,255,255,.35);border-radius:999px;background:rgba(255,255,255,.1);font-size:21px}
</style></head><body>
<div class="grid"></div><div class="glow"></div>
<img class="mark" src="${fileUrl("zhixixing-symbol.svg")}" alt="">
<div class="wrap">
  <div class="logo"><img src="${fileUrl("zhixixing-logo-reversed.svg")}" alt="知习行"></div>
  <div>
    <div class="kicker">${kicker}</div>
    <h1>${title}</h1>
    <div class="sub">${body}</div>
  </div>
  <div class="foot">
    <span class="site">www.mizhike.com</span>
    <span class="badge">知习行 · AI + 学习 + 人才 + 企业智能化</span>
  </div>
</div>
</body></html>`;
}

const routes = Object.keys(pages).filter((route) => route !== "/");
const launchArgs = ["--proxy-server=direct://", "--proxy-bypass-list=*"];
const browser = await chromium.launch({ args: launchArgs }).catch(() => chromium.launch({ channel: "msedge", args: launchArgs }));
const context = await browser.newContext({ viewport: { width: 1200, height: 630 }, deviceScaleFactor: 1 });
const page = await context.newPage();
let generated = 0;
for (const route of routes) {
  const slug = route.slice(1).replaceAll("/", "-");
  const out = path.join(OUT_DIR, `${slug}.jpg`);
  await page.setContent(htmlFor(route), { waitUntil: "load" });
  await page.screenshot({ path: out, type: "jpeg", quality: 86 });
  generated += 1;
  console.log(`${route} -> ${path.relative(ROOT, out)} (${Math.round(fs.statSync(out).size / 1024)} KB)`);
}
await browser.close();
console.log(`generated ${generated} OG images for ${routes.length} routes`);
