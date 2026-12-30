import { createRequire } from "node:module";
import crypto from "node:crypto";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const require = createRequire(pathToFileURL(path.join(root, "frontend", "package.json")));
const playwrightModule = await import(pathToFileURL(require.resolve("playwright")).href);
const chromium = playwrightModule.chromium || playwrightModule.default?.chromium;
if (!chromium) {
  console.error("playwright chromium export missing");
  process.exit(1);
}

const evidenceDir = path.join(root, "evidence");
fs.mkdirSync(evidenceDir, { recursive: true });
const manifestPath = process.env.AI_PORTAL_R5A_MANIFEST || path.join(evidenceDir, "r402-fixture-manifest.json");
const buildId = process.env.AI_PORTAL_BUILD_ID || "fixture-build";
const testedSha = process.env.AI_PORTAL_TESTED_SHA || "fixture-sha";
const runId = process.env.AI_PORTAL_E2E_RUN_ID || "fixture-run";
const password = process.env.AI_PORTAL_FIXTURE_PASSWORD || "";
const manifest = JSON.parse(fs.readFileSync(manifestPath, "utf8"));
const sites = new Map(manifest.sites.map((site) => [site.siteId, site]));
const allowedFixtureHosts = new Set(manifest.sites.map((site) => `${site.host}:3010`));

const EXPECTED = {
  education: { theme: "education-blue", accent: "#205ab2", primary: "#123665", layout: "institutional", solution: "/k12" },
  "ai-engineer": { theme: "talent-engineer", accent: "#087380", primary: "#102843", layout: "technical", solution: "/learning-services" },
  "college-talent": { theme: "talent-college", accent: "#087c72", primary: "#154f5b", layout: "academic", solution: "/institutions" },
  "youth-ai": { theme: "talent-youth", accent: "#9a5b0c", primary: "#185d59", layout: "warm", solution: "/parents" },
  "career-skills": { theme: "talent-career", accent: "#4e46c8", primary: "#293262", layout: "practical", solution: "/career-map" },
  "global-education": { theme: "talent-global", accent: "#4c5b9c", primary: "#24366d", layout: "international", solution: "/planning" },
  "enterprise-ai": { theme: "talent-enterprise", accent: "#176e95", primary: "#152f48", layout: "executive", solution: "/enterprise-solutions" },
  "educator-ai": { theme: "talent-educator", accent: "#087961", primary: "#1c5a51", layout: "editorial", solution: "/teaching-lab" },
};

const VIEWPORTS = [
  { width: 360, height: 800, label: "mobile-360" },
  { width: 390, height: 844, label: "mobile-390" },
  { width: 430, height: 932, label: "mobile-430" },
  { width: 768, height: 1024, label: "tablet-768" },
  { width: 1280, height: 900, label: "desktop-1280" },
  { width: 1440, height: 900, label: "desktop-1440" },
];

const results = [];
const viewportRows = [];
const perfRows = [];
const secrets = new Set();
for (const value of [password, process.env.AI_PORTAL_PROXY_TOKEN, process.env.AI_PORTAL_HMAC_SECRET, process.env.AI_PORTAL_DIRECTORY_TOKEN]) {
  if (value) secrets.add(value);
}

function scrub(value) {
  let text = String(value ?? "");
  for (const secret of secrets) {
    if (secret) text = text.split(secret).join("[redacted]");
  }
  return text
    .replace(/content-preview\/[^\s"'?]+/g, "content-preview/[redacted]")
    .replace(/(?<![A-Za-z])(state|nonce|code|code_verifier|access_token|id_token)=[^&\s"']+/gi, "$1=[redacted]")
    .replace(/Bearer\s+[A-Za-z0-9._~+/-]{12,}/gi, "Bearer [redacted]");
}

function record(id, pass, detail) {
  const status = pass ? "PASS_FIXTURE" : "FAIL";
  results.push({ id, status, detail: scrub(detail) });
  console.log(`${id} ${status} ${scrub(detail)}`);
}

async function step(id, fn) {
  try {
    await fn();
  } catch (error) {
    record(id, false, `error: ${error instanceof Error ? error.message.split("\n")[0] : String(error)}`);
  }
}

if (process.argv.includes("--self-check-fail")) {
  record("self-check-fail", false, "intentional non-zero gate; no browser or fixture write performed");
  fs.writeFileSync(path.join(evidenceDir, "r402-e2e-self-check.json"), JSON.stringify(results, null, 2));
  process.exit(1);
}

async function launchBrowser() {
  const args = [
    "--host-resolver-rules=MAP *.r5.portal.test 127.0.0.1, MAP *.portal.test 127.0.0.1",
    "--proxy-server=direct://",
    "--proxy-bypass-list=*",
  ];
  try {
    return await chromium.launch({ args });
  } catch {
    return await chromium.launch({ channel: "msedge", args });
  }
}

async function waitImages(page) {
  await page
    .waitForFunction(() => Array.from(document.images).every((img) => img.complete), null, { timeout: 10000 })
    .catch(() => undefined);
  await page.waitForLoadState("networkidle", { timeout: 8000 }).catch(() => undefined);
}

async function installMetrics(context) {
  await context.addInitScript(() => {
    window.__r402metrics = { lcp: 0, cls: 0 };
    try {
      new PerformanceObserver((list) => {
        for (const entry of list.getEntries()) window.__r402metrics.lcp = Math.max(window.__r402metrics.lcp, entry.startTime || 0);
      }).observe({ type: "largest-contentful-paint", buffered: true });
      new PerformanceObserver((list) => {
        for (const entry of list.getEntries()) {
          if (!entry.hadRecentInput) window.__r402metrics.cls += entry.value || 0;
        }
      }).observe({ type: "layout-shift", buffered: true });
    } catch {
      // PerformanceObserver is best-effort evidence, never a correctness gate.
    }
  });
}

async function collectInfo(page) {
  return page.evaluate(() => {
    const shell = document.querySelector(".site-shell");
    const style = shell ? getComputedStyle(shell) : null;
    const vw = document.documentElement.clientWidth;
    const hrefs = Array.from(document.querySelectorAll(".site-shell a[href]")).map((a) => a.getAttribute("href") || "");
    const externalHrefs = hrefs.filter((href) => !href.startsWith("/") && !href.startsWith("#"));
    const badLinks = hrefs.filter((href) => {
      if (!href || href.includes("\\") || href.startsWith("//") || href.startsWith("javascript:") || href.startsWith("data:")) return true;
      if (href.startsWith("/") || href.startsWith("#")) return false;
      try {
        const parsed = new URL(href);
        return parsed.protocol !== "https:" && parsed.protocol !== "http:";
      } catch {
        return true;
      }
    });
    const tapSelector = [
      ".site-brand", ".site-btn", ".site-menu-toggle", ".site-nav a", ".site-bottom-nav a",
      ".site-footer-links a", ".site-drawer a", ".site-drawer-close", ".site-faq summary",
      ".site-filters input", ".site-filters select", ".site-filters button",
      ".typed-filters input", ".typed-filters select", ".typed-filters button",
      "button", "select", "textarea", "input:not([type=hidden]):not([type=checkbox]):not([type=radio])",
      ".typed-card", "a.site-card",
    ].join(",");
    const tapViolations = [];
    for (const el of document.querySelectorAll(tapSelector)) {
      if (el.classList.contains("skip-link")) continue;
      const rect = el.getBoundingClientRect();
      if (rect.width === 0 || rect.height === 0) continue;
      const cs = getComputedStyle(el);
      if (cs.display === "none" || cs.visibility === "hidden") continue;
      if (rect.width < 43.5 || rect.height < 43.5) {
        tapViolations.push({
          tag: el.tagName.toLowerCase(),
          cls: String(el.className || "").slice(0, 80),
          text: (el.textContent || "").trim().slice(0, 30),
          w: Math.round(rect.width),
          h: Math.round(rect.height),
        });
      }
    }
    const overflowElements = [];
    for (const el of document.querySelectorAll("body *")) {
      if (el.classList.contains("skip-link")) continue;
      const rect = el.getBoundingClientRect();
      if (rect.width === 0 || rect.height === 0) continue;
      if (rect.right > vw + 1 || rect.left < -1) {
        const cs = getComputedStyle(el);
        if (cs.display === "none" || cs.visibility === "hidden") continue;
        overflowElements.push({
          tag: el.tagName.toLowerCase(),
          cls: String(el.className || "").slice(0, 80),
          left: Math.round(rect.left),
          right: Math.round(rect.right),
          vw,
        });
        if (overflowElements.length >= 6) break;
      }
    }
    function parseColor(value) {
      const m = String(value || "").match(/rgba?\(([^)]+)\)/i);
      if (!m) return { r: 0, g: 0, b: 0, a: 0 };
      const parts = m[1].split(/[,/ ]+/).filter(Boolean).map(Number);
      return { r: parts[0] || 0, g: parts[1] || 0, b: parts[2] || 0, a: parts.length > 3 ? parts[3] : 1 };
    }
    function hexColor(value) {
      const h = String(value || "").trim().replace("#", "");
      if (h.length === 6) return { r: parseInt(h.slice(0, 2), 16), g: parseInt(h.slice(2, 4), 16), b: parseInt(h.slice(4, 6), 16), a: 1 };
      return { r: 16, g: 39, b: 73, a: 1 };
    }
    function luminance(c) {
      const f = (v) => {
        const x = v / 255;
        return x <= 0.03928 ? x / 12.92 : ((x + 0.055) / 1.055) ** 2.4;
      };
      return 0.2126 * f(c.r) + 0.7152 * f(c.g) + 0.0722 * f(c.b);
    }
    function ratio(a, b) {
      const l1 = luminance(a);
      const l2 = luminance(b);
      return (Math.max(l1, l2) + 0.05) / (Math.min(l1, l2) + 0.05);
    }
    function effectiveBg(el) {
      let node = el;
      while (node && node !== document.documentElement) {
        const cs = getComputedStyle(node);
        if (cs.backgroundImage && cs.backgroundImage !== "none") {
          const rootStyle = shell ? getComputedStyle(shell) : null;
          const navy = rootStyle ? rootStyle.getPropertyValue("--navy").trim() : "#102749";
          return hexColor(navy);
        }
        const bg = parseColor(cs.backgroundColor);
        if (bg.a > 0.05) return bg;
        node = node.parentElement;
      }
      return { r: 255, g: 255, b: 255, a: 1 };
    }
    const contrastSelectors = [
      ".site-hero h1", ".site-hero p", ".site-eyebrow", ".site-section h2", ".site-card p",
      ".site-btn", ".site-footer p", ".site-tag", ".typed-meta", ".typed-pending",
    ];
    let contrastMin = null;
    const contrastFailures = [];
    for (const selector of contrastSelectors) {
      const el = Array.from(document.querySelectorAll(selector)).find((item) => {
        const r = item.getBoundingClientRect();
        return r.width > 0 && r.height > 0 && getComputedStyle(item).visibility !== "hidden";
      });
      if (!el) continue;
      const cs = getComputedStyle(el);
      const fg = parseColor(cs.color);
      const bg = effectiveBg(el);
      const score = ratio(fg, bg);
      contrastMin = contrastMin === null ? score : Math.min(contrastMin, score);
      if (score < 4.5) contrastFailures.push({ selector, ratio: Number(score.toFixed(2)), fg: cs.color });
    }
    return {
      title: document.title || "",
      host: location.host,
      pathname: location.pathname,
      lang: shell?.getAttribute("lang") || "",
      shellClass: shell?.className || "",
      blue: style?.getPropertyValue("--blue").trim() || "",
      navy: style?.getPropertyValue("--navy").trim() || "",
      tapVar: style?.getPropertyValue("--p-tap").trim() || "",
      canonical: document.querySelector('link[rel="canonical"]')?.getAttribute("href") || "",
      docOverflow: document.documentElement.scrollWidth - document.documentElement.clientWidth,
      bodyOverflow: document.body.scrollWidth - document.documentElement.clientWidth,
      overflowElements,
      tapViolations: tapViolations.slice(0, 8),
      contrastMin: contrastMin === null ? null : Number(contrastMin.toFixed(2)),
      contrastFailures,
      mainCount: document.querySelectorAll("main").length,
      headerCount: document.querySelectorAll("header").length,
      footerCount: document.querySelectorAll("footer").length,
      h1Count: document.querySelectorAll("main h1").length,
      h1: (document.querySelector("main h1")?.textContent || "").trim(),
      navCount: document.querySelectorAll(".site-nav a").length,
      bottomNavCount: document.querySelectorAll(".site-bottom-nav a").length,
      activeNav: document.querySelectorAll('.site-nav a[aria-current="page"], .site-bottom-nav a[aria-current="page"]').length,
      typedCards: document.querySelectorAll(".typed-grid .typed-card").length,
      siteCards: document.querySelectorAll(".site-cards .site-card").length,
      detailsCount: document.querySelectorAll(".typed-detail details").length,
      typedCta: document.querySelector(".typed-cta")?.getAttribute("href") || "",
      contactForm: Boolean(document.querySelector('form[aria-label="咨询留资表单"]')),
      contactConsent: Boolean(document.querySelector('form[aria-label="咨询留资表单"] input[name="consent"]')),
      guardianConsent: Boolean(document.querySelector('form[aria-label="咨询留资表单"] input[name="guardianConsent"]')),
      privacy: Boolean(document.body.innerText.includes("portal-privacy-v1")),
      enrollLinks: Array.from(document.querySelectorAll("a, button")).filter((node) => /立即报名|立即招生|马上报名|enroll now/i.test(node.textContent || "")).length,
      images: Array.from(document.querySelectorAll("img")).filter((img) => img.complete && img.naturalWidth > 0).length,
      brokenImages: Array.from(document.querySelectorAll("img")).filter((img) => img.complete && img.naturalWidth === 0).length,
      badLinks,
      externalHrefs,
      interactiveCount: document.querySelectorAll(".site-shell a[href], .site-shell button, .site-shell input, .site-shell select, .site-shell textarea").length,
      inertCount: document.querySelectorAll('.site-shell [data-preview-inert="true"], .site-shell [aria-disabled="true"]').length,
      previewMode: shell?.getAttribute("data-preview-mode") === "true",
      worksLinks: document.querySelectorAll('a[href^="/works/"]').length,
      text: shell?.innerText || document.body.innerText || "",
    };
  });
}

async function collectMetrics(page, width) {
  const data = await page.evaluate(() => {
    const nav = performance.getEntriesByType("navigation")[0];
    const resources = performance.getEntriesByType("resource");
    const bytes = resources.reduce((sum, entry) => sum + (entry.transferSize || 0), 0);
    return {
      lcp: window.__r402metrics?.lcp || 0,
      cls: window.__r402metrics?.cls || 0,
      domContentLoaded: nav ? nav.domContentLoadedEventEnd : 0,
      loadEvent: nav ? nav.loadEventEnd : 0,
      resourceCount: resources.length,
      transferBytes: bytes,
    };
  });
  return {
    siteId: page._r402SiteId || "",
    width,
    lcpMs: Math.round(data.lcp),
    cls: Number(data.cls.toFixed(4)),
    domContentLoadedMs: Math.round(data.domContentLoaded),
    loadMs: Math.round(data.loadEvent),
    resourceCount: data.resourceCount,
    transferBytes: data.transferBytes,
  };
}

function validatePage(info, errors, status, opts = {}) {
  const expectedStatus = opts.expectedStatus ?? 200;
  if (status !== expectedStatus) throw new Error(`HTTP ${status}, expected ${expectedStatus}`);
  if (errors.consoleErrors.length) throw new Error(`console errors: ${errors.consoleErrors.slice(0, 2).join(" | ")}`);
  if (errors.pageErrors.length) throw new Error(`page errors: ${errors.pageErrors.slice(0, 2).join(" | ")}`);
  if (errors.requestFailures.length) throw new Error(`request failures: ${errors.requestFailures.slice(0, 2).join(" | ")}`);
  if (opts.expectedH1 && info.h1 !== opts.expectedH1) throw new Error(`h1 mismatch: ${info.h1}`);
  if (info.mainCount !== 1) throw new Error(`main landmarks=${info.mainCount}`);
  if (info.headerCount !== 1) throw new Error(`header landmarks=${info.headerCount}`);
  if (info.footerCount !== 1) throw new Error(`footer landmarks=${info.footerCount}`);
  if (info.h1Count !== 1) throw new Error(`h1 landmarks=${info.h1Count}`);
  if (info.docOverflow > 1 || info.bodyOverflow > 1) throw new Error(`document overflow ${info.docOverflow}/${info.bodyOverflow}`);
  if (info.overflowElements.length) throw new Error(`element overflow ${JSON.stringify(info.overflowElements[0])}`);
  if (info.tapViolations.length) throw new Error(`touch target below 44px ${JSON.stringify(info.tapViolations[0])}`);
  if (info.contrastFailures.length) throw new Error(`contrast below 4.5:1 ${JSON.stringify(info.contrastFailures[0])}`);
  if (info.brokenImages > 0) throw new Error(`broken images=${info.brokenImages}`);
  if (info.enrollLinks > 0) throw new Error("enrollment CTA rendered");
  if (info.badLinks.length) throw new Error(`unsafe public link: ${info.badLinks[0]}`);
  for (const href of info.externalHrefs || []) {
    if (href.startsWith("https://")) continue;
    let allowed = false;
    try {
      const parsed = new URL(href);
      allowed = parsed.protocol === "http:" && allowedFixtureHosts.has(parsed.host);
    } catch {
      allowed = false;
    }
    if (!allowed) throw new Error(`external link outside allowlist: ${href}`);
  }
  if (info.lang !== "zh-CN") throw new Error(`lang=${info.lang}`);
  if (opts.theme) {
    if (!info.shellClass.includes(`theme-${opts.theme}`)) throw new Error(`theme class missing: ${info.shellClass}`);
    if (!info.shellClass.includes(`layout-${opts.layout}`)) throw new Error(`layout class missing: ${info.shellClass}`);
    if (info.blue.toLowerCase() !== opts.accent) throw new Error(`accent mismatch ${info.blue}`);
    if (info.navy.toLowerCase() !== opts.primary) throw new Error(`primary mismatch ${info.navy}`);
  }
  if (info.tapVar !== "44px") throw new Error(`--p-tap=${info.tapVar}`);
  if (info.navCount < 3) throw new Error(`nav count ${info.navCount}`);
  if (info.bottomNavCount < 4) throw new Error(`bottom nav count ${info.bottomNavCount}`);
  if (opts.minImages && info.images < opts.minImages) throw new Error(`images=${info.images}`);
  if (opts.minCards && info.typedCards + info.siteCards < opts.minCards) throw new Error(`cards=${info.typedCards + info.siteCards}`);
  if (opts.canary) {
    if (info.pathname !== new URL(opts.canary).pathname) throw new Error(`pathname mismatch ${info.pathname}`);
  }
  return null;
}

async function runPageCheck(browser, url, viewport, opts = {}) {
  const context = await browser.newContext({ viewport: { width: viewport.width, height: viewport.height }, locale: "zh-CN" });
  await installMetrics(context);
  const page = await context.newPage();
  page._r402SiteId = opts.siteId || "";
  const errors = { consoleErrors: [], pageErrors: [], requestFailures: [] };
  page.on("console", (message) => {
    if (message.type() !== "error") return;
    const location = message.location();
    if ((location?.url || "").includes("/favicon.ico")) return;
    errors.consoleErrors.push(message.text());
  });
  page.on("pageerror", (error) => errors.pageErrors.push(String(error?.message || error)));
  page.on("requestfailed", (request) => {
    const target = request.url();
    if (target.includes("/favicon.ico")) return;
    errors.requestFailures.push(`${request.method()} ${target.split("?")[0]} ${request.failure()?.errorText || ""}`.trim());
  });
  let status = 0;
  let info = null;
  let metrics = null;
  let shotPath = "";
  try {
    const response = await page.goto(url, { waitUntil: "domcontentloaded", timeout: 45000 });
    status = response ? response.status() : 0;
    if (status === 200) {
      await page.locator("main h1").first().waitFor({ timeout: 20000 });
      await waitImages(page);
      await page.waitForTimeout(120);
      info = await collectInfo(page);
      metrics = await collectMetrics(page, viewport.width);
    }
    if (opts.screenshot) {
      await page.screenshot({ path: path.join(evidenceDir, opts.screenshot), fullPage: true, animations: "disabled" });
      shotPath = opts.screenshot;
    }
    validatePage(info || { mainCount: 1, headerCount: 1, footerCount: 1, h1Count: 1, docOverflow: 0, bodyOverflow: 0, overflowElements: [], tapViolations: [], contrastFailures: [], brokenImages: 0, enrollLinks: 0, badLinks: [], lang: "zh-CN", shellClass: "", blue: "", navy: "", tapVar: "44px", navCount: 3, bottomNavCount: 4, images: 99, typedCards: 99, siteCards: 99, pathname: new URL(url).pathname, h1: opts.expectedH1 || "" }, errors, status, opts);
    return { status, info, metrics, shotPath, errors };
  } finally {
    await context.close();
  }
}

function pushViewportRow(row) {
  viewportRows.push({
    siteId: row.siteId,
    host: row.host,
    width: row.width,
    route: row.route,
    pageKind: row.pageKind,
    status: row.status,
    actualStatus: row.actualStatus,
    canonical: row.canonical || "",
    buildId,
    testedSha,
    screenshotPath: row.screenshotPath || "",
    overflow: row.overflow ?? null,
    tapViolations: row.tapViolations ?? 0,
    contrastMin: row.contrastMin ?? null,
    mainCount: row.mainCount ?? 0,
    h1Count: row.h1Count ?? 0,
    h1: row.h1 || "",
    errorCode: scrub(row.errorCode || ""),
  });
}

async function runLoggedPage({ browser, site, viewport, route, pageKind, expectedH1, screenshot, minImages = 0, minCards = 0, extra }) {
  const url = `${site.urlBase}${route}`;
  const row = {
    siteId: site.siteId,
    host: site.host,
    width: viewport.width,
    route,
    pageKind,
    status: "FAIL",
    actualStatus: 0,
    buildId,
    testedSha,
    screenshotPath: screenshot || "",
  };
  try {
    const result = await runPageCheck(browser, url, viewport, {
      siteId: site.siteId,
      expectedH1,
      theme: EXPECTED[site.siteId].theme,
      accent: EXPECTED[site.siteId].accent,
      primary: EXPECTED[site.siteId].primary,
      layout: EXPECTED[site.siteId].layout,
      screenshot,
      minImages,
      minCards,
      canary: url,
    });
    row.actualStatus = result.status;
    row.canonical = result.info.canonical;
    row.overflow = Math.max(result.info.docOverflow, result.info.bodyOverflow);
    row.tapViolations = result.info.tapViolations.length;
    row.contrastMin = result.info.contrastMin;
    row.mainCount = result.info.mainCount;
    row.h1Count = result.info.h1Count;
    row.h1 = result.info.h1;
    if (result.metrics) {
      perfRows.push({ ...result.metrics, route });
    }
    if (extra) await extra(result.info, result);
    row.status = "PASS_FIXTURE";
  } catch (error) {
    row.errorCode = error instanceof Error ? error.message.split("\n")[0] : String(error);
  }
  pushViewportRow(row);
  if (row.errorCode) console.log(`ROW_FAIL ${site.siteId} ${viewport.width} ${route} ${row.errorCode}`);
  return row;
}

let browser = await launchBrowser();

try {
  // V01/V02: full 8-site × 6-viewport home + course-directory sweep with screenshots and measurements.
  for (const site of manifest.sites) {
    const expected = EXPECTED[site.siteId];
    for (const viewport of VIEWPORTS) {
      await runLoggedPage({
        browser,
        site,
        viewport,
        route: "/",
        pageKind: "home",
        expectedH1: site.heroTitle,
        screenshot: `r402-${site.siteId}-home-${viewport.width}.png`,
        minImages: 1,
        extra: async (info) => {
          if (!info.shellClass.includes(`theme-${expected.theme}`)) throw new Error("home theme mismatch");
          if (!info.shellClass.includes(`layout-${expected.layout}`)) throw new Error("home layout mismatch");
          if (info.activeNav < 1) throw new Error("home active nav missing");
        },
      });
      await runLoggedPage({
        browser,
        site,
        viewport,
        route: "/courses",
        pageKind: "courses-list",
        expectedH1: "课程目录",
        screenshot: `r402-${site.siteId}-courses-${viewport.width}.png`,
        minCards: 2,
        extra: async (info) => {
          if (!info.text.includes("显示 ")) throw new Error("directory result count missing");
          if (info.activeNav < 1) throw new Error("courses active nav missing");
        },
      });
    }
  }

  await step("R402-V01-theme-layout-matrix", async () => {
    const homeRows = viewportRows.filter((row) => row.pageKind === "home");
    const uniqueThemes = new Set(manifest.sites.map((site) => EXPECTED[site.siteId].theme));
    const uniqueAccents = new Set(manifest.sites.map((site) => EXPECTED[site.siteId].accent));
    const uniqueLayouts = new Set(manifest.sites.map((site) => EXPECTED[site.siteId].layout));
    const passed = homeRows.filter((row) => row.status === "PASS_FIXTURE");
    const failedHome = homeRows.filter((row) => row.status !== "PASS_FIXTURE");
    const ok = homeRows.length === 48 && passed.length === 48 && uniqueThemes.size === 8 && uniqueAccents.size === 8 && uniqueLayouts.size === 8;
    record("R402-V01-theme-layout-matrix", ok, `homeRows=${passed.length}/${homeRows.length}; themes=${uniqueThemes.size}; accents=${uniqueAccents.size}; layouts=${uniqueLayouts.size}; firstFailure=${failedHome[0] ? `${failedHome[0].siteId}@${failedHome[0].width}:${failedHome[0].errorCode}` : "none"}`);
  });

  await step("R402-V02-viewport-screenshot-matrix", async () => {
    const cells = new Set(viewportRows.filter((row) => row.pageKind === "home").map((row) => `${row.siteId}:${row.width}`));
    const failed = viewportRows.filter((row) => row.status !== "PASS_FIXTURE");
    const shots = viewportRows.map((row) => row.screenshotPath).filter(Boolean);
    const uniqueShots = new Set(shots);
    const hashes = new Set();
    for (const name of uniqueShots) {
      const file = path.join(evidenceDir, name);
      if (!fs.existsSync(file) || fs.statSync(file).size < 4096) throw new Error(`missing/small screenshot ${name}`);
      hashes.add(crypto.createHash("sha256").update(fs.readFileSync(file)).digest("hex"));
    }
    const widths = new Set(viewportRows.map((row) => row.width));
    const ok = cells.size === 48 && [360, 390, 430, 768, 1280, 1440].every((width) => widths.has(width)) && failed.length === 0 && shots.length >= 96 && uniqueShots.size === shots.length && hashes.size === uniqueShots.size;
    record("R402-V02-viewport-screenshot-matrix", ok, `cells=${cells.size}/48; rows=${viewportRows.length}; failed=${failed.length}; screenshots=${uniqueShots.size}; uniqueHashes=${hashes.size}`);
  });

  if (process.env.AI_PORTAL_R402_VIEWPORTS_ONLY === "1") {
    fs.writeFileSync(path.join(evidenceDir, "r402-viewport-results.json"), JSON.stringify(viewportRows.map((row) => ({ ...row, errorCode: scrub(row.errorCode) })), null, 2));
    console.log(`R402_VIEWPORTS_ONLY rows=${viewportRows.length} failed=${viewportRows.filter((row) => row.status !== "PASS_FIXTURE").length}`);
    process.exit(0);
  }

  await step("R402-V03-solution-blocks", async () => {
    let checked = 0;
    const failures = [];
    for (const site of manifest.sites) {
      const route = EXPECTED[site.siteId].solution;
      for (const viewport of [VIEWPORTS[1], VIEWPORTS[5]]) {
        const row = await runLoggedPage({
          browser,
          site,
          viewport,
          route,
          pageKind: "solution",
          screenshot: `r402-${site.siteId}-solution-${viewport.width}.png`,
          minCards: 0,
          extra: async (info) => {
            if (!info.text) throw new Error("solution body empty");
            if (info.siteCards + info.detailsCount < 1 && !info.text.includes("咨询") && !info.text.includes("培养")) throw new Error("solution content missing");
            if (info.badLinks.length) throw new Error("solution external link");
          },
        });
        checked += 1;
        if (row.status !== "PASS_FIXTURE") failures.push(`${site.siteId}@${viewport.width}:${row.errorCode}`);
      }
    }
    record("R402-V03-solution-blocks", checked === 16 && failures.length === 0, `checked=${checked}; failures=${failures.slice(0, 3).join("|") || "none"}`);
  });

  await step("R402-V04-course-directory-detail", async () => {
    let checked = 0;
    const failures = [];
    for (const site of manifest.sites) {
      const slugs = Object.values(site.routeAnchors || {});
      const anchorSlug = slugs[0];
      const anchorTitle = site.courses.find((course) => course.slug === anchorSlug)?.title || "";
      for (const viewport of [VIEWPORTS[1], VIEWPORTS[5]]) {
        const listRow = await runLoggedPage({
          browser,
          site,
          viewport,
          route: "/courses",
          pageKind: "courses-list",
          expectedH1: "课程目录",
          minCards: 2,
        });
        checked += 1;
        if (listRow.status !== "PASS_FIXTURE") failures.push(`${site.siteId}@${viewport.width}/courses:${listRow.errorCode}`);

        const detailRow = await runLoggedPage({
          browser,
          site,
          viewport,
          route: `/courses/${anchorSlug}`,
          pageKind: "course-detail",
          expectedH1: anchorTitle,
          screenshot: viewport.width === 390 || viewport.width === 1440 ? `r402-${site.siteId}-course-detail-${viewport.width}.png` : "",
          extra: async (info) => {
            if (info.detailsCount < 1) throw new Error("course modules missing");
            if (!info.text.includes("课程大纲") || !info.text.includes("AI 导师") || !info.text.includes("师资安排待确认")) throw new Error("course detail sections missing");
            if (!info.text.includes("当前仅接受咨询") || info.typedCta !== "/contact") throw new Error("consult-only boundary missing");
            if (!info.text.includes("评价") && !info.text.includes("考核")) throw new Error("course evaluation missing");
            if (!/共 \d+ 个模块 · 计划 \d+ 学时/.test(info.text)) throw new Error("course module/hours summary missing");
          },
        });
        checked += 1;
        if (detailRow.status !== "PASS_FIXTURE") failures.push(`${site.siteId}@${viewport.width}/course:${detailRow.errorCode}`);

        // Expand all outline details on the detail page in a dedicated context.
        const context = await browser.newContext({ viewport: { width: viewport.width, height: viewport.height }, locale: "zh-CN" });
        const page = await context.newPage();
        try {
          await page.goto(`${site.urlBase}/courses/${anchorSlug}`, { waitUntil: "domcontentloaded", timeout: 45000 });
          await page.locator("main h1").first().waitFor({ timeout: 15000 });
          const button = page.getByRole("button", { name: "全部展开", exact: true });
          await button.click();
          const total = await page.locator(".typed-modules details").count();
          const open = await page.locator(".typed-modules details[open]").count();
          if (total < 1 || open !== total) throw new Error(`expand-all open=${open}/${total}`);
          await page.getByRole("button", { name: "全部折叠", exact: true }).click();
          const collapsed = await page.locator(".typed-modules details[open]").count();
          if (collapsed !== 0) throw new Error(`collapse-all open=${collapsed}`);
        } finally {
          await context.close();
        }
      }
    }
    record("R402-V04-course-directory-detail", checked === 32 && failures.length === 0, `checked=${checked}; failures=${failures.slice(0, 3).join("|") || "none"}`);
  });

  await step("R402-V04-catalog-filter-empty-return", async () => {
    const site = sites.get("education");
    const context = await browser.newContext({ viewport: { width: 1440, height: 900 }, locale: "zh-CN" });
    const page = await context.newPage();
    try {
      await page.goto(`${site.urlBase}/courses`, { waitUntil: "domcontentloaded", timeout: 45000 });
      await page.locator("main h1").first().waitFor({ timeout: 15000 });
      await page.evaluate(() => sessionStorage.clear());
      await page.reload({ waitUntil: "domcontentloaded" });
      await page.locator("main h1").first().waitFor({ timeout: 15000 });
      const initialText = await page.locator(".typed-result-count").innerText();
      const total = Number((initialText.match(/显示 (\d+) \/ (\d+) 条/) || [])[2] || 0);
      const search = page.locator('input[name="catalog-query"]');
      await search.fill("不存在的检索词-402");
      await page.locator(".typed-empty").waitFor({ timeout: 10000 });
      const emptyText = await page.locator(".typed-result-count").innerText();
      const emptyShown = emptyText.includes("显示 0 /") && (await page.locator(".typed-empty").innerText()).includes("没有符合筛选的条目");
      await page.getByRole("button", { name: "查看全部条目", exact: true }).click();
      await page.locator(".typed-grid .typed-card").first().waitFor({ timeout: 10000 });
      const restored = (await page.locator(".typed-result-count").innerText()).includes(`/ ${total} 条`);
      await search.fill("AI");
      await page.waitForFunction(() => {
        const cards = document.querySelectorAll(".typed-grid .typed-card").length;
        const count = document.querySelector(".typed-result-count")?.textContent || "";
        return cards > 0 && /显示 \d+ \/ \d+ 条/.test(count) && !count.includes("显示 0 /");
      }, null, { timeout: 10000 });
      const filteredHref = await page.locator(".typed-grid .typed-card").first().getAttribute("href");
      await page.locator(".typed-grid .typed-card").first().click();
      await page.locator("main h1").first().waitFor({ timeout: 15000 });
      await page.goBack({ waitUntil: "domcontentloaded" });
      await page.locator("main h1").first().waitFor({ timeout: 15000 });
      await page.waitForFunction(() => {
        const input = document.querySelector('input[name="catalog-query"]');
        return input && input.value === "AI";
      }, null, { timeout: 10000 });
      const backValue = await page.locator('input[name="catalog-query"]').inputValue();
      const cardsAfterBack = await page.locator(".typed-grid .typed-card").count();
      const ok = total === 57 && emptyShown && restored && Boolean(filteredHref?.startsWith("/courses/")) && backValue === "AI" && cardsAfterBack > 0 && cardsAfterBack < total;
      record("R402-V04-catalog-filter-empty-return", ok, `total=${total}; emptyShown=${emptyShown}; restored=${restored}; filteredHref=${filteredHref}; backQuery=${backValue}; cardsAfterBack=${cardsAfterBack}`);
    } finally {
      await context.close();
    }
  });

  await step("R402-V05-catalog-236-modules", async () => {
    const site = sites.get("education");
    const context = await browser.newContext({ viewport: { width: 1440, height: 900 }, locale: "zh-CN" });
    const page = await context.newPage();
    try {
      await page.goto(`${site.urlBase}/`, { waitUntil: "domcontentloaded", timeout: 45000 });
      const summary = await page.evaluate(async () => {
        const list = await fetch("/api/public/content/courses", { cache: "no-store" }).then((response) => response.json());
        const items = list.items || [];
        const details = await Promise.all(items.map((item) => fetch(`/api/public/content/courses/${encodeURIComponent(item.slug)}`, { cache: "no-store" }).then((response) => response.json())));
        let modules = 0;
        let moduleHours = 0;
        let plannedOnly = true;
        for (const detail of details) {
          const payload = detail.payload || {};
          const listModules = Array.isArray(payload.modules) ? payload.modules : [];
          modules += listModules.length;
          for (const module of listModules) moduleHours += Number(module.hours) || 0;
          if (payload.sourceCourseId || detail.enrollOpen !== false) plannedOnly = false;
        }
        return { courses: items.length, modules, moduleHours, plannedOnly };
      });
      const ok = summary.courses === 57 && summary.modules === 236 && summary.moduleHours === 634 && summary.plannedOnly;
      record("R402-V05-catalog-236-modules", ok, `courses=${summary.courses}; modules=${summary.modules}; moduleHours=${summary.moduleHours}; plannedOnly=${summary.plannedOnly}`);
    } finally {
      await context.close();
    }
  });

  await step("R402-V04-program-elective-and-stage", async () => {
    const site = sites.get("education");
    const context = await browser.newContext({ viewport: { width: 1440, height: 900 }, locale: "zh-CN" });
    const page = await context.newPage();
    try {
      await page.goto(`${site.urlBase}/programs/pr-22`, { waitUntil: "domcontentloaded", timeout: 45000 });
      await page.locator("main h1").first().waitFor({ timeout: 15000 });
      const body = await page.locator("main").innerText();
      const okay = body.includes("可选专题集合") && body.includes("选修") && body.includes("培养阶段") && body.includes("课程组成");
      record("R402-V04-program-elective-and-stage", okay, `page=/programs/pr-22; elective=${body.includes("可选专题集合")}; stage=${body.includes("培养阶段")}; composition=${body.includes("课程组成")}`);
    } finally {
      await context.close();
    }
  });

  await step("R402-V04-program-product-faculty-project-contact", async () => {
    let checked = 0;
    const failures = [];
    for (const site of manifest.sites) {
      const program = site.programs[0];
      const product = site.products[0];
      const faculty = site.faculty[0];
      const project = site.projects[0];
      for (const viewport of [VIEWPORTS[1], VIEWPORTS[5]]) {
        const shot = (kind) => ((viewport.width === 390 || viewport.width === 1440) && kind !== "faculty-list" ? `r402-${site.siteId}-${kind}-${viewport.width}.png` : kind === "faculty-list" && viewport.width === 390 ? `r402-${site.siteId}-faculty-list-390.png` : "");
        const checks = [
          {
            route: `/programs/${program.slug}`,
            kind: "program-detail",
            expectedH1: program.title,
            screenshot: viewport.width === 390 ? `r402-${site.siteId}-program-detail-390.png` : "",
            extra: async (info) => {
              if (!info.text.includes("培养阶段") && !info.text.includes("课程组成")) throw new Error("program sections missing");
              if (info.text.includes("立即报名")) throw new Error("program enrollment claim");
            },
          },
          {
            route: `/products/${product.slug}`,
            kind: "product-detail",
            expectedH1: product.title,
            screenshot: shot("product-detail"),
            extra: async (info) => {
              if (!info.text.includes("核心能力") || !info.text.includes("规划中，待证据")) throw new Error("product planned claims missing");
              if (info.text.includes("已核验")) throw new Error("unexpected verified claim");
              if (info.detailsCount < 3) throw new Error(`product FAQ details=${info.detailsCount}`);
              if (!info.text.includes("使用流程") || !info.text.includes("适用场景") || !info.text.includes("咨询应用方案")) throw new Error("product sections missing");
            },
          },
          {
            route: "/faculty",
            kind: "faculty-list",
            expectedH1: "师资与导师角色",
            screenshot: shot("faculty-list"),
            extra: async (info) => {
              if (!info.text.includes("师资安排待确认") || !info.text.includes("教学角色与真人档案") || !info.text.includes("AI 导师")) throw new Error("faculty separation missing");
              if (info.text.includes("已核验资历")) throw new Error("fake credential claim");
              if (info.typedCards < 1) throw new Error("faculty cards missing");
            },
          },
          {
            route: `/faculty/${faculty.slug}`,
            kind: "faculty-detail",
            expectedH1: faculty.title,
            screenshot: "",
            extra: async (info) => {
              const ai = info.text.includes("AI 导师");
              if (ai) {
                if (!info.text.includes("不假扮人类")) throw new Error("AI role boundary missing");
              } else {
                if (!info.text.includes("教学角色") || !info.text.includes("师资安排待确认") || !info.text.includes("公开姓名与头像需完成授权")) throw new Error("human role pending notice missing");
              }
              if (info.text.includes("已核验资历")) throw new Error("fake credential claim");
            },
          },
          {
            route: project.href,
            kind: "project-detail",
            expectedH1: project.title,
            screenshot: viewport.width === 390 ? `r402-${site.siteId}-project-detail-390.png` : "",
            extra: async (info) => {
              if (!info.text.includes("项目模板 · 非学员成果") || !info.text.includes("样例仅供教学说明，不会作为公开作品")) throw new Error("project non-work label missing");
              if (!info.text.includes("评价标准") || !info.text.includes("咨询项目安排")) throw new Error("project rubric/CTA missing");
            },
          },
          {
            route: "/contact",
            kind: "contact",
            expectedH1: null,
            screenshot: viewport.width === 390 ? `r402-${site.siteId}-contact-390.png` : "",
            extra: async (info) => {
              if (!info.contactForm || !info.contactConsent) throw new Error("consultation consent form missing");
              if (!info.privacy || !info.text.includes("portal-privacy-v1")) throw new Error("privacy notice missing");
              if (site.siteId === "youth-ai" && !info.guardianConsent) throw new Error("youth guardian consent missing");
              if (info.enrollLinks) throw new Error("fake enrollment CTA");
            },
          },
        ];
        for (const check of checks) {
          const row = await runLoggedPage({
            browser,
            site,
            viewport,
            route: check.route,
            pageKind: check.kind,
            expectedH1: check.expectedH1 || undefined,
            screenshot: check.screenshot,
            minCards: check.kind === "faculty-list" ? 1 : 0,
            extra: check.extra,
          });
          checked += 1;
          if (row.status !== "PASS_FIXTURE") failures.push(`${site.siteId}@${viewport.width}/${check.kind}:${row.errorCode}`);
        }
      }
      // Works must stay closed with no demo work samples published.
      const worksRow = await runLoggedPage({
        browser,
        site,
        viewport: VIEWPORTS[5],
        route: "/works",
        pageKind: "works-closed",
        expectedH1: "作品广场",
        extra: async (info) => {
          if (info.worksLinks > 0) throw new Error("work links exposed without grant");
          if (info.text.includes("R5A 合成作品") || info.text.includes("demo_only")) throw new Error("demo work exposed");
          if (!info.text.includes("尚无已发布作品")) throw new Error("works empty state missing");
        },
      });
      checked += 1;
      if (worksRow.status !== "PASS_FIXTURE") failures.push(`${site.siteId}/works:${worksRow.errorCode}`);
    }
    record("R402-V04-program-product-faculty-project-contact", checked === 104 && failures.length === 0, `checked=${checked}; failures=${failures.slice(0, 4).join("|") || "none"}`);
  });

  await step("R402-V07-mobile-menu-keyboard-touch", async () => {
    const context = await browser.newContext({ viewport: { width: 390, height: 844 }, locale: "zh-CN" });
    const page = await context.newPage();
    try {
      await page.goto(`${sites.get("education").urlBase}/`, { waitUntil: "domcontentloaded", timeout: 45000 });
      await page.locator("main h1").first().waitFor({ timeout: 15000 });
      const toggle = page.locator(".site-menu-toggle");
      await toggle.click();
      const drawer = page.locator(".site-drawer");
      await drawer.waitFor({ timeout: 10000 });
      const focusInDrawer = await page.evaluate(() => Boolean(document.activeElement && document.activeElement.closest(".site-drawer")));
      const bodyLocked = await page.evaluate(() => document.body.style.overflow === "hidden");
      const toggleBox = await toggle.boundingBox();
      const closeButton = drawer.getByRole("button", { name: "收起导航", exact: true });
      const closeBox = await closeButton.boundingBox();
      await page.keyboard.press("Escape");
      await drawer.waitFor({ state: "detached", timeout: 10000 });
      const focusReturned = await page.evaluate(() => document.activeElement?.classList.contains("site-menu-toggle") || false);
      const unlocked = await page.evaluate(() => document.body.style.overflow !== "hidden");
      await toggle.click();
      await drawer.waitFor({ timeout: 10000 });
      await page.mouse.click(8, 8);
      await drawer.waitFor({ state: "detached", timeout: 10000 });
      const backdropFocusReturned = await page.evaluate(() => document.activeElement?.classList.contains("site-menu-toggle") || false);
      await toggle.click();
      await drawer.waitFor({ timeout: 10000 });
      await closeButton.click();
      await drawer.waitFor({ state: "detached", timeout: 10000 });
      const closeFocusReturned = await page.evaluate(() => document.activeElement?.classList.contains("site-menu-toggle") || false);
      const ok = focusInDrawer && bodyLocked && Boolean(toggleBox && toggleBox.height >= 44 && closeBox && closeBox.height >= 44) && focusReturned && unlocked && backdropFocusReturned && closeFocusReturned;
      record("R402-V07-mobile-menu-keyboard-touch", ok, `focusInDrawer=${focusInDrawer}; bodyScrollLocked=${bodyLocked}; escapeReturnsFocus=${focusReturned}; unlock=${unlocked}; backdropReturnsFocus=${backdropFocusReturned}; closeReturnsFocus=${closeFocusReturned}`);
    } finally {
      await context.close();
    }
  });

  await step("R402-V08-preview-inert-and-public-isolation", async () => {
    const previewUrl = "http://admin.r5.portal.test:3010/admin/preview?siteId=education&locale=zh-CN&route=/";
    // Anonymous preview request must not render draft content.
    const anonContext = await browser.newContext({ viewport: { width: 1440, height: 900 }, locale: "zh-CN" });
    const anonPage = await anonContext.newPage();
    await anonPage.goto(previewUrl, { waitUntil: "domcontentloaded", timeout: 45000 });
    const anonUrl = anonPage.url();
    const anonBody = await anonPage.locator("body").innerText().catch(() => "");
    const anonBlocked = !anonUrl.includes("/admin/preview") && !anonBody.includes(sites.get("education").heroTitle) && !anonBody.includes("鉴权预览");
    await anonContext.close();
    if (!anonBlocked) throw new Error(`anonymous preview not blocked url=${anonUrl}`);

    const context = await browser.newContext({ viewport: { width: 1440, height: 900 }, locale: "zh-CN" });
    const page = await context.newPage();
    try {
      await page.goto(previewUrl, { waitUntil: "domcontentloaded", timeout: 45000 });
      if (await page.locator("#username").count()) {
        await page.fill("#username", "r5a_editor");
        await page.fill("#password", password);
        await page.click("button[type=submit]");
      }
      await page.waitForURL((url) => url.host === "admin.r5.portal.test:3010" && url.pathname.startsWith("/admin"), { timeout: 30000 });
      await page.goto(previewUrl, { waitUntil: "domcontentloaded", timeout: 45000 });
      await page.locator(".site-shell").waitFor({ timeout: 20000 });
      await page.locator("main h1").first().waitFor({ timeout: 20000 });
      const info = await collectInfo(page);
      const ok = info.previewMode && info.interactiveCount === 0 && info.inertCount >= 3 && info.badLinks.length === 0 && info.text.includes("鉴权预览") && !info.text.includes("立即报名") && info.mainCount === 1 && info.h1Count === 1;
      await page.screenshot({ path: path.join(evidenceDir, "r402-preview-inert-1440.png"), fullPage: true, animations: "disabled" });
      record("R402-V08-preview-inert-and-public-isolation", ok, `previewMode=${info.previewMode}; interactive=${info.interactiveCount}; inert=${info.inertCount}; safeLinks=${info.badLinks.length === 0}; banner=${info.text.includes("鉴权预览")}; anonBlocked=${anonBlocked}`);
    } finally {
      await context.close();
    }
  });

  await step("R402-V09-negative-isolation", async () => {
    const education = sites.get("education");
    const engineer = sites.get("ai-engineer");
    const engineerSlugs = new Set(engineer.courses.map((course) => course.slug));
    const foreignCourse = education.courses.find((course) => !engineerSlugs.has(course.slug));
    if (!foreignCourse) throw new Error("no cross-site course fixture available");
    const checks = [];
    const browserCheck = async (url, expectedStatus, forbiddenText) => {
      const context = await browser.newContext({ viewport: { width: 390, height: 844 }, locale: "zh-CN" });
      const page = await context.newPage();
      try {
        const response = await page.goto(url, { waitUntil: "domcontentloaded", timeout: 30000 }).catch(() => null);
        const status = response ? response.status() : 0;
        const body = await page.locator("body").innerText().catch(() => "");
        return { url, status, ok: status === expectedStatus && (!forbiddenText || !body.includes(forbiddenText)) };
      } finally {
        await context.close();
      }
    };
    checks.push(await browserCheck("http://unknown.r5.portal.test:3010/", 404, sites.get("education").heroTitle));
    checks.push(await browserCheck("http://education.portal.test:3010/", 404, sites.get("education").heroTitle));
    checks.push(await browserCheck(`${engineer.urlBase}/courses/${foreignCourse.slug}`, 404, foreignCourse.title));
    checks.push(await browserCheck(`${engineer.urlBase}/api/public/content/courses/${foreignCourse.slug}`, 404, foreignCourse.title));
    checks.push(await browserCheck(`${education.urlBase}/no-such-route-402`, 404));
    checks.push(await browserCheck(`${education.urlBase}/?locale=en-US`, 404, sites.get("education").heroTitle));
    checks.push(await browserCheck(`${education.urlBase}/api/public/pages?route=/&locale=fr-FR`, 400));
    const apiEmpty = await (async () => {
      const context = await browser.newContext();
      const page = await context.newPage();
      try {
        await page.goto(`${education.urlBase}/`, { waitUntil: "domcontentloaded" });
        return await page.evaluate(async () => {
          const worksResponse = await fetch("/api/public/works", { cache: "no-store" });
          const worksPayload = await worksResponse.json();
          const localeResponse = await fetch("/api/public/pages?route=/&locale=fr-FR", { cache: "no-store" });
          return { worksStatus: worksResponse.status, items: (worksPayload.items || []).length, invalidLocale: localeResponse.status };
        });
      } finally {
        await context.close();
      }
    })();
    const ok = checks.every((item) => item.ok) && apiEmpty.worksStatus === 200 && apiEmpty.items === 0 && apiEmpty.invalidLocale === 400;
    record("R402-V09-negative-isolation", ok, `checks=${checks.map((item) => `${new URL(item.url).host}${new URL(item.url).pathname}:${item.status}`).join(",")}; foreignSlug=${foreignCourse.slug}; worksItems=${apiEmpty.items}; invalidLocale=${apiEmpty.invalidLocale}`);
  });

  await step("R402-V12-performance-a11y-evidence", async () => {
    const rows = viewportRows.filter((row) => row.status === "PASS_FIXTURE");
    const contrastMin = rows.map((row) => row.contrastMin).filter((value) => typeof value === "number");
    const minContrast = contrastMin.length ? Math.min(...contrastMin) : 0;
    const tapViolations = rows.reduce((sum, row) => sum + (row.tapViolations || 0), 0);
    const overflowRows = rows.filter((row) => (row.overflow || 0) > 1).length;
    const homePerf = perfRows.filter((row) => row.route === "/");
    const lcp = homePerf.map((row) => row.lcpMs).filter((value) => value > 0);
    const cls = homePerf.map((row) => row.cls);
    const avgLcp = lcp.length ? Math.round(lcp.reduce((a, b) => a + b, 0) / lcp.length) : 0;
    const maxCls = cls.length ? Math.max(...cls) : 0;
    const avgTransfer = homePerf.length ? Math.round(homePerf.reduce((sum, row) => sum + row.transferBytes, 0) / homePerf.length) : 0;
    const ok = rows.length >= 240 && minContrast >= 4.5 && tapViolations === 0 && overflowRows === 0 && perfRows.length >= 48;
    record("R402-V12-performance-a11y-evidence", ok, `rows=${rows.length}; contrastMin=${minContrast.toFixed(2)}; tapViolations=${tapViolations}; overflowRows=${overflowRows}; homeLcpAvgMs=${avgLcp} (n=${lcp.length}); homeClsMax=${maxCls}; homeAvgTransferBytes=${avgTransfer}`);
  });

  await step("R402-V11-special-suite-matrix", async () => {
    const failedRows = viewportRows.filter((row) => row.status !== "PASS_FIXTURE");
    const shots = new Set(viewportRows.map((row) => row.screenshotPath).filter(Boolean));
    const ok = failedRows.length === 0 && viewportRows.length >= 240 && shots.size >= 150 && results.every((item) => item.status === "PASS_FIXTURE" || item.id === "R402-V11-special-suite-matrix");
    record("R402-V11-special-suite-matrix", ok, `rows=${viewportRows.length}; failed=${failedRows.length}; uniqueScreenshots=${shots.size}; resultsBefore=${results.length}`);
  });
} catch (error) {
  record("fatal", false, error instanceof Error ? error.message.split("\n")[0] : String(error));
} finally {
  await browser.close();
}

const perfPayload = {
  conditions: "Headless Chromium on local loopback HTTP fixture (APP_ENV=test, *.r5.portal.test); synthetic approved fixture assets; not a production device/network or SLA measurement.",
  testedSha,
  buildId,
  runId,
  rows: perfRows,
};
fs.writeFileSync(path.join(evidenceDir, "r402-perf-results.json"), JSON.stringify(perfPayload, null, 2));
fs.writeFileSync(path.join(evidenceDir, "r402-viewport-results.json"), JSON.stringify(viewportRows.map((row) => ({ ...row, errorCode: scrub(row.errorCode) })), null, 2));
fs.writeFileSync(path.join(evidenceDir, "r402-e2e-results.json"), JSON.stringify(results, null, 2));

const allPass = results.length >= 12 && results.every((item) => item.status === "PASS_FIXTURE") && viewportRows.length >= 240 && viewportRows.every((row) => row.status === "PASS_FIXTURE");
process.exit(allPass ? 0 : 1);
