import { createRequire } from "node:module";
import { spawnSync } from "node:child_process";
import dns from "node:dns";
import fs from "node:fs";
import https from "node:https";
import path from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const originalLookup = dns.lookup.bind(dns);
dns.lookup = (hostname, options, callback) => {
  if (typeof options === "function") {
    callback = options;
    options = {};
  }
  if (typeof hostname === "string" && hostname.endsWith(".portal.test")) {
    return originalLookup("127.0.0.1", options, callback);
  }
  return originalLookup(hostname, options, callback);
};

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..", "..");
const require = createRequire(pathToFileURL(path.join(root, "frontend", "package.json")));
const playwrightModule = await import(pathToFileURL(require.resolve("playwright")).href);
const chromium = playwrightModule.chromium || playwrightModule.default?.chromium;
if (!chromium) {
  console.error("playwright chromium export missing");
  process.exit(1);
}

const evidenceDir = path.join(root, "evidence");
fs.mkdirSync(evidenceDir, { recursive: true });
const results = [];
const tlsPort = process.env.AI_PORTAL_TLS_PORT || "443";
const originPort = tlsPort === "443" ? "" : `:${tlsPort}`;
const origin = (host) => `https://${host}${originPort}`;

function redact(value) {
  return String(value || "")
    .replace(/([?&](state|nonce|code|code_verifier|access_token|id_token)=)[^&\s]+/gi, "$1[redacted]")
    .replace(/PortalDemo!23/g, "[redacted]");
}

const navLog = [];

function record(id, status, detail) {
  results.push({ id, status, detail: redact(detail) });
  console.log(`${id} ${status} ${redact(detail)}`);
}

function logNav(scenario, event, extra = {}) {
  navLog.push({
    at: new Date().toISOString(),
    scenario,
    event,
    url: redact(extra.url || ""),
    error: redact(extra.error || ""),
    status: extra.status ?? null,
  });
}

function attachNav(page, scenario) {
  page.on("framenavigated", (frame) => {
    if (frame === page.mainFrame()) logNav(scenario, "main-frame", { url: frame.url() });
  });
  page.on("pageerror", (error) => logNav(scenario, "pageerror", { error: String(error), url: page.url() }));
  page.on("crash", () => logNav(scenario, "crash", { url: page.url() }));
}

function postWithOrigin(hostname, cookieHeader, csrf, originHeader) {
  const ca = process.env.AI_PORTAL_TLS_CA_FILE;
  const port = Number(process.env.AI_PORTAL_TLS_PORT || "443");
  return new Promise((resolve, reject) => {
    const req = https.request(
      {
        hostname,
        port,
        path: "/auth/logout",
        method: "POST",
        ca: ca ? fs.readFileSync(ca) : undefined,
        lookup: (_host, options, cb) => {
          if (options && options.all) cb(null, [{ address: "127.0.0.1", family: 4 }]);
          else cb(null, "127.0.0.1", 4);
        },
        headers: {
          Cookie: cookieHeader,
          Origin: originHeader,
          "X-CSRF-Token": csrf,
          "Content-Type": "application/x-www-form-urlencoded",
          "Content-Length": "0",
        },
      },
      (res) => {
        res.resume();
        resolve(res.statusCode || 0);
      },
    );
    req.on("error", reject);
    req.end();
  });
}

function cookieMeta(cookies) {
  return cookies.map((item) => ({
    name: item.name,
    domain: item.domain,
    path: item.path,
    httpOnly: item.httpOnly,
    secure: item.secure,
    sameSite: item.sameSite,
  }));
}

async function login(page, username) {
  await page.waitForSelector("#username", { timeout: 20000 });
  await page.fill("#username", username);
  await page.fill("#password", "PortalDemo!23");
  await page.click("button[type=submit]");
}

function mutateIdentity({ status, entitlements } = {}) {
  const python = process.env.AI_PORTAL_PYTHON || "python";
  const db = path.join(process.env.AI_PORTAL_IDENTITY_DATA || "", "identity.sqlite");
  const args = [path.join(root, "scripts", "e2e_tls", "mutate_identity.py"), "--db", db, "--subject", "user-alice"];
  if (status) args.push("--status", status);
  if (entitlements) args.push("--entitlements", entitlements);
  const result = spawnSync(python, args, { encoding: "utf-8" });
  if (result.status !== 0) {
    throw new Error(`identity mutate failed: ${result.stderr || result.stdout}`);
  }
  return JSON.parse(result.stdout);
}

function redirectHostname(location) {
  try {
    return new URL(location, "https://auth.portal.test").hostname;
  } catch {
    return "";
  }
}

function httpsGet(hostname, requestPath) {
  const ca = process.env.AI_PORTAL_TLS_CA_FILE;
  const port = Number(process.env.AI_PORTAL_TLS_PORT || "443");
  return new Promise((resolve, reject) => {
    const req = https.request(
      {
        hostname,
        port,
        path: requestPath,
        method: "GET",
        ca: ca ? fs.readFileSync(ca) : undefined,
        lookup: (_host, options, cb) => {
          if (options && options.all) cb(null, [{ address: "127.0.0.1", family: 4 }]);
          else cb(null, "127.0.0.1", 4);
        },
      },
      (res) => {
        const chunks = [];
        res.on("data", (chunk) => chunks.push(chunk));
        res.on("end", () => {
          resolve({
            status: res.statusCode || 0,
            location: String(res.headers.location || ""),
            body: Buffer.concat(chunks).toString("utf-8"),
          });
        });
      },
    );
    req.on("error", reject);
    req.end();
  });
}

async function waitReject(page, timeoutMs = 70000) {
  const started = Date.now();
  let lastAccept = null;
  let firstReject = null;
  while (Date.now() - started <= timeoutMs) {
    const status = await page.evaluate(async () => (await fetch("/api/me")).status);
    const elapsed = Date.now() - started;
    if (status === 200) lastAccept = elapsed;
    if (status === 401 || status === 403) {
      firstReject = elapsed;
      break;
    }
    await page.waitForTimeout(250);
  }
  return { lastAcceptMs: lastAccept, firstRejectMs: firstReject };
}

const launchArgs = [
  "--host-resolver-rules=MAP *.portal.test 127.0.0.1",
  "--proxy-server=direct://",
  "--proxy-bypass-list=*",
];
if (process.argv.includes("--probe-untrusted")) {
  const bare = await chromium.launch({ ignoreHTTPSErrors: false, args: launchArgs });
  let rejected = false;
  try {
    const page = await bare.newPage();
    await page.goto(`${origin("www.portal.test")}/`, { waitUntil: "domcontentloaded", timeout: 10000 });
  } catch (error) {
    rejected = /ERR_CERT_AUTHORITY_INVALID/.test(String(error));
  } finally {
    await bare.close();
  }
  console.log(rejected ? "untrusted browser certificate rejected" : "untrusted browser certificate probe failed");
  process.exit(rejected ? 0 : 1);
}
if (process.env.AI_PORTAL_TLS_SPKI) {
  launchArgs.push(`--ignore-certificate-errors-spki-list=${process.env.AI_PORTAL_TLS_SPKI}`);
}

const browser = await chromium.launch({
  ignoreHTTPSErrors: false,
  args: launchArgs,
});

try {
  const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
  const page = await context.newPage();
  attachNav(page, "tls-main");
  if (process.env.AI_PORTAL_TLS_NEGATIVE_VERIFIED !== "1") {
    throw new Error("untrusted browser probe not completed by TLS runner");
  }
  record("tls-untrusted-browser-rejected", "PASS", "pre-trust browser rejected certificate with ERR_CERT_AUTHORITY_INVALID");

  const www = await page.goto(`${origin("www.portal.test")}/`, { waitUntil: "networkidle" });
  const wwwTitle = await page.locator("h1").first().textContent();
  const canonical = await page.locator('link[rel="canonical"]').getAttribute("href");
  const robots = await page.evaluate(async () => (await fetch("/robots.txt")).text());
  record(
    "tls-public-https",
    www && www.ok() && wwwTitle && String(canonical || "").startsWith("https://www.portal.test") && !String(page.url()).includes(":3010") && robots.includes("Sitemap:")
      ? "PASS"
      : "FAIL",
    `status=${www ? www.status() : 0}; title=${wwwTitle}; canonical=${canonical}; url=${page.url()}; robotsHasSitemap=${robots.includes("Sitemap:")}`,
  );

  const guest = await browser.newContext();
  const guestPage = await guest.newPage();
  await guestPage.goto(`${origin("app.portal.test")}/workspace`, { waitUntil: "networkidle" });
  const guestOnLogin = guestPage.url().includes("auth.portal.test") || (await guestPage.locator("#username").count()) > 0;
  await guest.close();

  await page.goto(`${origin("app.portal.test")}/workspace`, { waitUntil: "networkidle" });
  if (await page.locator("#username").count()) await login(page, "alice");
  await page.waitForURL((url) => url.hostname === "app.portal.test" && url.pathname === "/workspace", { timeout: 20000 });
  const workspaceBody = await page.locator("body").innerText();
  const workspaceCookies = cookieMeta(await context.cookies(`${origin("app.portal.test")}/`));
  const workspaceCookie = workspaceCookies.find((item) => item.name === "portal_workspace_session");

  const learnerAdmin = await browser.newContext();
  const learnerAdminPage = await learnerAdmin.newPage();
  await learnerAdminPage.goto(`${origin("admin.portal.test")}/admin`, { waitUntil: "networkidle" });
  if (await learnerAdminPage.locator("#username").count()) await login(learnerAdminPage, "alice");
  await learnerAdminPage.getByText("无权").waitFor({ timeout: 20000 });
  const learnerDenied = (await learnerAdminPage.locator("body").innerText()).includes("无权");
  await learnerAdmin.close();

  const adminContext = await browser.newContext();
  const adminPage = await adminContext.newPage();
  await adminPage.goto(`${origin("admin.portal.test")}/admin`, { waitUntil: "networkidle" });
  if (await adminPage.locator("#username").count()) await login(adminPage, "editor");
  await adminPage.waitForURL((url) => url.hostname === "admin.portal.test" && url.pathname === "/admin", { timeout: 20000 });
  const adminCookies = cookieMeta(await adminContext.cookies(`${origin("admin.portal.test")}/`));
  const adminCookie = adminCookies.find((item) => item.name === "portal_admin_session");

  const rp = await context.newPage();
  await rp.goto(`${origin("course.portal.test")}/login`, { waitUntil: "domcontentloaded" });
  if (await rp.locator("#username").count()) await login(rp, "alice");
  await rp.waitForURL(`${origin("course.portal.test")}/`, { timeout: 20000 });
  const courseBody = await rp.locator("body").innerText();
  await rp.goto(`${origin("tutor.portal.test")}/`, { waitUntil: "domcontentloaded" });
  if ((await rp.locator("body").innerText()).includes("未登录")) {
    await rp.goto(`${origin("tutor.portal.test")}/login`, { waitUntil: "domcontentloaded" });
    if (await rp.locator("#username").count()) await login(rp, "alice");
  }
  await rp.waitForURL(`${origin("tutor.portal.test")}/`, { timeout: 20000 });
  const tutorBody = await rp.locator("body").innerText();
  const courseCookies = cookieMeta(await context.cookies(`${origin("course.portal.test")}/`));
  const tutorCookies = cookieMeta(await context.cookies(`${origin("tutor.portal.test")}/`));

  record(
    "tls-login-surfaces",
    guestOnLogin && workspaceCookie && workspaceCookie.httpOnly && workspaceCookie.secure && adminCookie && adminCookie.httpOnly && adminCookie.secure && learnerDenied && courseBody.includes("user-alice") && tutorBody.includes("user-alice") && courseCookies.every((item) => item.secure && item.httpOnly) && !String(page.url()).includes(":3010")
      ? "PASS"
      : "FAIL",
    `guestLogin=${guestOnLogin}; workspaceCookie=${JSON.stringify(workspaceCookie || {})}; adminCookie=${JSON.stringify(adminCookie || {})}; learnerDenied=${learnerDenied}; course=${courseBody.includes("user-alice")}; tutor=${tutorBody.includes("user-alice")}`,
  );
  fs.writeFileSync(
    path.join(evidenceDir, "003b-tls-cookies.json"),
    JSON.stringify({ workspaceCookies, adminCookies, courseCookies, tutorCookies }, null, 2),
  );

  logNav("tls-negative-origin-host", "scenario-start", { url: page.url() });
  await page.goto(`${origin("www.portal.test")}/`, { waitUntil: "networkidle" });
  const negatives = await page.evaluate(async () => {
    const forgedHost = await fetch("/api/me", { headers: { "X-Forwarded-Host": "edu.portal.test" } });
    const forgedProto = await fetch("/api/public/site", { headers: { "X-Forwarded-Proto": "http" } });
    return { forgedHost: forgedHost.status, forgedProto: forgedProto.status, siteOk: forgedProto.ok };
  });
  const uncovered = await browser.newContext({ ignoreHTTPSErrors: false });
  const uncoveredPage = await uncovered.newPage();
  attachNav(uncoveredPage, "tls-unknown-uncovered-cert");
  let uncoveredRejected = false;
  let uncoveredError = "";
  try {
    await uncoveredPage.goto(`${origin("unknown.portal.test")}/`, { waitUntil: "domcontentloaded", timeout: 10000 });
  } catch (error) {
    uncoveredError = String(error);
    uncoveredRejected = /ERR_CERT|ERR_SSL|COMMON_NAME|AUTHORITY_INVALID|CERT_/.test(uncoveredError);
    logNav("tls-unknown-uncovered-cert", "navigation-error", { url: origin("unknown.portal.test"), error: uncoveredError });
  }
  await uncovered.close();
  const covered = await browser.newContext({ ignoreHTTPSErrors: false });
  const coveredPage = await covered.newPage();
  attachNav(coveredPage, "tls-unknown-covered-cert");
  let coveredStatus = 0;
  try {
    const coveredResponse = await coveredPage.goto(`${origin("nosite.portal.test")}/`, { waitUntil: "domcontentloaded", timeout: 15000 });
    coveredStatus = coveredResponse ? coveredResponse.status() : 0;
    logNav("tls-unknown-covered-cert", "navigation", { url: coveredPage.url(), status: coveredStatus });
  } catch (error) {
    logNav("tls-unknown-covered-cert", "navigation-error", { url: origin("nosite.portal.test"), error: String(error) });
    coveredStatus = 0;
  }
  await covered.close();
  const strictUnknown = await httpsGet("nosite.portal.test", "/").then((result) => result.status).catch((error) => {
    logNav("tls-unknown-covered-cert", "https-get-error", { error: String(error) });
    return 0;
  });
  await page.goto(`${origin("www.portal.test")}/`, { waitUntil: "networkidle" });
  const protoCanonical = await page.locator('link[rel="canonical"]').getAttribute("href");
  logNav("tls-negative-origin-host", "scenario-end", { url: page.url() });
  const csrfPayload = await adminPage.evaluate(async () => {
    const csrf = await fetch("/api/csrf");
    return csrf.ok ? await csrf.json() : {};
  });
  const adminCookieHeader = (await adminContext.cookies(`${origin("admin.portal.test")}/`))
    .map((item) => `${item.name}=${item.value}`)
    .join("; ");
  const originReject = await postWithOrigin(
    "admin.portal.test",
    adminCookieHeader,
    csrfPayload.csrfToken || "",
    "https://admin.portal.test:3010",
  );
  const badRedirect = await httpsGet(
    "auth.portal.test",
    "/oauth/authorize?response_type=code&client_id=portal-bff&redirect_uri=https://evil.example/callback&scope=openid%20profile&state=s&nonce=n&code_challenge=aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa&code_challenge_method=S256",
  );
  record(
    "tls-negative-origin-host",
    negatives.forgedHost !== 200 && uncoveredRejected && coveredStatus === 404 && strictUnknown === 404 && originReject === 403 && String(protoCanonical || "").startsWith("https://www.portal.test") && redirectHostname(badRedirect.location) !== "evil.example" && (badRedirect.status >= 400 || String(badRedirect.location).includes("/login"))
      ? "PASS"
      : "FAIL",
    `forgedHost=${negatives.forgedHost}; forgedProto=${negatives.forgedProto}; protoCanonical=${protoCanonical}; uncoveredRejected=${uncoveredRejected}; coveredStatus=${coveredStatus}; strictUnknown=${strictUnknown}; crossPortOrigin=${originReject}; badRedirect=${badRedirect.status}; badRedirectHost=${redirectHostname(badRedirect.location) || "none"}`,
  );

  const edu = await page.goto(`${origin("edu.portal.test")}/`, { waitUntil: "networkidle" });
  const eduCanonical = await page.locator('link[rel="canonical"]').getAttribute("href");
  record(
    "tls-edu-canonical",
    edu && edu.ok() && String(eduCanonical || "").startsWith("https://edu.portal.test") ? "PASS" : "FAIL",
    `status=${edu ? edu.status() : 0}; canonical=${eduCanonical}`,
  );

  const previewHref = "/admin/preview?siteId=corporate&locale=zh-CN&route=%2F";
  const previewPage = await adminContext.newPage();
  const previewResponse = await previewPage.goto(`${origin("admin.portal.test")}${previewHref}`, { waitUntil: "networkidle" });
  const previewHeaders = previewResponse ? previewResponse.headers() : {};
  const previewText = await previewPage.locator("body").innerText();
  const anonPreview = await browser.newContext();
  const anonPreviewPage = await anonPreview.newPage();
  const anonPreviewResponse = await anonPreviewPage.goto(`${origin("admin.portal.test")}${previewHref}`, { waitUntil: "networkidle" });
  const anonPreviewUrl = anonPreviewPage.url();
  const anonPreviewText = await anonPreviewPage.locator("body").innerText();
  record(
    "tls-preview-private",
    previewText.includes("鉴权预览") && String(previewHeaders["cache-control"] || "").includes("no-store") && String(previewHeaders["x-robots-tag"] || "").includes("noindex") && (anonPreviewUrl.includes("/login") || anonPreviewUrl.includes("auth.portal.test") || anonPreviewText.includes("无法预览") || (anonPreviewResponse && anonPreviewResponse.status() >= 400))
      ? "PASS"
      : "FAIL",
    `previewCache=${previewHeaders["cache-control"] || ""}; previewRobots=${previewHeaders["x-robots-tag"] || ""}; anon=${anonPreviewUrl.split("?")[0]}`,
  );
  await anonPreview.close();

  const reloginA = await browser.newContext();
  const reloginB = await browser.newContext();
  const reloginPageA = await reloginA.newPage();
  const reloginPageB = await reloginB.newPage();
  await reloginPageA.goto(`${origin("app.portal.test")}/workspace`, { waitUntil: "networkidle" });
  if (await reloginPageA.locator("#username").count()) await login(reloginPageA, "alice");
  await reloginPageA.waitForURL((url) => url.hostname === "app.portal.test" && url.pathname === "/workspace", { timeout: 20000 });
  await reloginPageB.goto(`${origin("app.portal.test")}/workspace`, { waitUntil: "networkidle" });
  if (await reloginPageB.locator("#username").count()) await login(reloginPageB, "alice");
  await reloginPageB.waitForURL((url) => url.hostname === "app.portal.test" && url.pathname === "/workspace", { timeout: 20000 });
  const oldCookies = await reloginB.cookies(`${origin("app.portal.test")}/`);
  const [oldLogout] = await Promise.all([
    reloginPageA.waitForResponse((response) => response.url().includes("/auth/logout") && response.request().method() === "POST", { timeout: 15000 }),
    reloginPageA.getByRole("button", { name: "退出" }).click(),
  ]);
  const oldSidWait = await waitReject(reloginPageB);
  await reloginPageB.goto(`${origin("app.portal.test")}/workspace`, { waitUntil: "domcontentloaded" });
  if (await reloginPageB.locator("#username").count()) await login(reloginPageB, "alice");
  await reloginPageB.waitForURL((url) => url.hostname === "app.portal.test" && url.pathname === "/workspace", { timeout: 20000 });
  const staleContext = await browser.newContext();
  await staleContext.addCookies(oldCookies);
  const stalePage = await staleContext.newPage();
  await stalePage.goto(`${origin("app.portal.test")}/api/me`, { waitUntil: "domcontentloaded" });
  const staleApi = await stalePage.locator("body").innerText();
  await stalePage.goto(`${origin("app.portal.test")}/workspace`, { waitUntil: "domcontentloaded" });
  const stalePageBody = await stalePage.locator("body").innerText();
  record(
    "tls-old-sid-relogin",
    [302, 303].includes(oldLogout.status()) && oldSidWait.firstRejectMs != null && oldSidWait.firstRejectMs <= 60000 && !staleApi.includes("user-alice") && (stalePageBody.includes("登录") || (await stalePage.locator("#username").count()) > 0)
      ? "PASS"
      : "FAIL",
    `logoutStatus=${oldLogout.status()}; firstRejectMs=${oldSidWait.firstRejectMs}; staleApiHasAlice=${staleApi.includes("user-alice")}`,
  );
  await reloginA.close();
  await reloginB.close();
  await staleContext.close();

  const freezeCtx = await browser.newContext();
  const freezePage = await freezeCtx.newPage();
  await freezePage.goto(`${origin("app.portal.test")}/workspace`, { waitUntil: "networkidle" });
  if (await freezePage.locator("#username").count()) await login(freezePage, "alice");
  await freezePage.waitForURL((url) => url.hostname === "app.portal.test" && url.pathname === "/workspace", { timeout: 20000 });
  await freezePage.evaluate(async () => (await fetch("/api/me")).status);
  mutateIdentity({ status: "frozen" });
  let freezeWait = { lastAcceptMs: null, firstRejectMs: null };
  try {
    freezeWait = await waitReject(freezePage);
  } finally {
    mutateIdentity({ status: "active" });
  }
  record(
    "tls-freeze-revoke",
    freezeWait.firstRejectMs != null && freezeWait.firstRejectMs <= 60000 ? "PASS" : "FAIL",
    `lastAcceptMs=${freezeWait.lastAcceptMs}; firstRejectMs=${freezeWait.firstRejectMs}`,
  );
  await freezeCtx.close();

  const entitleCtx = await browser.newContext();
  const entitlePage = await entitleCtx.newPage();
  await entitlePage.goto(`${origin("app.portal.test")}/workspace`, { waitUntil: "networkidle" });
  if (await entitlePage.locator("#username").count()) await login(entitlePage, "alice");
  await entitlePage.waitForURL((url) => url.hostname === "app.portal.test" && url.pathname === "/workspace", { timeout: 20000 });
  const appsBefore = await entitlePage.evaluate(async () => {
    const response = await fetch("/api/apps");
    return { status: response.status, body: await response.text() };
  });
  const aicourseAllowed = (body) => {
    try {
      const parsed = JSON.parse(body);
      const discovery = Array.isArray(parsed.discovery) ? parsed.discovery : [];
      const discovered = discovery.find((item) => item.productId === "aicourse");
      if (discovered) return discovered.appStatus === "allowed" && Boolean(discovered.launchUrl);
      const apps = Array.isArray(parsed.apps) ? parsed.apps : [];
      return apps.some((item) => item.productId === "aicourse" && item.launchable && Boolean(item.launchUrl));
    } catch {
      return false;
    }
  };
  const originalEntitlements = mutateIdentity({ status: "active" }).entitlements;
  mutateIdentity({ entitlements: "[]" });
  const entitleStarted = Date.now();
  let entitleReject = null;
  let entitleLastAccept = null;
  try {
    while (Date.now() - entitleStarted <= 70000) {
      const appsNow = await entitlePage.evaluate(async () => {
        const response = await fetch("/api/apps");
        return { status: response.status, body: await response.text() };
      });
      const elapsed = Date.now() - entitleStarted;
      const stillEntitled = appsNow.status === 200 && aicourseAllowed(appsNow.body);
      if (stillEntitled) entitleLastAccept = elapsed;
      if (appsNow.status === 401 || appsNow.status === 403 || (appsNow.status === 200 && !stillEntitled)) {
        entitleReject = elapsed;
        break;
      }
      await entitlePage.waitForTimeout(250);
    }
  } finally {
    mutateIdentity({ entitlements: JSON.stringify(originalEntitlements) });
  }
  record(
    "tls-entitlement-revoke",
    appsBefore.status === 200 && aicourseAllowed(appsBefore.body) && entitleReject != null && entitleReject <= 60000 ? "PASS" : "FAIL",
    `before=${appsBefore.status}; allowedBefore=${aicourseAllowed(appsBefore.body)}; lastAcceptMs=${entitleLastAccept}; firstRejectMs=${entitleReject}`,
  );
  await entitleCtx.close();

  const repeats = [];
  for (let i = 0; i < 10; i += 1) {
    const ctx = await browser.newContext();
    const p = await ctx.newPage();
    await p.goto(`${origin("app.portal.test")}/workspace`, { waitUntil: "networkidle" });
    if (await p.locator("#username").count()) await login(p, "alice");
    await p.waitForURL((url) => url.hostname === "app.portal.test" && url.pathname === "/workspace", { timeout: 20000 });
    await p.evaluate(async () => (await fetch("/api/me")).status);
    const phaseMs = i * 4000;
    await p.waitForTimeout(phaseMs);
    const other = await browser.newContext();
    const otherPage = await other.newPage();
    await otherPage.goto(`${origin("app.portal.test")}/workspace`, { waitUntil: "networkidle" });
    if (await otherPage.locator("#username").count()) await login(otherPage, "alice");
    await otherPage.waitForURL((url) => url.hostname === "app.portal.test" && url.pathname === "/workspace", { timeout: 20000 });
    const [logoutResponse] = await Promise.all([
      otherPage.waitForResponse((response) => response.url().includes("/auth/logout") && response.request().method() === "POST", { timeout: 15000 }),
      otherPage.getByRole("button", { name: "退出" }).click(),
    ]);
    const waited = await waitReject(p);
    repeats.push({
      i,
      phaseMs,
      logoutStatus: logoutResponse.status(),
      lastAcceptMs: waited.lastAcceptMs,
      firstRejectMs: waited.firstRejectMs,
    });
    await ctx.close();
    await other.close();
  }
  const maxima = repeats.map((item) => item.firstRejectMs).filter((item) => item != null);
  const maxReject = maxima.length ? Math.max(...maxima) : null;
  const allRejected = repeats.every((item) => item.firstRejectMs != null && [302, 303].includes(item.logoutStatus));
  fs.writeFileSync(path.join(evidenceDir, "003b-tls-revoke.json"), JSON.stringify({
    repeats,
    freeze: freezeWait,
    entitlement: { lastAcceptMs: entitleLastAccept, firstRejectMs: entitleReject },
    oldSid: oldSidWait,
    maxRejectMs: maxReject,
    targetMs: 60000,
    ownerSlaApproved: false,
    directoryCacheTtlSeconds: 45,
  }, null, 2));
  record(
    "tls-revoke-timing",
    allRejected && maxReject !== null && maxReject <= 60000 ? "PASS" : "FAIL",
    `allRejected=${allRejected}; maxRejectMs=${maxReject}; samples=${repeats.map((item) => item.firstRejectMs).join(",")}; ownerSlaApproved=false`,
  );
  await adminContext.close();
  await context.close();
} catch (error) {
  record("tls-e2e", "FAIL", String(error));
} finally {
  await browser.close();
  fs.writeFileSync(path.join(evidenceDir, "003b-tls-results.json"), JSON.stringify(results, null, 2));
  fs.writeFileSync(path.join(evidenceDir, "003b-tls-nav.json"), JSON.stringify(navLog, null, 2));
}

if (!results.length || results.some((item) => item.status !== "PASS")) {
  process.exit(1);
}
