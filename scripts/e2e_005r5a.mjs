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
const routeMatrixPath = path.join(root, "content", "005r5a", "config", "route_matrix.csv");
const manifestPath = process.env.AI_PORTAL_R5A_MANIFEST || path.join(evidenceDir, "005r5a-fixture-manifest.json");
const buildId = process.env.AI_PORTAL_BUILD_ID || "";
const testedSha = process.env.AI_PORTAL_TESTED_SHA || "";
const runId = process.env.AI_PORTAL_E2E_RUN_ID || "";
const password = process.env.AI_PORTAL_FIXTURE_PASSWORD || "";
const manifest = JSON.parse(fs.readFileSync(manifestPath, "utf8"));
const sites = new Map(manifest.sites.map((site) => [site.siteId, site]));
const results = [];
const routeResults = [];
const routeErrors = [];
const secrets = new Set();
for (const value of [
  password,
  process.env.AI_PORTAL_PROXY_TOKEN,
  process.env.AI_PORTAL_HMAC_SECRET,
  process.env.AI_PORTAL_DIRECTORY_TOKEN,
]) {
  if (value) secrets.add(value);
}
const siteSignatures = new Map();
const showcaseState = {
  title: "合成作品：校园节能数据看板（R5A fixture）",
  slug: "r5a-synthetic-work",
  negativeStatuses: {},
  eligibleOptions: [],
  draftSubmitted: false,
  publishedVisible: false,
  revokedHidden: false,
};

function scrub(value) {
  let text = String(value ?? "");
  for (const secret of secrets) {
    if (!secret) continue;
    text = text.split(secret).join("[redacted]");
  }
  return text
    .replace(/content-preview\/[^\s"'?]+/g, "content-preview/[redacted]")
    .replace(/(?<![A-Za-z])(state|nonce|code|code_verifier|access_token|id_token)=[^&\s"']+/gi, "$1=[redacted]")
    .replace(/撤回凭证：[^\s]+/g, "撤回凭证：[redacted]")
    .replace(/Bearer\s+[A-Za-z0-9._~+\/-]{12,}/gi, "Bearer [redacted]");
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
    record(id, false, `error: ${error instanceof Error ? error.message.split("\n")[0] : error}`);
  }
}

if (process.argv.includes("--self-check-fail")) {
  record("self-check-fail", false, "intentional non-zero gate; no browser or fixture write performed");
  fs.writeFileSync(path.join(evidenceDir, "005r5a-e2e-self-check.json"), JSON.stringify(results, null, 2));
  process.exit(1);
}

function parseCsv(text) {
  const rows = [];
  let row = [];
  let cell = "";
  let quoted = false;
  const input = text.replace(/^\uFEFF/, "");
  for (let index = 0; index < input.length; index += 1) {
    const char = input[index];
    if (quoted) {
      if (char === '"') {
        if (input[index + 1] === '"') {
          cell += '"';
          index += 1;
        } else {
          quoted = false;
        }
      } else {
        cell += char;
      }
    } else if (char === '"') {
      quoted = true;
    } else if (char === ",") {
      row.push(cell);
      cell = "";
    } else if (char === "\n") {
      row.push(cell.replace(/\r$/, ""));
      if (row.some((value) => value.length)) rows.push(row);
      row = [];
      cell = "";
    } else {
      cell += char;
    }
  }
  if (cell.length || row.length) {
    row.push(cell.replace(/\r$/, ""));
    if (row.some((value) => value.length)) rows.push(row);
  }
  const header = rows.shift() || [];
  return rows.map((values) => Object.fromEntries(header.map((key, index) => [key, values[index] ?? ""])));
}

function routePatternSlug(pattern) {
  if (pattern === "/") return "home";
  if (pattern === "/courses") return "courses";
  if (pattern === "/courses/{courseSlug}") return "course-detail";
  if (pattern === "/contact") return "contact";
  return pattern.replace(/[^a-z0-9]+/gi, "-").replace(/^-|-$/g, "").toLowerCase();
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
    .waitForFunction(() => Array.from(document.images).every((img) => img.complete && img.naturalWidth > 0), null, { timeout: 15000 })
    .catch(() => undefined);
  await page.waitForLoadState("networkidle", { timeout: 12000 }).catch(() => undefined);
}

async function browserFetch(page, url, init = {}) {
  return page.evaluate(
    async ({ url, init }) => {
      const response = await fetch(url, { ...init, cache: "no-store", credentials: "same-origin" });
      return {
        status: response.status,
        cacheControl: response.headers.get("cache-control") || "",
        body: (await response.text()).slice(0, 4000),
      };
    },
    { url, init },
  );
}

async function gotoPublic(browser, url, viewport = { width: 390, height: 844 }) {
  const context = await browser.newContext({ viewport, locale: "zh-CN" });
  const page = await context.newPage();
  const response = await page.goto(url, { waitUntil: "domcontentloaded", timeout: 45000 });
  return { context, page, response };
}

async function publicText(browser, url) {
  const { context, page } = await gotoPublic(browser, url);
  try {
    await page.locator("main h1").first().waitFor({ timeout: 15000 });
    await waitImages(page);
    return await page.locator("body").innerText();
  } finally {
    await context.close();
  }
}

async function publicCheck(browser, url) {
  const { context, page, response } = await gotoPublic(browser, url);
  try {
    await page.waitForLoadState("domcontentloaded", { timeout: 20000 }).catch(() => undefined);
    await page.locator("body").waitFor({ timeout: 15000 });
    await waitImages(page);
    return {
      status: response ? response.status() : 0,
      title: await page.locator("main h1").first().innerText({ timeout: 2000 }).catch(() => ""),
      text: await page.locator("body").innerText(),
      links: await page.locator('a[href^="/works/"]').evaluateAll((items) => items.map((item) => item.getAttribute("href") || "")),
    };
  } finally {
    await context.close();
  }
}

async function openWorkspace(browser, username, targetPath = "/workspace/works", viewport = { width: 1440, height: 1000 }) {
  const context = await browser.newContext({ viewport, locale: "zh-CN" });
  const page = await context.newPage();
  page.on("dialog", (dialog) => dialog.accept().catch(() => undefined));
  await page.goto(`http://app.r5.portal.test:3010${targetPath}`, { waitUntil: "domcontentloaded", timeout: 45000 });
  if (await page.locator("#username").count()) await login(page, username);
  await page.waitForURL((url) => url.host === "app.r5.portal.test:3010" && url.pathname.startsWith("/workspace"), { timeout: 30000 });
  if (new URL(page.url()).pathname !== targetPath) {
    await page.goto(`http://app.r5.portal.test:3010${targetPath}`, { waitUntil: "domcontentloaded", timeout: 45000 });
  }
  await page.waitForLoadState("networkidle", { timeout: 20000 }).catch(() => undefined);
  return { context, page };
}

async function login(page, username) {
  await page.waitForSelector("#username", { timeout: 20000 });
  const authUrl = new URL(page.url());
  await page.fill("#username", username);
  await page.fill("#password", password);
  await page.click("button[type=submit]");
  return authUrl;
}

async function openAdmin(browser, username, targetPath = "/admin/content") {
  const context = await browser.newContext({ viewport: { width: 1440, height: 1000 }, locale: "zh-CN" });
  const page = await context.newPage();
  page.on("dialog", (dialog) => dialog.accept().catch(() => undefined));
  await page.goto(`http://admin.r5.portal.test:3010${targetPath}`, { waitUntil: "domcontentloaded", timeout: 45000 });
  let authUrl = null;
  if (await page.locator("#username").count()) {
    authUrl = await login(page, username);
  }
  await page.waitForURL((url) => url.host === "admin.r5.portal.test:3010" && url.pathname.startsWith("/admin"), { timeout: 30000 });
  if (new URL(page.url()).pathname !== targetPath) {
    await page.goto(`http://admin.r5.portal.test:3010${targetPath}`, { waitUntil: "domcontentloaded", timeout: 45000 });
  }
  await page.waitForLoadState("networkidle", { timeout: 20000 }).catch(() => undefined);
  return { context, page, authUrl };
}

const siteSelect = (page) => page.locator("form.admin-section select").nth(0);
const searchInput = (page) => page.locator('form.admin-section label:has-text("搜索") input');
const sitePanel = (page) => page.locator('section[aria-label="站点展示"]');
const reviewPanel = (page) => page.locator('section[aria-label="发布审核"]');
const editorSection = (page) => page.locator('section[aria-label="内容编辑"]');
const detailAside = (page) => page.locator('aside[aria-label="内容详情"]');

async function adminTab(page, label) {
  await page.locator('nav[aria-label="内容库分区"]').getByRole("button", { name: label, exact: true }).click();
}

async function adminSearch(page, siteId, tabLabel, query) {
  await siteSelect(page).selectOption(siteId);
  await adminTab(page, tabLabel);
  await searchInput(page).fill(query);
  await page.locator("form.admin-section").getByRole("button", { name: "查询", exact: true }).click();
  await page.waitForLoadState("networkidle", { timeout: 12000 }).catch(() => undefined);
}

async function openEntity(page, siteId, tabLabel, query, title) {
  await adminSearch(page, siteId, tabLabel, query);
  const row = page.locator("tbody tr", { hasText: title }).first();
  await row.waitFor({ timeout: 15000 });
  await row.getByRole("button", { name: title, exact: true }).click();
  await sitePanel(page).waitFor({ timeout: 15000 });
  return row;
}

async function transitionRow(page, row, actionLabel, expectText) {
  await row.getByRole("button", { name: actionLabel, exact: true }).click();
  await page.getByText(expectText).first().waitFor({ timeout: 15000 });
  await page.waitForLoadState("networkidle", { timeout: 12000 }).catch(() => undefined);
}

async function reviewAndPublishCurrent(page, opts = {}) {
  const { expectPreviewText = "", bindRevision = null } = opts;
  const calls = [];
  const onRequest = (request) => {
    const url = new URL(request.url());
    if (request.method() === "POST" && /\/content\/publish$/.test(url.pathname)) {
      let payload = null;
      try {
        payload = request.postDataJSON();
      } catch {
        payload = null;
      }
      calls.push({ pathname: url.pathname, payload });
    }
  };
  page.on("request", onRequest);
  try {
    if (bindRevision !== null) {
      await sitePanel(page).locator("label", { hasText: "固定修订" }).locator("input").fill(String(bindRevision));
      await page.getByRole("button", { name: "保存站点绑定", exact: true }).click();
      await page.getByText("站点绑定已更新为草稿").first().waitFor({ timeout: 15000 });
    }
    await page.getByRole("button", { name: "审核并发布到本站", exact: true }).click();
    const digestLocator = page.getByTestId("candidate-digest");
    await digestLocator.waitFor({ timeout: 15000 });
    const digestBefore = (await digestLocator.innerText()).trim();
    if (!/^sha256:[0-9a-f]{64}$/.test(digestBefore)) throw new Error("candidate digest format invalid");
    const previewResponsePromise = page.waitForResponse(
      (response) => new URL(response.url()).pathname.startsWith("/api/admin/content-preview/"),
      { timeout: 15000 },
    );
    await page.getByRole("button", { name: "生成私有预览", exact: true }).click();
    const previewResponse = await previewResponsePromise;
    const previewPath = new URL(previewResponse.url()).pathname;
    const handle = previewPath.split("/").pop();
    secrets.add(handle);
    const preview = page.locator('section[aria-label="草稿私有预览"]');
    await preview.waitFor({ timeout: 15000 });
    const previewText = await preview.innerText();
    const previewHeaders = previewResponse.headers();
    const previewOk =
      previewResponse.status() === 200 &&
      previewText.includes("DRAFT") &&
      (!expectPreviewText || previewText.includes(expectPreviewText)) &&
      (previewHeaders["cache-control"] || "").includes("no-store");
    const storage = await page.evaluate(() => JSON.stringify({ ...localStorage }) + JSON.stringify({ ...sessionStorage }));
    const handleSafe = !page.url().includes(handle) && !storage.includes(handle);
    // Anonymous preview read must be denied and must not reveal the unpublished text.
    const anon = await browser.newContext();
    const anonPage = await anon.newPage();
    await anonPage.goto(`${sites.get("education").urlBase}/`, { waitUntil: "domcontentloaded" });
    const anonPreview = await anonPage.evaluate(async (previewPathArg) => {
      const response = await fetch(previewPathArg, { cache: "no-store" });
      return { status: response.status, body: (await response.text()).slice(0, 500) };
    }, previewPath);
    await anon.close();
    const anonDenied = [401, 403, 404].includes(anonPreview.status) && (!expectPreviewText || !anonPreview.body.includes(expectPreviewText));
    const box = reviewPanel(page).locator('input[type="checkbox"]');
    await page.waitForFunction(
      () => {
        const input = document.querySelector('section[aria-label="发布审核"] input[type="checkbox"]');
        return input && !input.hasAttribute("disabled");
      },
      null,
      { timeout: 15000 },
    );
    await box.check();
    await page.getByRole("button", { name: "确认发布", exact: true }).click();
    const publishedMessage = `已发布到 ${opts.siteId || "education"} · ${opts.locale || "zh-CN"}`;
    await page.getByText(publishedMessage).first().waitFor({ timeout: 15000 });
    await page.waitForTimeout(500);
    const posted = calls.length ? calls[calls.length - 1].payload?.candidateDigest : null;
    return {
      digestBefore,
      digestMatchesRequest: posted === digestBefore,
      publishCalls: calls.length,
      previewOk,
      handleSafe,
      anonPreviewStatus: anonPreview.status,
      anonDenied,
      previewPath,
      handle,
    };
  } finally {
    page.off("request", onRequest);
  }
}

const routeRows = parseCsv(fs.readFileSync(routeMatrixPath, "utf8"));
let browser = await launchBrowser();

try {
  // A6: 128 route/viewport combinations (64 wave-1 + 64 wave-2).
  for (const row of routeRows) {
    const site = sites.get(row.siteId);
    const width = Number(row.width);
    const pattern = row.routePattern;
    const courseCode = row.courseCode || "";
    const route = pattern === "/courses/{courseSlug}" ? `/courses/${site.routeAnchors[courseCode]}` : pattern;
    const expectedCanonical = `http://${row.host}:3010${route === "/" ? "/" : route}`;
    const shotName = `005r5a-${row.siteId}-${routePatternSlug(pattern)}-${width}.png`;
    const expectedContent = row.expected;
    const viewport = { width, height: width <= 390 ? 844 : width <= 768 ? 1024 : 1000 };
    const context = await browser.newContext({ viewport, locale: "zh-CN" });
    const page = await context.newPage();
    const consoleErrors = [];
    const pageErrors = [];
    const requestFailures = [];
    page.on("console", (message) => {
      if (message.type() !== "error") return;
      const location = message.location();
      if ((location?.url || "").includes("/favicon.ico")) return;
      consoleErrors.push(message.text());
    });
    page.on("pageerror", (error) => pageErrors.push(String(error?.message || error)));
    page.on("requestfailed", (request) => {
      const url = request.url();
      if (url.includes("/favicon.ico")) return;
      requestFailures.push(`${request.method()} ${url.split("?")[0]} ${request.failure()?.errorText || ""}`.trim());
    });
    let actualStatus = 0;
    let canonical = "";
    let errorCode = "";
    let shotWritten = "";
    try {
      const response = await page.goto(`http://${row.host}:3010${route}`, { waitUntil: "domcontentloaded", timeout: 45000 });
      actualStatus = response ? response.status() : 0;
      if (actualStatus !== 200) throw new Error(`HTTP ${actualStatus}`);
      const h1Locator = page.locator("main h1").first();
      await h1Locator.waitFor({ timeout: 25000 });
      await waitImages(page);
      const info = await page.evaluate(() => {
        const shell = document.querySelector(".site-shell");
        const style = shell ? getComputedStyle(shell) : null;
        const canonicalLink = document.querySelector('link[rel="canonical"]')?.getAttribute("href") || "";
        const text = shell?.innerText || "";
        return {
          title: document.title || "",
          host: location.host,
          pathname: location.pathname,
          lang: shell?.getAttribute("lang") || "",
          shellClass: shell?.className || "",
          blue: style?.getPropertyValue("--blue").trim() || "",
          navy: style?.getPropertyValue("--navy").trim() || "",
          canonical: canonicalLink,
          docOverflow: document.documentElement.scrollWidth - document.documentElement.clientWidth,
          bodyOverflow: document.body.scrollWidth - document.documentElement.clientWidth,
          loginForm: Boolean(document.querySelector("form #username, #password, input[type=password]")),
          h1: document.querySelector("main h1")?.textContent?.trim() || "",
          text,
          navCount: document.querySelectorAll(".site-nav a").length,
          bottomNavCount: document.querySelectorAll(".site-bottom-nav a").length,
          activeNav: document.querySelectorAll('.site-nav a[aria-current="page"], .site-bottom-nav a[aria-current="page"]').length,
          navLinksSafe: Array.from(document.querySelectorAll(".site-nav a, .site-bottom-nav a")).every((anchor) => {
            const href = anchor.getAttribute("href") || "";
            return href.startsWith("/") && !href.startsWith("//");
          }),
          typedCardHrefs: Array.from(document.querySelectorAll(".typed-directory .typed-card")).map((card) => card.getAttribute("href") || ""),
          detailsCount: document.querySelectorAll(".typed-detail details").length,
          typedCta: document.querySelector(".typed-cta")?.getAttribute("href") || "",
          contactForm: Boolean(document.querySelector('form[aria-label="咨询留资表单"]')),
          contactRequired: Boolean(document.querySelector('form[aria-label="咨询留资表单"] input[name="contact"][required], form[aria-label="咨询留资表单"] textarea[name="purpose"][required]')),
          consentRequired: Boolean(document.querySelector('form[aria-label="咨询留资表单"] input[name="consent"][required]')),
          guardianConsent: Boolean(document.querySelector('form[aria-label="咨询留资表单"] input[name="guardianConsent"]')),
          enrollLinks: Array.from(document.querySelectorAll("a, button")).filter((node) => /立即报名|立即招生|马上报名|enroll now/i.test(node.textContent || "")).length,
          images: Array.from(document.querySelectorAll("img")).filter((img) => img.complete && img.naturalWidth > 0).length,
          brokenImages: Array.from(document.querySelectorAll("img")).filter((img) => img.complete && img.naturalWidth === 0).length,
        };
      });
      canonical = info.canonical;
      if (info.host !== `${row.host}:3010`) throw new Error(`host mismatch ${info.host}`);
      if (info.pathname !== route) throw new Error(`path mismatch ${info.pathname}`);
      if (info.lang !== "zh-CN") throw new Error(`lang mismatch ${info.lang}`);
      if (info.loginForm) throw new Error("login form rendered on public route");
      if (!info.title || info.title.includes("未找到")) throw new Error("missing title or not-found title");
      if (!info.text.includes(site.brand)) throw new Error("site brand missing");
      if (!info.shellClass.includes(`theme-${site.theme}`)) throw new Error("site theme class missing");
      if (info.navCount < 3) throw new Error(`navigation too short (${info.navCount})`);
      if (info.bottomNavCount < 4) throw new Error(`mobile bottom nav too short (${info.bottomNavCount})`);
      if (!info.navLinksSafe) throw new Error("unsafe nav link");
      if (info.docOverflow > 1 || info.bodyOverflow > 1) throw new Error(`horizontal overflow doc=${info.docOverflow} body=${info.bodyOverflow}`);
      if (info.enrollLinks > 0) throw new Error("enrollment call-to-action rendered");
      if (info.brokenImages > 0) throw new Error(`broken images=${info.brokenImages}`);
      if (pattern !== "/courses/{courseSlug}" && info.activeNav < 1) throw new Error("active navigation state missing");
      if (canonical !== expectedCanonical) throw new Error(`canonical mismatch ${canonical}`);
      if (!siteSignatures.has(row.siteId)) {
        siteSignatures.set(row.siteId, { themeClass: `theme-${site.theme}`, blue: info.blue, navy: info.navy, layout: (info.shellClass.match(/layout-[a-z]+/) || [""])[0] });
      }
      if (pattern === "/") {
        if (info.h1 !== site.heroTitle) throw new Error(`home hero mismatch: ${info.h1}`);
        if ((await page.locator(".site-nav a").count()) < 3) throw new Error("desktop nav links missing");
        if (info.images < 1) throw new Error("hero image not rendered");
      } else if (pattern === "/courses") {
        if (info.h1 !== "课程目录") throw new Error(`courses heading mismatch: ${info.h1}`);
        const cardHrefs = info.typedCardHrefs;
        if (cardHrefs.length < 2) throw new Error(`course cards too few: ${cardHrefs.length}`);
        if (!cardHrefs.every((href) => href.startsWith("/courses/"))) throw new Error("course card link invalid");
        if (!info.text.includes("规划中") && !info.text.includes("可咨询开班")) throw new Error("course availability text missing");
      } else if (pattern === "/courses/{courseSlug}") {
        const anchor = site.courses.find((course) => course.slug === site.routeAnchors[courseCode]);
        if (!anchor) throw new Error("anchor course missing from manifest");
        if (info.h1 !== anchor.title) throw new Error(`course title mismatch: ${info.h1}`);
        if (!info.text.includes("课程大纲") || info.detailsCount < 1) throw new Error("course outline not rendered");
        if (!info.text.includes("咨询课程") || info.typedCta !== "/contact") throw new Error("course consultation CTA missing");
        if (!info.text.includes("当前仅接受咨询")) throw new Error("consultation-only statement missing");
        if (!info.text.includes("学时")) throw new Error("course hours missing");
        if (!info.text.includes("学习成果") || !info.text.includes("先修") || !info.text.includes("验收") || !info.text.includes("考核") && !info.text.includes("评价")) throw new Error("course detail facts/outcomes missing");
        if (/立即报名|虚假班期|保证录取/.test(info.text)) throw new Error("prohibited enrollment claim found");
      } else if (pattern === "/contact") {
        if (!info.contactForm || !info.contactRequired || !info.consentRequired) throw new Error("consultation consent form missing");
        if (!info.text.includes("portal-privacy-v1")) throw new Error("privacy notice version missing");
        if (row.siteId === "youth-ai" && !info.guardianConsent) throw new Error("youth guardian consent missing");
      }
      if (consoleErrors.length) throw new Error(`console errors: ${consoleErrors.slice(0, 2).join(" | ")}`);
      if (pageErrors.length) throw new Error(`page errors: ${pageErrors.slice(0, 2).join(" | ")}`);
      if (requestFailures.length) throw new Error(`request failures: ${requestFailures.slice(0, 2).join(" | ")}`);
      const shotPath = path.join(evidenceDir, shotName);
      await page.screenshot({ path: shotPath, fullPage: true, animations: "disabled" });
      if (!fs.existsSync(shotPath) || fs.statSync(shotPath).size < 4096) throw new Error("screenshot missing or too small");
      shotWritten = shotName;
    } catch (error) {
      errorCode = `ROUTE_CHECK_FAILED: ${error instanceof Error ? error.message.split("\n")[0] : String(error)}`;
      if (!shotWritten) {
        try {
          const shotPath = path.join(evidenceDir, shotName);
          await page.screenshot({ path: shotPath, fullPage: true, animations: "disabled" });
          shotWritten = shotName;
        } catch {
          shotWritten = "";
        }
      }
    } finally {
      await context.close();
    }
    const pass = !errorCode;
    if (!pass) routeErrors.push({ siteId: row.siteId, route, width, errorCode: scrub(errorCode) });
    routeResults.push({
      siteId: row.siteId,
      host: row.host,
      route,
      routePattern: pattern,
      courseCode,
      width,
      locale: "zh-CN",
      expectedContent,
      status: pass ? "PASS_FIXTURE" : "FAIL",
      actualStatus,
      canonical,
      buildId,
      testedSha,
      screenshotPath: shotWritten,
      errorCode: pass ? "" : scrub(errorCode),
    });
    if (routeResults.length % 16 === 0) console.log(`route-progress ${routeResults.length}/128 pass=${routeResults.filter((item) => item.status === "PASS_FIXTURE").length}`);
  }
  fs.writeFileSync(path.join(evidenceDir, "005r5a-route-results.json"), JSON.stringify(routeResults, null, 2));

  await step("R5A-A6-01-wave1-routes", async () => {
    const rows = routeResults.filter((item) => Number(item.siteId === "education" || item.siteId === "ai-engineer" || item.siteId === "college-talent" || item.siteId === "enterprise-ai") && item.status === "PASS_FIXTURE");
    record("R5A-A6-01-wave1-routes", rows.length === 64, `wave1Passed=${rows.length}/64 routeRows=${routeResults.length}`);
  });
  await step("R5A-A6-02-wave2-routes", async () => {
    const rows = routeResults.filter((item) => Number(item.siteId === "career-skills" || item.siteId === "educator-ai" || item.siteId === "global-education" || item.siteId === "youth-ai") && item.status === "PASS_FIXTURE");
    record("R5A-A6-02-wave2-routes", rows.length === 64, `wave2Passed=${rows.length}/64 routeRows=${routeResults.length}`);
  });
  await step("R5A-A6-01-route-details", async () => {
    const failed = routeResults.filter((item) => item.status !== "PASS_FIXTURE");
    const uniqueShots = new Set(routeResults.map((item) => item.screenshotPath).filter(Boolean));
    const hashes = new Set();
    for (const name of uniqueShots) {
      hashes.add(crypto.createHash("sha256").update(fs.readFileSync(path.join(evidenceDir, name))).digest("hex"));
    }
    const ok = routeResults.length === 128 && failed.length === 0 && uniqueShots.size === 128 && hashes.size === 128;
    record("R5A-A6-01-route-details", ok, `rows=${routeResults.length}; failed=${failed.length}; uniqueScreenshots=${uniqueShots.size}; uniqueHashes=${hashes.size}; firstFailure=${failed[0] ? `${failed[0].siteId}${failed[0].route}@${failed[0].width}:${failed[0].errorCode}` : "none"}`);
  });
  await step("R5A-A6-01-visual-themes", async () => {
    const signatures = Array.from(siteSignatures.entries()).map(([siteId, value]) => ({ siteId, ...value }));
    const uniqueBlue = new Set(signatures.map((item) => item.blue.toLowerCase()).filter(Boolean));
    const uniqueTheme = new Set(signatures.map((item) => item.themeClass));
    const ok = signatures.length === 8 && uniqueBlue.size === 8 && uniqueTheme.size === 8 && !signatures.some((item) => item.themeClass === "theme-brand");
    record("R5A-A6-01-visual-themes", ok, `sites=${signatures.length}; uniqueBlue=${uniqueBlue.size}; uniqueTheme=${uniqueTheme.size}; layouts=${Array.from(new Set(signatures.map((item) => item.layout))).join(",")}`);
  });

  // Route matrix opened 128 isolated full-page contexts; recycle Chromium before feature flows
  // so long runs do not accumulate renderer memory and crash near the final steps.
  await browser.close();
  browser = await launchBrowser();

  // A1: unknown and wrong hosts must be 404 (browser and API).
  await step("R5A-A1-02-host-negative", async () => {
    const checks = [];
    for (const url of [
      "http://unknown.r5.portal.test:3010/",
      "http://education.portal.test:3010/",
      "http://evil-education.r5.portal.test:3010/",
    ]) {
      const context = await browser.newContext({ viewport: { width: 390, height: 844 } });
      const page = await context.newPage();
      const response = await page.goto(url, { waitUntil: "domcontentloaded", timeout: 30000 }).catch(() => null);
      const status = response ? response.status() : 0;
      const body = await page.locator("body").innerText().catch(() => "");
      checks.push({ host: new URL(url).host, status, hasHero: body.includes("让每个人找到适合自己的AI学习与发展路径") });
      await context.close();
    }
    const apiChecks = [];
    for (const host of ["unknown.r5.portal.test", "education.portal.test", "education.r5.portal.test"]) {
      const context = await browser.newContext();
      const page = await context.newPage();
      const response = await page.goto(`http://${host}:3010/api/public/site`, { waitUntil: "domcontentloaded", timeout: 30000 }).catch(() => null);
      apiChecks.push({ host, status: response ? response.status() : 0 });
      await context.close();
    }
    const ok = checks.every((item) => item.status === 404 && !item.hasHero) && apiChecks[0].status === 404 && apiChecks[1].status === 404 && apiChecks[2].status === 200;
    record("R5A-A1-02-host-negative", ok, `pages=${checks.map((item) => `${item.host}:${item.status}`).join(",")}; api=${apiChecks.map((item) => `${item.host}:${item.status}`).join(",")}`);
  });

  // A6: mobile navigation, keyboard, contact form focus/validation/submit/withdraw.
  await step("R5A-A6-03-mobile-interactions", async () => {
    const context = await browser.newContext({ viewport: { width: 390, height: 844 }, locale: "zh-CN" });
    const page = await context.newPage();
    await page.goto("http://education.r5.portal.test:3010/", { waitUntil: "domcontentloaded" });
    await page.locator("main h1").first().waitFor({ timeout: 15000 });
    await waitImages(page);
    const toggle = page.locator(".site-menu-toggle");
    await toggle.click();
    const drawer = page.locator(".site-drawer");
    await drawer.waitFor({ timeout: 10000 });
    const focusInDrawer = await page.evaluate(() => Boolean(document.activeElement && document.activeElement.closest(".site-drawer")));
    await page.keyboard.press("Escape");
    await drawer.waitFor({ state: "detached", timeout: 10000 });
    const focusBack = await page.evaluate(() => document.activeElement?.classList.contains("site-menu-toggle") || false);
    const drawerClosed = (await toggle.getAttribute("aria-expanded")) === "false";
    await toggle.click();
    await drawer.waitFor({ timeout: 10000 });
    await drawer.getByRole("link", { name: "课程中心", exact: true }).click();
    await page.waitForURL(/\/courses$/, { timeout: 20000 });
    await page.locator("main h1", { hasText: "课程目录" }).waitFor({ timeout: 15000 });
    const mobileOverflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
    await page.goto("http://education.r5.portal.test:3010/courses/gen-101", { waitUntil: "domcontentloaded" });
    await page.locator("main h1").first().waitFor({ timeout: 15000 });
    const firstModule = page.locator(".typed-modules details").first();
    await firstModule.locator("summary").click();
    const moduleExpanded = await firstModule.evaluate((element) => element.hasAttribute("open"));

    await page.goto("http://education.r5.portal.test:3010/contact", { waitUntil: "domcontentloaded" });
    await page.locator('form[aria-label="咨询留资表单"]').waitFor({ timeout: 15000 });
    await waitImages(page);
    const contact = page.locator('form[aria-label="咨询留资表单"] input[name="contact"]');
    await contact.focus();
    const focused = await page.evaluate(() => document.activeElement?.getAttribute("name") || "");
    const postRequests = [];
    page.on("request", (request) => {
      if (request.method() === "POST" && new URL(request.url()).pathname === "/api/public/leads") postRequests.push(request.url());
    });
    await page.locator('form[aria-label="咨询留资表单"] button[type="submit"]').click();
    await page.waitForTimeout(300);
    const blockedByValidation = postRequests.length === 0;
    await contact.fill("r5a-learner@example.test");
    await page.locator('form[aria-label="咨询留资表单"] textarea[name="purpose"]').fill("R5A fixture 咨询演练（合成内容，不含真实个人信息）");
    await page.locator('form[aria-label="咨询留资表单"] input[name="consent"]').check();
    await page.locator('form[aria-label="咨询留资表单"] button[type="submit"]').click();
    await page.locator('form[aria-label="咨询留资表单"] p[role="status"]').filter({ hasText: "已受理" }).waitFor({ timeout: 15000 });
    const receiptButton = page.locator('form[aria-label="咨询留资表单"] button', { hasText: "撤回本次同意" });
    await receiptButton.waitFor({ timeout: 10000 });
    const accepted = postRequests.length === 1;
    await receiptButton.click();
    await page.locator('form[aria-label="咨询留资表单"] p[role="status"]').filter({ hasText: "已撤回，编号" }).waitFor({ timeout: 15000 });
    const withdrawn = true;
    const contactOverflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
    await context.close();
    const ok = focusInDrawer && focusBack && drawerClosed && mobileOverflow <= 1 && moduleExpanded && focused === "contact" && blockedByValidation && accepted && withdrawn && contactOverflow <= 1;
    record("R5A-A6-03-mobile-interactions", ok, `drawerFocus=${focusInDrawer}; escapeReturnedFocus=${focusBack}; drawerClosed=${drawerClosed}; courseNavOverflow=${mobileOverflow}; chapterExpanded=${moduleExpanded}; contactFocused=${focused === "contact"}; nativeValidationBlocked=${blockedByValidation}; leadAccepted=${accepted}; consentWithdrawn=${withdrawn}; contactOverflow=${contactOverflow}`);
  });

  // A2: real CMS editor -> review -> publish -> anonymous, then rollback.
  const cmsMarker = `R5A-CMS-${runId}`;
  await step("R5A-A2-02-cms-edit-independent-audit", async () => {
    const { context: editorContext, page: editorPage, authUrl } = await openAdmin(browser, "r5a_editor", "/admin/sites/education");
    await editorPage.locator(".cms-workbench").waitFor({ timeout: 20000 });
    await editorPage.locator(".cms-status").waitFor({ timeout: 10000 });
    const authAuthorityOk = Boolean(authUrl && authUrl.hostname === "127.0.0.1" && authUrl.port === "8100");
    const heroBlock = editorPage.locator(".cms-right fieldset.cms-block").first();
    await heroBlock.locator('label:has-text("标题") input').fill(`${cmsMarker} 主视觉`);
    await editorPage.locator(".cms-right details.cms-config-panel summary").click();
    await editorPage.locator('.cms-config-fields .cms-nav-row input[aria-label="导航名称"]').first().fill("首页·R5A");
    const ctaBlock = editorPage.locator(".cms-right fieldset.cms-block").filter({ has: editorPage.locator("legend", { hasText: "· cta" }) }).first();
    await ctaBlock.locator('label:has-text("按钮文字") input').first().fill(`预约咨询-${runId}`);
    await editorPage.locator(".cms-toolbar button.cms-save").click();
    await editorPage.locator(".cms-status").filter({ hasText: "草稿已保存" }).waitFor({ timeout: 20000 });
    await editorPage.locator(".cms-workbench").waitFor({ timeout: 20000 });
    const anonymousBefore = await publicText(browser, "http://education.r5.portal.test:3010/");
    const hiddenBeforePublish = !anonymousBefore.includes(cmsMarker) && anonymousBefore.includes(sites.get("education").heroTitle);
    await editorPage.locator(".cms-toolbar").getByRole("button", { name: "提交审核", exact: true }).click();
    await editorPage.locator(".cms-status").filter({ hasText: "已提交审核" }).waitFor({ timeout: 20000 });
    const inReviewBanner = await editorPage.locator(".cms-panel .banner, .cms-workbench .banner").filter({ hasText: "当前语言正在审核" }).count();
    await editorContext.close();

    const { context: reviewerContext, page: reviewerPage } = await openAdmin(browser, "r5a_reviewer", "/admin/sites/education");
    await reviewerPage.locator(".cms-workbench").waitFor({ timeout: 20000 });
    await reviewerPage.locator(".cms-toolbar").getByRole("button", { name: "发布已审核版本", exact: true }).click();
    await reviewerPage.locator(".cms-status").filter({ hasText: "已发布版本 2" }).waitFor({ timeout: 20000 });
    const anonymousAfter = await publicText(browser, "http://education.r5.portal.test:3010/");
    const publishedVisible = anonymousAfter.includes(`${cmsMarker} 主视觉`) && anonymousAfter.includes("首页·R5A") && anonymousAfter.includes(`预约咨询-${runId}`);
    await reviewerPage.screenshot({ path: path.join(evidenceDir, "005r5a-cms-published.png"), fullPage: true });

    // Rollback to published revision 1 through CMS history UI.
    const rows = reviewerPage.locator("section.cms-history tbody tr");
    const rowCount = await rows.count();
    let rollbackClicked = false;
    for (let index = 0; index < rowCount; index += 1) {
      const row = rows.nth(index);
      const firstCell = (await row.locator("td").first().innerText()).trim();
      if (firstCell === "1") {
        await row.getByRole("button", { name: "回滚到此版本", exact: true }).click();
        rollbackClicked = true;
        break;
      }
    }
    await reviewerPage.locator(".cms-status").filter({ hasText: "已回滚到版本 1" }).waitFor({ timeout: 20000 });
    const anonymousRolledBack = await publicText(browser, "http://education.r5.portal.test:3010/");
    const rolledBack = !anonymousRolledBack.includes(cmsMarker) && anonymousRolledBack.includes(sites.get("education").heroTitle);
    await reviewerContext.close();
    const ok = authAuthorityOk && hiddenBeforePublish && inReviewBanner > 0 && publishedVisible && rollbackClicked && rolledBack;
    record("R5A-A2-02-cms-edit-independent-audit", ok, `authAuthority8100=${authAuthorityOk}; hiddenBeforePublish=${hiddenBeforePublish}; inReviewBanner=${inReviewBanner}; publishedVisible=${publishedVisible}; rollbackClicked=${rollbackClicked}; rolledBack=${rolledBack}`);
  });

  // A3-01 + A3-06 + A3-08: course editor modules/hours, submit/approve, exact candidate preview/publish, rollback by hand.
  await step("R5A-A3-01-course-editor", async () => {
    const markerTitle = `R5A合成章节-${runId}`;
    const courseTitle = "AI 通识与数字素养";
    const { context: editorContext, page } = await openAdmin(browser, "r5a_editor", "/admin/content");
    const row = await openEntity(page, "education", "课程", "GEN-101", courseTitle);
    await editorSection(page).getByRole("button", { name: "课程大纲", exact: true }).click();
    const outline = page.locator('section[aria-label="课程大纲"]');
    await outline.waitFor({ timeout: 15000 });
    const headingBefore = await outline.locator("h4").innerText();
    const beforeCount = await outline.locator("fieldset.studio-module").count();
    await outline.getByRole("button", { name: "增加章节", exact: true }).click();
    const afterAddCount = await outline.locator("fieldset.studio-module").count();
    let module = outline.locator("fieldset.studio-module").nth(afterAddCount - 1);
    await module.locator('label:has-text("章节标题") input').fill(markerTitle);
    await module.locator('label:has-text("学时") input').fill("2");
    await module.locator('label:has-text("章节说明") textarea').fill("合成章节说明，仅用于 005R5A fixture 浏览器验收。");
    const hoursAfterAdd = await outline.locator("h4").innerText();
    // Move the new chapter up one position.
    await module.getByRole("button", { name: "上移", exact: true }).click();
    const titlesAfterMove = await outline.locator('fieldset.studio-module label:has-text("章节标题") input').evaluateAll((inputs) => inputs.map((input) => input.value));
    const movedUp = titlesAfterMove[titlesAfterMove.length - 2] === markerTitle && titlesAfterMove[titlesAfterMove.length - 1] !== markerTitle;
    // Delete the last original module to exercise delete while retaining the new marker chapter.
    await outline.locator("fieldset.studio-module").last().getByRole("button", { name: "删除章节", exact: true }).click();
    const afterDeleteCount = await outline.locator("fieldset.studio-module").count();
    const finalTitles = await outline.locator('fieldset.studio-module label:has-text("章节标题") input').evaluateAll((inputs) => inputs.map((input) => input.value));
    const keptNew = finalTitles.includes(markerTitle);
    await editorSection(page).getByRole("button", { name: "保存为新草稿修订", exact: true }).click();
    await page.getByText(/已保存为新草稿修订 r2/).first().waitFor({ timeout: 20000 });
    await detailAside(page).locator("p", { hasText: /r2\s*·/ }).first().waitFor({ timeout: 15000 });
    const pinnedInput = sitePanel(page).locator("label", { hasText: "固定修订" }).locator("input");
    await pinnedInput.fill("2");
    await page.getByRole("button", { name: "保存站点绑定", exact: true }).click();
    await page.getByText("站点绑定已更新为草稿").first().waitFor({ timeout: 15000 });
    const anonymousBefore = await publicText(browser, "http://education.r5.portal.test:3010/courses/gen-101");
    const hiddenBeforePublish = !anonymousBefore.includes(markerTitle);
    await transitionRow(page, row, "提交", "已提交审核");
    await editorContext.close();
    record("R5A-A3-01-course-editor", beforeCount >= 1 && afterAddCount === beforeCount + 1 && hoursAfterAdd !== headingBefore && movedUp && afterDeleteCount === beforeCount && keptNew && hiddenBeforePublish, `modulesBefore=${beforeCount}; modulesAfterAdd=${afterAddCount}; hoursHeadingChanged=${hoursAfterAdd !== headingBefore}; movedUp=${movedUp}; modulesAfterDelete=${afterDeleteCount}; newChapterKept=${keptNew}; hiddenBeforePublish=${hiddenBeforePublish}`);
  });

  await step("R5A-A3-01-course-review-publish-rollback", async () => {
    const markerTitle = `R5A合成章节-${runId}`;
    const courseTitle = "AI 通识与数字素养";
    const { context: reviewerContext, page } = await openAdmin(browser, "r5a_reviewer", "/admin/content");
    const row = await openEntity(page, "education", "课程", "GEN-101", courseTitle);
    await transitionRow(page, row, "批准", "已批准修订");
    await row.getByRole("button", { name: courseTitle, exact: true }).click();
    await sitePanel(page).waitFor({ timeout: 15000 });
    const outcome = await reviewAndPublishCurrent(page, { expectPreviewText: markerTitle, siteId: "education", locale: "zh-CN" });
    const publishedText = await publicText(browser, "http://education.r5.portal.test:3010/courses/gen-101");
    const visibleAfterPublish = publishedText.includes(markerTitle);
    // Manual rollback to the earlier release via UI select + confirm.
    const releaseSelect = sitePanel(page).locator("select").first();
    const options = await releaseSelect.locator("option").evaluateAll((items) => items.map((item) => ({ value: item.value, text: item.textContent || "", disabled: item.disabled })));
    const oldRelease = options.find((item) => item.value && !item.disabled && /r1 ·/.test(item.text));
    let rollbackOk = false;
    let rollbackText = "";
    const bindingBeforeRollback = await sitePanel(page).locator("p").filter({ hasText: "绑定 g" }).first().innerText();
    if (oldRelease) {
      await releaseSelect.selectOption(oldRelease.value);
      await sitePanel(page).getByRole("button", { name: "回滚到所选版本", exact: true }).click();
      await sitePanel(page).getByRole("alertdialog", { name: "确认回滚" }).getByRole("button", { name: "确认回滚", exact: true }).click();
      await page.getByText("已回滚到 r1").first().waitFor({ timeout: 15000 });
      await page.waitForFunction(
        (before) => {
          const panel = document.querySelector('section[aria-label="站点展示"]');
          const line = panel ? Array.from(panel.querySelectorAll("p")).find((item) => (item.textContent || "").includes("绑定 g")) : null;
          return Boolean(line && (line.textContent || "") !== before);
        },
        bindingBeforeRollback,
        { timeout: 15000 },
      );
      rollbackText = await publicText(browser, "http://education.r5.portal.test:3010/courses/gen-101");
      rollbackOk = !rollbackText.includes(markerTitle);
    }
    // Unpublish the site binding through the UI confirmation and verify typed API disappears.
    let unpublishedOk = false;
    if (rollbackOk) {
      await sitePanel(page).getByRole("button", { name: "撤回本站发布", exact: true }).click();
      await sitePanel(page).getByRole("alertdialog", { name: "确认撤回" }).getByRole("button", { name: "确认撤回", exact: true }).click();
      await page.getByText("已撤回本站发布").first().waitFor({ timeout: 15000 });
      const typedApi = await publicCheck(browser, "http://education.r5.portal.test:3010/api/public/content/courses/gen-101");
      const pageAfterUnpublish = await publicCheck(browser, "http://education.r5.portal.test:3010/courses/gen-101");
      unpublishedOk = typedApi.status === 404 && !pageAfterUnpublish.text.includes(markerTitle);
    }
    await page.screenshot({ path: path.join(evidenceDir, "005r5a-typed-review.png"), fullPage: true });
    await reviewerContext.close();
    const ok = outcome.previewOk && outcome.digestMatchesRequest && outcome.handleSafe && outcome.anonDenied && outcome.publishCalls === 1 && visibleAfterPublish && Boolean(oldRelease) && rollbackOk && unpublishedOk;
    record("R5A-A3-01-course-review-publish-rollback", ok, `digestShown=${outcome.digestBefore.slice(0, 19)}…; previewOk=${outcome.previewOk}; exactDigestPosted=${outcome.digestMatchesRequest}; handleSafe=${outcome.handleSafe}; anonPreviewDenied=${outcome.anonDenied}(${outcome.anonPreviewStatus}); publishPosts=${outcome.publishCalls}; publicVisible=${visibleAfterPublish}; oldReleaseSelected=${Boolean(oldRelease)}; rolledBackHidden=${rollbackOk}; uiUnpublishHidden=${unpublishedOk}`);
  });

  // A3-02 + A4-03: program editor refs/elective/outcome -> approve -> preview -> publish.
  await step("R5A-A3-02-program-editor", async () => {
    const programMarker = `R5A培养成果-${runId}`;
    const programTitle = "中小学学科个性化学练";
    const { context: editorContext, page } = await openAdmin(browser, "r5a_editor", "/admin/content");
    const row = await openEntity(page, "education", "培养方案", "PR-22", programTitle);
    await editorSection(page).locator('label:has-text("培养成果") textarea').fill(programMarker);
    await editorSection(page).locator('label:has-text("方案学时") input').fill("64");
    await editorSection(page).getByRole("button", { name: "阶段与课程", exact: true }).click();
    const selection = await editorSection(page).locator('label:has-text("课程口径") select').inputValue();
    await editorSection(page).locator('input[aria-label="搜索方案课程（按修读顺序）"]').fill("gen-104");
    await editorSection(page).getByRole("button", { name: "搜索授权目录", exact: true }).click();
    const options = editorSection(page).locator(".studio-options li");
    await options.first().waitFor({ timeout: 15000 });
    await options.filter({ hasText: "GEN-104" }).getByRole("button", { name: "添加", exact: true }).click();
    const refs = await editorSection(page).locator("ol.studio-refs li code").allInnerTexts();
    const addedRef = refs.includes("GEN-104");
    await editorSection(page).getByRole("button", { name: "保存为新草稿修订", exact: true }).click();
    await page.getByText(/已保存为新草稿修订 r2/).first().waitFor({ timeout: 20000 });
    await detailAside(page).locator("p", { hasText: /r2\s*·/ }).first().waitFor({ timeout: 15000 });
    await sitePanel(page).locator("label", { hasText: "固定修订" }).locator("input").fill("2");
    await page.getByRole("button", { name: "保存站点绑定", exact: true }).click();
    await page.getByText("站点绑定已更新为草稿").first().waitFor({ timeout: 15000 });
    const anonymousBefore = await publicText(browser, "http://education.r5.portal.test:3010/programs/pr-22");
    const hiddenBeforePublish = !anonymousBefore.includes(programMarker);
    await transitionRow(page, row, "提交", "已提交审核");
    await editorContext.close();

    const { context: reviewerContext, page: reviewerPage } = await openAdmin(browser, "r5a_reviewer", "/admin/content");
    const reviewerRow = await openEntity(reviewerPage, "education", "培养方案", "PR-22", programTitle);
    await transitionRow(reviewerPage, reviewerRow, "批准", "已批准修订");
    await reviewerRow.getByRole("button", { name: programTitle, exact: true }).click();
    await sitePanel(reviewerPage).waitFor({ timeout: 15000 });
    const outcome = await reviewAndPublishCurrent(reviewerPage, { expectPreviewText: programMarker, siteId: "education", locale: "zh-CN" });
    const publishedText = await publicText(browser, "http://education.r5.portal.test:3010/programs/pr-22");
    const visible = publishedText.includes(programMarker) && publishedText.includes("可选专题集合") && publishedText.includes("Python 与 API 应用预备课");
    await reviewerContext.close();
    const ok = selection === "elective" && addedRef && hiddenBeforePublish && outcome.previewOk && outcome.digestMatchesRequest && outcome.handleSafe && outcome.anonDenied && outcome.publishCalls === 1 && visible;
    record("R5A-A3-02-program-editor", ok, `selection=${selection}; addedGEN104=${addedRef}; hiddenBeforePublish=${hiddenBeforePublish}; previewOk=${outcome.previewOk}; exactDigestPosted=${outcome.digestMatchesRequest}; publishPosts=${outcome.publishCalls}; publicShowsOutcomeElectiveAndRef=${visible}`);
  });

  // A3-03 + A4-02: product editor keeps claims planned; forged verified claim is rejected; publish FAQ/flow detail.
  await step("R5A-A3-03-product-editor", async () => {
    const productMarker = `R5A产品摘要-${runId}`;
    const featureMarker = `合成规划能力-${runId}`;
    const productTitle = "AI Platform";
    const { context: editorContext, page } = await openAdmin(browser, "r5a_editor", "/admin/content");
    const row = await openEntity(page, "education", "产品", "ai-platform", productTitle);
    await editorSection(page).locator('label:has-text("产品摘要") textarea').fill(productMarker);
    const csrf = JSON.parse((await browserFetch(page, "/api/csrf")).body).csrfToken;
    secrets.add(csrf);
    const detailResponse = await browserFetch(page, "/api/admin/content/product-ai-platform?siteId=education");
    const detail = JSON.parse(detailResponse.body);
    const forged = JSON.parse(JSON.stringify(detail.payload));
    forged.features = forged.features.map((feature, index) => (index === 0 ? { ...feature, claimState: "verified", proofRef: "forged" } : feature));
    const forge = await browserFetch(page, "/api/admin/content/product-ai-platform/revisions", {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-CSRF-Token": csrf },
      body: JSON.stringify({ expectedEditVersion: detail.editVersion, payload: forged }),
    });
    await editorSection(page).getByRole("button", { name: "能力与流程", exact: true }).click();
    await editorSection(page).getByRole("button", { name: "增加能力（规划中）", exact: true }).click();
    const featureInputs = editorSection(page).locator('input[aria-label^="能力 "]');
    await featureInputs.last().fill(featureMarker);
    const verifiedBadges = await editorSection(page).locator(".studio-badge").filter({ hasText: "已核验" }).count();
    await editorSection(page).getByRole("button", { name: "保存为新草稿修订", exact: true }).click();
    await page.getByText(/已保存为新草稿修订 r2/).first().waitFor({ timeout: 20000 });
    await detailAside(page).locator("p", { hasText: /r2\s*·/ }).first().waitFor({ timeout: 15000 });
    await sitePanel(page).locator("label", { hasText: "固定修订" }).locator("input").fill("2");
    await page.getByRole("button", { name: "保存站点绑定", exact: true }).click();
    await page.getByText("站点绑定已更新为草稿").first().waitFor({ timeout: 15000 });
    const anonymousBefore = await publicText(browser, "http://education.r5.portal.test:3010/products/ai-platform");
    const hiddenBeforePublish = !anonymousBefore.includes(productMarker);
    await transitionRow(page, row, "提交", "已提交审核");
    await editorContext.close();

    const { context: reviewerContext, page: reviewerPage } = await openAdmin(browser, "r5a_reviewer", "/admin/content");
    const reviewerRow = await openEntity(reviewerPage, "education", "产品", "ai-platform", productTitle);
    await transitionRow(reviewerPage, reviewerRow, "批准", "已批准修订");
    await reviewerRow.getByRole("button", { name: productTitle, exact: true }).click();
    await sitePanel(reviewerPage).waitFor({ timeout: 15000 });
    const outcome = await reviewAndPublishCurrent(reviewerPage, { expectPreviewText: productMarker, siteId: "education", locale: "zh-CN" });
    const publishedText = await publicText(browser, "http://education.r5.portal.test:3010/products/ai-platform");
    const visible = publishedText.includes(productMarker) && publishedText.includes(featureMarker) && publishedText.includes("规划中，待证据") && !publishedText.includes("已核验") && publishedText.includes("使用流程") && publishedText.includes("是否可直接体验？") && publishedText.includes("适用场景");
    await reviewerContext.close();
    const ok = [409, 422].includes(forge.status) && verifiedBadges === 0 && hiddenBeforePublish && outcome.previewOk && outcome.digestMatchesRequest && outcome.handleSafe && outcome.anonDenied && outcome.publishCalls === 1 && visible;
    record("R5A-A3-03-product-editor", ok, `forgeStatus=${forge.status}; verifiedBadgesInEditor=${verifiedBadges}; hiddenBeforePublish=${hiddenBeforePublish}; previewOk=${outcome.previewOk}; exactDigestPosted=${outcome.digestMatchesRequest}; publishPosts=${outcome.publishCalls}; publicPlannedClaims=${visible}`);
  });

  // A3-04 + A4-03: AI faculty role is plainly labeled; human role has no invented real identity.
  await step("R5A-A3-04-faculty-editor", async () => {
    const facultyMarker = `R5A导师职责-${runId}`;
    const roleTitle = "课程 AI 导师";
    const { context: editorContext, page } = await openAdmin(browser, "r5a_editor", "/admin/content");
    const row = await openEntity(page, "education", "师资角色", "ai-course-tutor", roleTitle);
    const kind = await editorSection(page).locator('label:has-text("角色类型") select').inputValue();
    const roleNote = await editorSection(page).innerText();
    await editorSection(page).locator('label:has-text("职责与能力") textarea').fill(facultyMarker);
    await editorSection(page).getByRole("button", { name: "保存为新草稿修订", exact: true }).click();
    await page.getByText(/已保存为新草稿修订 r2/).first().waitFor({ timeout: 20000 });
    await detailAside(page).locator("p", { hasText: /r2\s*·/ }).first().waitFor({ timeout: 15000 });
    await sitePanel(page).locator("label", { hasText: "固定修订" }).locator("input").fill("2");
    await page.getByRole("button", { name: "保存站点绑定", exact: true }).click();
    await page.getByText("站点绑定已更新为草稿").first().waitFor({ timeout: 15000 });
    const anonymousBefore = await publicText(browser, "http://education.r5.portal.test:3010/faculty/ai-course-tutor");
    const hiddenBeforePublish = !anonymousBefore.includes(facultyMarker);
    await transitionRow(page, row, "提交", "已提交审核");
    await editorContext.close();

    const { context: reviewerContext, page: reviewerPage } = await openAdmin(browser, "r5a_reviewer", "/admin/content");
    const reviewerRow = await openEntity(reviewerPage, "education", "师资角色", "ai-course-tutor", roleTitle);
    await transitionRow(reviewerPage, reviewerRow, "批准", "已批准修订");
    await reviewerRow.getByRole("button", { name: roleTitle, exact: true }).click();
    await sitePanel(reviewerPage).waitFor({ timeout: 15000 });
    const outcome = await reviewAndPublishCurrent(reviewerPage, { expectPreviewText: facultyMarker, siteId: "education", locale: "zh-CN" });
    const aiText = await publicText(browser, "http://education.r5.portal.test:3010/faculty/ai-course-tutor");
    const humanText = await publicText(browser, "http://education.r5.portal.test:3010/faculty/engineering-mentor");
    const listText = await publicText(browser, "http://education.r5.portal.test:3010/faculty");
    const aiVisible = aiText.includes(facultyMarker) && aiText.includes("AI 导师") && aiText.includes("不假扮人类") && aiText.includes("师资安排待确认");
    const humanNoFakeProfile = humanText.includes("教学角色") && humanText.includes("师资安排待确认") && humanText.includes("公开姓名与头像需完成授权") && !humanText.includes("已核验资历");
    const listNoFakeProfile = listText.includes("不展示未经授权的姓名、头像或资历") && !listText.includes("已核验资历");
    await reviewerContext.close();
    const ok = kind === "ai_role_template" && roleNote.includes("不得填写真实姓名") && hiddenBeforePublish && outcome.previewOk && outcome.digestMatchesRequest && outcome.publishCalls === 1 && aiVisible && humanNoFakeProfile && listNoFakeProfile;
    record("R5A-A3-04-faculty-editor", ok, `roleKind=${kind}; roleTemplateNoRealNameNote=${roleNote.includes("不得填写真实姓名")}; hiddenBeforePublish=${hiddenBeforePublish}; previewOk=${outcome.previewOk}; publishPosts=${outcome.publishCalls}; aiLabeledAndPending=${aiVisible}; humanRoleNoInventedProfile=${humanNoFakeProfile}; listNoFakeProfile=${listNoFakeProfile}`);
  });

  // A3-05 + A4-03: synthetic project template tasks/rubric edit and public non-work labeling.
  await step("R5A-A3-05-project-editor", async () => {
    const projectMarker = `R5A合成任务-${runId}`;
    const projectTitle = "合成项目模板｜知习行教育 AI 应用实践";
    const { context: editorContext, page } = await openAdmin(browser, "r5a_editor", "/admin/content");
    const row = await openEntity(page, "education", "项目模板", "project-education", projectTitle);
    await editorSection(page).getByRole("button", { name: "任务及成果", exact: true }).click();
    const taskField = editorSection(page).locator("fieldset.studio-fieldset").filter({ has: page.locator("legend", { hasText: "任务步骤 / 里程碑" }) }).first();
    await taskField.getByRole("button", { name: "增加", exact: true }).click();
    await taskField.locator('input[aria-label^="任务步骤 / 里程碑"]').last().fill(projectMarker);
    await editorSection(page).locator('label:has-text("交付成果") textarea').fill(`${projectMarker} 的合成交付物（仅 fixture）`);
    await editorSection(page).getByRole("button", { name: "保存为新草稿修订", exact: true }).click();
    await page.getByText(/已保存为新草稿修订 r2/).first().waitFor({ timeout: 20000 });
    await detailAside(page).locator("p", { hasText: /r2\s*·/ }).first().waitFor({ timeout: 15000 });
    await sitePanel(page).locator("label", { hasText: "固定修订" }).locator("input").fill("2");
    await page.getByRole("button", { name: "保存站点绑定", exact: true }).click();
    await page.getByText("站点绑定已更新为草稿").first().waitFor({ timeout: 15000 });
    const anonymousBefore = await publicText(browser, "http://education.r5.portal.test:3010/projects/project-education");
    const hiddenBeforePublish = !anonymousBefore.includes(projectMarker);
    await transitionRow(page, row, "提交", "已提交审核");
    await editorContext.close();

    const { context: reviewerContext, page: reviewerPage } = await openAdmin(browser, "r5a_reviewer", "/admin/content");
    const reviewerRow = await openEntity(reviewerPage, "education", "项目模板", "project-education", projectTitle);
    await transitionRow(reviewerPage, reviewerRow, "批准", "已批准修订");
    await reviewerRow.getByRole("button", { name: projectTitle, exact: true }).click();
    await sitePanel(reviewerPage).waitFor({ timeout: 15000 });
    const outcome = await reviewAndPublishCurrent(reviewerPage, { expectPreviewText: projectMarker, siteId: "education", locale: "zh-CN" });
    const publishedText = await publicText(browser, "http://education.r5.portal.test:3010/projects/project-education");
    const visible = publishedText.includes(projectMarker) && publishedText.includes("项目模板 · 非学员成果") && publishedText.includes("样例仅供教学说明，不会作为公开作品") && publishedText.includes("咨询项目安排") && publishedText.includes("评价标准");
    await reviewerContext.close();
    const ok = hiddenBeforePublish && outcome.previewOk && outcome.digestMatchesRequest && outcome.publishCalls === 1 && visible;
    record("R5A-A3-05-project-editor", ok, `hiddenBeforePublish=${hiddenBeforePublish}; previewOk=${outcome.previewOk}; exactDigestPosted=${outcome.digestMatchesRequest}; publishPosts=${outcome.publishCalls}; publicSyntheticTemplateLabeled=${visible}`);
  });

  // A3-06: CMS zh-CN and en-US releases advance independently.
  await step("R5A-A3-06-locale-independent-release", async () => {
    const enMarker = `R5A-EN-${runId}`;
    const site = sites.get("ai-engineer");
    const { context: editorContext, page } = await openAdmin(browser, "r5a_editor", "/admin/sites/ai-engineer");
    await page.locator(".cms-workbench").waitFor({ timeout: 20000 });
    await page.locator(".cms-toolbar select").selectOption("en-US");
    const copyButton = page.getByRole("button", { name: "从 zh-CN 复制页面到编辑器", exact: true });
    await copyButton.waitFor({ timeout: 15000 });
    await copyButton.click();
    await page.locator(".cms-right fieldset.cms-block").first().waitFor({ timeout: 15000 });
    await page.locator(".cms-right fieldset.cms-block").first().locator('label:has-text("标题") input').fill(enMarker);
    await page.locator(".cms-toolbar button.cms-save").click();
    await page.locator(".cms-status").filter({ hasText: "草稿已保存" }).waitFor({ timeout: 20000 });
    await page.locator(".cms-workbench").waitFor({ timeout: 20000 });
    const zhBefore = await publicText(browser, `${site.urlBase}/`);
    const enHiddenBefore = !zhBefore.includes(enMarker);
    await page.locator(".cms-toolbar").getByRole("button", { name: "提交审核", exact: true }).click();
    await page.locator(".cms-status").filter({ hasText: "已提交审核" }).waitFor({ timeout: 20000 });
    await editorContext.close();

    const { context: reviewerContext, page: reviewerPage } = await openAdmin(browser, "r5a_reviewer", "/admin/sites/ai-engineer");
    await reviewerPage.locator(".cms-workbench").waitFor({ timeout: 20000 });
    await reviewerPage.locator(".cms-toolbar select").selectOption("en-US");
    await reviewerPage.locator(".cms-workbench .banner").filter({ hasText: "当前语言正在审核" }).waitFor({ timeout: 15000 });
    await reviewerPage.locator(".cms-toolbar").getByRole("button", { name: "发布已审核版本", exact: true }).click();
    await reviewerPage.locator(".cms-status").filter({ hasText: "已发布版本" }).waitFor({ timeout: 20000 });
    await reviewerContext.close();
    const enText = await publicText(browser, `${site.urlBase}/?locale=en-US`);
    const zhAfter = await publicText(browser, `${site.urlBase}/`);
    const enVisible = enText.includes(enMarker) && !zhAfter.includes(enMarker) && zhAfter.includes(site.heroTitle) && enHiddenBefore;
    record("R5A-A3-06-locale-independent-release", enVisible, `enPublishedVisible=${enText.includes(enMarker)}; zhUnchanged=${!zhAfter.includes(enMarker) && zhAfter.includes(site.heroTitle)}; enHiddenBeforePublish=${enHiddenBefore}`);
  });

  // A5-01/A5-03: synthetic adult grant is the only eligible source; minor/team/age/contributor negatives are rejected.
  await step("R5A-A5-01-workspace-draft", async () => {
    const { context, page } = await openWorkspace(browser, "r5a_learner");
    await page.locator("h1", { hasText: "作品中心" }).waitFor({ timeout: 20000 });
    await page.getByText("AICourse：可回源核验").first().waitFor({ timeout: 15000 });
    const importForm = page.locator("form.wc-import-form");
    const eligibleSelect = importForm.locator('select[name="eligible"]');
    await page.waitForFunction(
      () => document.querySelectorAll('form.wc-import-form select[name="eligible"] option').length > 1,
      null,
      { timeout: 15000 },
    );
    showcaseState.eligibleOptions = await eligibleSelect.locator("option").allInnerTexts();
    await importForm.locator('select[name="siteId"]').selectOption("education");
    await eligibleSelect.selectOption({ index: 1 });
    await page.locator(".wc-preview").waitFor({ timeout: 15000 });
    const previewText = await page.locator(".wc-preview").innerText();
    const previewOk = previewText.includes("导入前核验") && previewText.includes("public_showcase") && previewText.includes("成年已验证") && previewText.includes("团队授权完整");
    await importForm.locator('input[name="slug"]').fill(showcaseState.slug);
    await importForm.locator('input[name="title"]').fill(showcaseState.title);
    await importForm.locator('textarea[name="summary"]').fill("R5A 隔离 fixture 合成作品摘要（非真实学员成果、学校案例或商业产品）。");
    await importForm.locator('input[name="confirm"]').check();
    await page.getByRole("button", { name: "创建展示草稿", exact: true }).click();
    const created = page.locator(".wc-work-item", { hasText: showcaseState.slug }).first();
    await created.waitFor({ timeout: 15000 });
    await page.waitForFunction(
      (slug) => Array.from(document.querySelectorAll(".wc-work-item")).some((item) => item.getAttribute("data-slug") === slug && item.getAttribute("data-state") === "draft"),
      showcaseState.slug,
      { timeout: 15000 },
    );
    await created.getByRole("button", { name: "编辑信息", exact: true }).click();
    const editForm = created.locator("form.wc-edit-form");
    await editForm.locator('textarea[name="summary"]').fill("R5A 隔离 fixture 合成作品摘要（编辑后，非真实学员成果、学校案例或商业产品）。");
    await editForm.locator('select[name="category"]').selectOption("software");
    await editForm.getByRole("button", { name: "保存修改", exact: true }).click();
    await created.getByText("编辑后").first().waitFor({ timeout: 15000 });
    await page.screenshot({ path: path.join(evidenceDir, "005r5a-showcase-workspace.png"), fullPage: true });
    const csrf = JSON.parse((await browserFetch(page, "/api/csrf")).body).csrfToken;
    secrets.add(csrf);
    for (const [label, workId] of [
      ["minor", "r5a-work-minor"],
      ["team", "r5a-work-team-incomplete"],
      ["ageUnknown", "r5a-work-age-unknown"],
      ["otherContributor", "r5a-work-other-contributor"],
    ]) {
      const result = await browserFetch(page, "/api/workspace/works", {
        method: "POST",
        headers: { "Content-Type": "application/json", "X-CSRF-Token": csrf },
        body: JSON.stringify({
          siteId: "education",
          ownerProduct: "ai-course",
          workId,
          revisionId: "rev-1",
          slug: `r5a-negative-${label}`,
          title: "不得创建的负例",
          summary: "负例",
        }),
      });
      showcaseState.negativeStatuses[label] = result.status;
    }
    await created.getByRole("button", { name: "提交审核", exact: true }).click();
    await page.waitForFunction(
      (slug) => Array.from(document.querySelectorAll(".wc-work-item")).some((item) => item.getAttribute("data-slug") === slug && item.getAttribute("data-state") === "in_review"),
      showcaseState.slug,
      { timeout: 15000 },
    );
    showcaseState.draftSubmitted = true;
    await context.close();
    const optionList = showcaseState.eligibleOptions.join(" | ");
    const onlyAdult = showcaseState.eligibleOptions.length === 2 && optionList.includes("合成作品：校园节能数据看板") && !optionList.includes("未成年人") && !optionList.includes("缺成员") && !optionList.includes("未核验") && !optionList.includes("他人");
    record("R5A-A5-01-workspace-draft", showcaseState.draftSubmitted && onlyAdult && previewOk, `eligibleOptions=${showcaseState.eligibleOptions.length}; onlySyntheticAdult=${onlyAdult}; importPreview=${previewOk}; draftEditedAndSubmittedToReview=${showcaseState.draftSubmitted}`);
  });

  await step("R5A-A5-03-age-team-negative", async () => {
    const values = showcaseState.negativeStatuses;
    const ok = ["minor", "team", "ageUnknown", "otherContributor"].every((key) => values[key] === 403);
    record("R5A-A5-03-age-team-negative", ok, `minor=${values.minor}; teamIncomplete=${values.team}; ageUnknown=${values.ageUnknown}; otherContributor=${values.otherContributor}; allRejected=${ok}`);
  });

  // A5-02: reviewer approves/publishes via UI; anonymous listing/detail/profile/org read the source projection.
  await step("R5A-A5-02-showcase-publish-public", async () => {
    const site = sites.get("education");
    const { context: reviewerContext, page: reviewerPage } = await openAdmin(browser, "r5a_reviewer", "/admin/works");
    await reviewerPage.locator("h1", { hasText: "成果运营" }).waitFor({ timeout: 20000 });
    const row = reviewerPage.locator("tbody tr", { hasText: showcaseState.slug }).first();
    await row.waitFor({ timeout: 15000 });
    await row.getByRole("button", { name: "批准", exact: true }).click();
    await reviewerPage.waitForFunction(
      (slug) => Array.from(document.querySelectorAll("tbody tr")).some((item) => item.textContent.includes(slug) && item.textContent.includes("approved")),
      showcaseState.slug,
      { timeout: 15000 },
    );
    const approvedRow = reviewerPage.locator("tbody tr", { hasText: showcaseState.slug }).first();
    await approvedRow.getByRole("button", { name: "发布", exact: true }).click();
    await reviewerPage.waitForFunction(
      (slug) => Array.from(document.querySelectorAll("tbody tr")).some((item) => item.textContent.includes(slug) && item.textContent.includes("published")),
      showcaseState.slug,
      { timeout: 15000 },
    );
    await reviewerPage.screenshot({ path: path.join(evidenceDir, "005r5a-showcase-admin.png"), fullPage: true });
    await reviewerContext.close();

    const works = await publicCheck(browser, `${site.urlBase}/works`);
    const queryMatch = await publicCheck(browser, `${site.urlBase}/works?q=${encodeURIComponent("校园节能")}`);
    const queryEmpty = await publicCheck(browser, `${site.urlBase}/works?q=${encodeURIComponent("不存在的合成作品")}`);
    const category = await publicCheck(browser, `${site.urlBase}/works?category=software`);
    const detail = await publicCheck(browser, `${site.urlBase}/works/${showcaseState.slug}`);
    const profile = await publicCheck(browser, `${site.urlBase}/u/r5a-fixture-learner`);
    const org = await publicCheck(browser, `${site.urlBase}/org/r5a-fixture-org/works`);
    const worksOk = works.status === 200 && works.text.includes(showcaseState.title) && works.text.includes("作品广场") && works.links.includes(`/works/${showcaseState.slug}`);
    const noNegatives = ![works, detail, profile, org].some((page) => /未成年人作品|缺成员同意|年龄未核验|他人贡献者/.test(page.text));
    const queryOk = queryMatch.status === 200 && queryMatch.text.includes(showcaseState.title) && queryEmpty.status === 200 && queryEmpty.text.includes("没有符合筛选的作品") && category.status === 200 && category.text.includes(showcaseState.title);
    const detailOk = detail.status === 200 && detail.title === showcaseState.title && detail.text.includes("导师教学评价（非正式测评）") && detail.text.includes("交易状态：仅展示") && detail.text.includes("R5A 合成学习者");
    const profileOk = profile.status === 200 && profile.title === "R5A 合成学习者" && profile.text.includes(showcaseState.title) && profile.text.includes("仅展示已获准公开的昵称与作品");
    const orgOk = org.status === 200 && org.title.includes("作品展厅") && org.text.includes(showcaseState.title);
    showcaseState.publishedVisible = worksOk && noNegatives && queryOk && detailOk && profileOk && orgOk;
    const detailEdited = detail.text.includes("编辑后");
    const ok = showcaseState.draftSubmitted && showcaseState.publishedVisible && detailEdited;
    record("R5A-A5-02-showcase-publish-public", ok, `works=${works.status}/${worksOk}; noNegativeLeaks=${noNegatives}; queryFilterEmpty=${queryOk}; detail=${detail.status}/${detailOk}; detailEdited=${detailEdited}; profile=${profile.status}/${profileOk}; org=${org.status}/${orgOk}`);
  });

  // R4-06A: growth overview shows work summary and links to the single Works Center; mobile layouts stay within viewport.
  await step("R4-06A-A5-05-growth-works-summary", async () => {
    const { context, page } = await openWorkspace(browser, "r5a_learner", "/workspace/growth");
    await page.locator("#growth-works-title").waitFor({ timeout: 20000 });
    await page.waitForFunction(
      (title) => {
        const section = document.querySelector('section[aria-labelledby="growth-works-title"]');
        return Boolean(section && section.textContent.includes("已发布 1") && section.textContent.includes(title));
      },
      showcaseState.title,
      { timeout: 20000 },
    );
    const worksSection = page.locator('section[aria-labelledby="growth-works-title"]');
    const worksText = await worksSection.innerText();
    const hasColumns = worksText.includes("精选作品") && worksText.includes("最近更新") && worksText.includes("待完善");
    const hasWorksCenterLink = await worksSection.locator('a[href="/workspace/works"]').count() > 0;
    const hasTabLink = await page.locator('nav.gr-tabs a[href="/workspace/works"]').count() > 0;
    const desktopOverflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
    await page.screenshot({ path: path.join(evidenceDir, "005r5a-growth-works-desktop.png"), fullPage: true });
    await page.goto("http://app.r5.portal.test:3010/workspace/works", { waitUntil: "domcontentloaded", timeout: 45000 });
    await page.locator(".wc-work-item", { hasText: showcaseState.title }).first().waitFor({ timeout: 20000 });
    const worksCenterText = await page.locator("body").innerText();
    const worksCenterOk = worksCenterText.includes("作品中心") && worksCenterText.includes("精选作品") && worksCenterText.includes("我的作品") && worksCenterText.includes(showcaseState.title);
    await context.close();

    const mobile = await openWorkspace(browser, "r5a_learner", "/workspace/growth", { width: 390, height: 844 });
    await mobile.page.locator("#growth-works-title").waitFor({ timeout: 20000 });
    await mobile.page.locator(".gr-works-grid").waitFor({ timeout: 20000 });
    const mobileGrowthOverflow = await mobile.page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
    await mobile.page.screenshot({ path: path.join(evidenceDir, "005r5a-growth-works-mobile.png"), fullPage: true });
    await mobile.page.goto("http://app.r5.portal.test:3010/workspace/works", { waitUntil: "domcontentloaded", timeout: 45000 });
    await mobile.page.locator(".wc-work-item", { hasText: showcaseState.title }).first().waitFor({ timeout: 20000 });
    const mobileWorksOverflow = await mobile.page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
    await mobile.page.screenshot({ path: path.join(evidenceDir, "005r5a-works-center-mobile.png"), fullPage: true });
    await mobile.context.close();
    const ok = hasColumns && hasWorksCenterLink && hasTabLink && desktopOverflow <= 1 && worksCenterOk && mobileGrowthOverflow <= 1 && mobileWorksOverflow <= 1;
    record("R4-06A-A5-05-growth-works-summary", ok, `overviewColumns=${hasColumns}; worksCenterLinks=${hasWorksCenterLink}/${hasTabLink}; desktopOverflow=${desktopOverflow}; worksCenter=${worksCenterOk}; mobileOverflow=${mobileGrowthOverflow}/${mobileWorksOverflow}`);
  });

  // A5-04: revoking the synthetic source grant hides listing, detail, profile, org and API; revocation is permanent.
  await step("R5A-A5-04-revocation-recheck", async () => {
    const site = sites.get("education");
    const sourceUrl = process.env.AI_PORTAL_R5A_SHOWCASE_URL || "http://127.0.0.1:8201";
    const token = process.env.AI_PORTAL_R5A_SHOWCASE_TOKEN || "";
    if (token) secrets.add(token);
    const revokeResponse = await fetch(`${sourceUrl}/_r5a/state`, {
      method: "POST",
      headers: { "Content-Type": "application/json", Authorization: `Bearer ${token}` },
      body: JSON.stringify({ adultGrantState: "revoked" }),
    });
    const revokedState = await revokeResponse.json();
    const works = await publicCheck(browser, `${site.urlBase}/works`);
    const detail = await publicCheck(browser, `${site.urlBase}/works/${showcaseState.slug}`);
    const profile = await publicCheck(browser, `${site.urlBase}/u/r5a-fixture-learner`);
    const org = await publicCheck(browser, `${site.urlBase}/org/r5a-fixture-org/works`);
    const apiWorks = await publicCheck(browser, `${site.urlBase}/api/public/works`);
    const apiProfile = await publicCheck(browser, `${site.urlBase}/api/public/profiles/r5a-fixture-learner`);
    const restoreAttempt = await fetch(`${sourceUrl}/_r5a/state`, {
      method: "POST",
      headers: { "Content-Type": "application/json", Authorization: `Bearer ${token}` },
      body: JSON.stringify({ adultGrantState: "granted" }),
    });
    const restoreState = await restoreAttempt.json();
    const worksHidden = works.status === 200 && !works.text.includes(showcaseState.title) && works.text.includes("尚无已发布作品") && !works.links.includes(`/works/${showcaseState.slug}`);
    const detailHidden = detail.status === 404 && !detail.text.includes(showcaseState.title);
    const profileHidden = profile.status === 404;
    const orgHidden = org.status === 200 && !org.text.includes(showcaseState.title) && org.text.includes("展厅暂无已发布作品");
    const apiHidden = apiWorks.status === 200 && !apiWorks.text.includes(showcaseState.title) && apiProfile.status === 404;
    const permanent = revokeResponse.ok && revokedState.adultGrantState === "revoked" && restoreAttempt.ok && restoreState.adultGrantState === "revoked";
    showcaseState.revokedHidden = worksHidden && detailHidden && profileHidden && orgHidden && apiHidden;
    const ok = showcaseState.publishedVisible && showcaseState.revokedHidden && permanent;
    record("R5A-A5-04-revocation-recheck", ok, `revoked=${revokedState.adultGrantState}; worksHidden=${worksHidden}; detail404=${detailHidden}(${detail.status}); profile404=${profileHidden}(${profile.status}); orgHidden=${orgHidden}; apiHidden=${apiHidden}; restoreRemainsRevoked=${permanent}`);
  });

  // R4-06A: revoked grant does not show cached work title in growth summary.
  await step("R4-06A-A5-06-revoked-growth-summary", async () => {
    const { context, page } = await openWorkspace(browser, "r5a_learner", "/workspace/growth");
    await page.locator("#growth-works-title").waitFor({ timeout: 20000 });
    await page.waitForFunction(
      () => {
        const section = document.querySelector('section[aria-labelledby="growth-works-title"]');
        return Boolean(section && section.textContent.includes("授权失效 1"));
      },
      null,
      { timeout: 20000 },
    );
    const sectionText = await page.locator('section[aria-labelledby="growth-works-title"]').innerText();
    const titleLeaked = sectionText.includes(showcaseState.title);
    const emptyRevokedNotice = sectionText.includes("源授权失效") || sectionText.includes("授权失效");
    const api = await browserFetch(page, "/api/me/growth/works");
    const apiTitleLeaked = api.body.includes(showcaseState.title);
    await context.close();
    const ok = api.status === 200 && emptyRevokedNotice && !titleLeaked && !apiTitleLeaked;
    record("R4-06A-A5-06-revoked-growth-summary", ok, `apiStatus=${api.status}; emptyNotice=${emptyRevokedNotice}; titleLeaked=${titleLeaked}; apiTitleLeaked=${apiTitleLeaked}`);
  });

  // A3-07: cross-scope and foreign-org access rejected in browser/API.
  await step("R5A-A3-07-scope-authz", async () => {
    const foreign = await openAdmin(browser, "r5a_foreign_editor", "/admin/content");
    const foreignHeading = (await foreign.page.locator("main h1").first().innerText()).trim();
    const foreignSites = await foreign.page.locator("form.admin-section select").first().locator("option").count();
    const api = await browserFetch(foreign.page, "/api/admin/content?siteId=education&type=course");
    await foreign.context.close();
    const second = await openAdmin(browser, "r5a_second_org_editor", "/admin/content");
    const secondHeading = (await second.page.locator("main h1").first().innerText()).trim();
    const secondSites = await second.page.locator("form.admin-section select").first().locator("option").count();
    const secondApi = await browserFetch(second.page, "/api/admin/content?siteId=education&type=course");
    await second.context.close();
    const ok = foreignSites === 0 && [403, 404].includes(api.status) && secondSites === 0 && [403, 404].includes(secondApi.status);
    record("R5A-A3-07-scope-authz", ok, `foreignHeading=${foreignHeading}; foreignSites=${foreignSites}; foreignApi=${api.status}; secondOrgHeading=${secondHeading}; secondOrgSites=${secondSites}; secondOrgApi=${secondApi.status}`);
  });
} catch (error) {
  record("fatal", false, error instanceof Error ? error.message.split("\n")[0] : String(error));
} finally {
  await browser.close();
}

if (!fs.existsSync(path.join(evidenceDir, "005r5a-route-results.json"))) {
  fs.writeFileSync(path.join(evidenceDir, "005r5a-route-results.json"), JSON.stringify(routeResults, null, 2));
}

const serialized = JSON.stringify({ results, routeResults: routeResults.map((item) => ({ ...item, errorCode: scrub(item.errorCode) })) }, null, 2);
const SENSITIVE = /(state=|nonce=|code=|code_verifier=|access_token=|id_token=|receiptToken|PortalDemo!23|R5aFixture!|BEGIN (RSA |EC |OPENSSH )?PRIVATE KEY|content-preview\/[A-Za-z0-9_.~-]{16,})/i;
if (SENSITIVE.test(serialized)) {
  results.push({ id: "evidence-scan", status: "FAIL", detail: "sensitive material found in evidence" });
}
fs.writeFileSync(path.join(evidenceDir, "005r5a-e2e-results.json"), JSON.stringify(results, null, 2));
const allPass =
  results.every((item) => item.status === "PASS_FIXTURE") &&
  results.length >= 10 &&
  routeResults.length === 128 &&
  routeResults.every((item) => item.status === "PASS_FIXTURE");
process.exit(allPass ? 0 : 1);
