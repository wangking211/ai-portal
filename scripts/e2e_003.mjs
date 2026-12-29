import { createRequire } from "node:module";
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

const results = [];
const rpTtlMs = Number(process.env.AI_PORTAL_RP_STATE_TTL || "12") * 1000;

function redact(value) {
  return String(value || "")
    .replace(/([?&](state|nonce|code|code_verifier|access_token|id_token)=)[^&\s]+/gi, "$1[redacted]")
    .replace(/撤回凭证：\S+/g, "撤回凭证：[redacted]")
    .replace(/receiptToken["']?\s*[:=]\s*["']?[^"',}\s]+/gi, "receiptToken:[redacted]");
}

function safeUrl(url) {
  try {
    const parsed = new URL(url);
    return `${parsed.origin}${parsed.pathname}`;
  } catch {
    return String(url || "").split("?")[0];
  }
}

function record(id, status, detail) {
  results.push({ id, status, detail: redact(detail) });
  console.log(`${id} ${status} ${redact(detail)}`);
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

if (process.argv.includes("--self-check-fail")) {
  record("self-check-fail", "FAIL", "intentional non-zero gate");
  fs.writeFileSync(path.join(evidenceDir, "003-e2e-self-check.json"), JSON.stringify(results, null, 2));
  process.exit(1);
}

async function waitTitleValue(page, expected, timeoutMs = 15000) {
  const input = page.getByLabel("标题", { exact: true }).first();
  await input.waitFor({ timeout: timeoutMs });
  const deadline = Date.now() + timeoutMs;
  while (Date.now() < deadline) {
    if ((await input.inputValue()) === expected) return input;
    await new Promise((resolve) => setTimeout(resolve, 100));
  }
  throw new Error(`title not loaded: expected ${expected}, got ${await input.inputValue()}`);
}

async function login(page, username) {
  await page.waitForSelector("#username", { timeout: 15000 });
  await page.fill("#username", username);
  await page.fill("#password", "PortalDemo!23");
  await page.click("button[type=submit]");
}

const browserArgs = [
  "--host-resolver-rules=MAP *.portal.test 127.0.0.1",
  "--proxy-server=direct://",
  "--proxy-bypass-list=*",
];
let browser;
try {
  browser = await chromium.launch({ args: browserArgs });
} catch {
  browser = await chromium.launch({ channel: "msedge", args: browserArgs });
}

try {
  const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
  const page = await context.newPage();

  await page.goto("http://www.portal.test:3010/", { waitUntil: "networkidle" });
  const corpTitle = await page.locator("h1").first().textContent();
  const corpNav = await page.locator("nav").first().innerText();
  const corpBody = await page.locator("body").innerText();
  await page.screenshot({ path: path.join(evidenceDir, "003-www-desktop.png"), fullPage: true });
  const corpScroll = await page.evaluate(() => document.documentElement.scrollWidth);

  await page.goto("http://edu.portal.test:3010/", { waitUntil: "networkidle" });
  const eduTitle = await page.locator("h1").first().textContent();
  await page.screenshot({ path: path.join(evidenceDir, "003-edu-desktop.png"), fullPage: true });
  const eduHomeBody = await page.locator("body").innerText();
  await page.goto("http://edu.portal.test:3010/college", { waitUntil: "networkidle" });
  const collegeBody = await page.locator("body").innerText();

  const mobile = await browser.newContext({ viewport: { width: 390, height: 844 } });
  const mobilePage = await mobile.newPage();
  await mobilePage.goto("http://www.portal.test:3010/", { waitUntil: "networkidle" });
  const mobileScroll = await mobilePage.evaluate(() => document.documentElement.scrollWidth);
  await mobilePage.screenshot({ path: path.join(evidenceDir, "003-www-mobile.png"), fullPage: true });
  await mobilePage.goto("http://edu.portal.test:3010/courses", { waitUntil: "networkidle" });
  const mobileEduScroll = await mobilePage.evaluate(() => document.documentElement.scrollWidth);
  await mobilePage.screenshot({ path: path.join(evidenceDir, "003-edu-mobile-courses.png"), fullPage: true });
  await mobile.close();

  record(
    "dual-site",
    corpTitle && eduTitle && corpTitle !== eduTitle && corpScroll <= 1440 && mobileScroll <= 390 && mobileEduScroll <= 390 && eduHomeBody.includes("大中专") && collegeBody.includes("职业高校") && corpNav && corpBody.includes("提交咨询") && eduHomeBody.includes("申请试听或合作")
      ? "PASS"
      : "FAIL",
    `corp=${corpTitle}; edu=${eduTitle}; homeHasDazhongzhuan=${eduHomeBody.includes("大中专")}; college=${collegeBody.includes("职业高校")}; corpCta=${corpBody.includes("提交咨询")}; eduCta=${eduHomeBody.includes("申请试听或合作")}; desktopScroll=${corpScroll}; mobileScroll=${mobileScroll}; mobileEduScroll=${mobileEduScroll}; build=${process.env.AI_PORTAL_BUILD_ID || ""}; browser=${browser.version()}`,
  );

  const widths = [320, 360, 390, 430, 768, 1024, 1440];
  const overflow = [];
  for (const width of widths) {
    const ctx = await browser.newContext({ viewport: { width, height: 900 } });
    const view = await ctx.newPage();
    for (const url of ["http://www.portal.test:3010/", "http://edu.portal.test:3010/", "http://edu.portal.test:3010/college", "http://edu.portal.test:3010/courses"]) {
      await view.goto(url, { waitUntil: "networkidle" });
      const scrollWidth = await view.evaluate(() => document.documentElement.scrollWidth);
      overflow.push({ width, url, scrollWidth, ok: scrollWidth <= width });
    }
    await ctx.close();
  }
  const drawerCtx = await browser.newContext({ viewport: { width: 390, height: 844 } });
  const drawerPage = await drawerCtx.newPage();
  await drawerPage.goto("http://www.portal.test:3010/", { waitUntil: "networkidle" });
  const menuButton = drawerPage.getByRole("button", { name: "打开菜单" });
  await menuButton.click();
  const expanded = await drawerPage.getByRole("button", { name: "关闭菜单" }).getAttribute("aria-expanded");
  const bottomCount = await drawerPage.locator(".site-bottom-nav a").count();
  await drawerPage.keyboard.press("Escape");
  const collapsed = await drawerPage.getByRole("button", { name: "打开菜单" }).getAttribute("aria-expanded");
  const eduHome = await drawerPage.goto("http://edu.portal.test:3010/", { waitUntil: "networkidle" });
  const eduDirectory = await drawerPage.locator("body").innerText();
  await drawerCtx.close();
  record(
    "mobile-overflow-drawer",
    overflow.every((item) => item.ok) && expanded === "true" && collapsed === "false" && bottomCount === 4 && eduHome && eduHome.ok() && eduDirectory.includes("专业人才学院")
      ? "PASS"
      : "FAIL",
    `overflowFail=${overflow.filter((item) => !item.ok).map((item) => `${item.width}:${item.scrollWidth}`).join(",") || "none"}; expanded=${expanded}; collapsed=${collapsed}; bottom=${bottomCount}; eduDirectory=${eduDirectory.includes("专业人才学院")}`,
  );

  const rp = await context.newPage();
  await rp.goto("http://course.portal.test:8201/login", { waitUntil: "domcontentloaded" });
  await login(rp, "alice");
  await rp.waitForURL("http://course.portal.test:8201/");
  const courseBody = await rp.locator("body").innerText();
  const courseCookies = cookieMeta(await context.cookies("http://course.portal.test:8201/"));

  await rp.goto("http://tutor.portal.test:8202/", { waitUntil: "domcontentloaded" });
  const tutorBefore = await rp.locator("body").innerText();
  if (tutorBefore.includes("未登录")) {
    await rp.goto("http://tutor.portal.test:8202/login", { waitUntil: "domcontentloaded" });
  }
  const sawPassword = await rp.locator("#password").count();
  await rp.waitForURL("http://tutor.portal.test:8202/", { timeout: 15000 });
  const tutorBody = await rp.locator("body").innerText();
  const tutorCookies = cookieMeta(await context.cookies("http://tutor.portal.test:8202/"));
  await rp.goto("http://course.portal.test:8201/api/me", { waitUntil: "domcontentloaded" });
  const courseJson = JSON.parse(await rp.locator("body").innerText());
  await rp.goto("http://tutor.portal.test:8202/api/me", { waitUntil: "domcontentloaded" });
  const tutorJson = JSON.parse(await rp.locator("body").innerText());

  record(
    "cross-origin-sso",
    courseBody.includes("user-alice") && tutorBody.includes("user-alice") && sawPassword === 0 && courseJson.sub === tutorJson.sub
      ? "PASS"
      : "FAIL",
    `passwordPrompt=${sawPassword}; courseSub=${courseJson.sub}; tutorSub=${tutorJson.sub}`,
  );
  fs.writeFileSync(
    path.join(evidenceDir, "003-rp-cookies.json"),
    JSON.stringify({ courseCookies, tutorCookies, course: { sub: courseJson.sub, issuer: courseJson.issuer }, tutor: { sub: tutorJson.sub, issuer: tutorJson.issuer } }, null, 2),
  );

  const appPage = await context.newPage();
  await appPage.goto("http://app.portal.test:3010/workspace", { waitUntil: "networkidle" });
  if (await appPage.locator("#username").count()) {
    await login(appPage, "alice");
  }
  await appPage.waitForURL(/app\.portal\.test:3010\/workspace/);
  const workspaceCookies = cookieMeta(await context.cookies("http://app.portal.test:3010/"));
  await appPage.screenshot({ path: path.join(evidenceDir, "003-workspace.png"), fullPage: true });

  const learnerAdmin = await browser.newContext();
  const learnerAdminPage = await learnerAdmin.newPage();
  await learnerAdminPage.goto("http://admin.portal.test:3010/admin", { waitUntil: "networkidle" });
  if (await learnerAdminPage.locator("#username").count()) {
    await login(learnerAdminPage, "alice");
  }
  await learnerAdminPage.getByText("无权").waitFor({ timeout: 15000 });
  const learnerAdminText = await learnerAdminPage.locator("body").innerText();
  await learnerAdmin.close();

  const adminContext = await browser.newContext();
  const adminPage = await adminContext.newPage();
  adminPage.on("dialog", (dialog) => dialog.accept());
  await adminPage.goto("http://admin.portal.test:3010/admin", { waitUntil: "networkidle" });
  if (await adminPage.locator("#username").count()) {
    await login(adminPage, "editor");
  }
  await adminPage.waitForURL(/admin\.portal\.test:3010\/admin/);
  const adminBody = await adminPage.locator("body").innerText();
  const adminCookies = cookieMeta(await adminContext.cookies("http://admin.portal.test:3010/"));
  const workspaceCookie = workspaceCookies.find((item) => item.name === "portal_workspace_session");
  const adminCookie = adminCookies.find((item) => item.name === "portal_admin_session");
  const leakedAdmin = adminCookies.some((item) => item.name === "portal_workspace_session" || item.name === "portal_session");
  record(
    "workspace-admin-cookie",
    workspaceCookie && workspaceCookie.httpOnly && adminCookie && adminCookie.httpOnly && adminBody.includes("corporate") && !adminBody.includes("lab") && learnerAdminText.includes("无权") && !leakedAdmin
      ? "PASS"
      : "FAIL",
    `workspaceCookie=${workspaceCookie?.name || "missing"}; adminCookie=${adminCookie?.name || "missing"}; learnerAdminDenied=${learnerAdminText.includes("无权")}; leakedAdmin=${leakedAdmin}; editorSeesLab=${adminBody.includes("lab")}`,
  );
  fs.writeFileSync(
    path.join(evidenceDir, "003-surface-cookies.json"),
    JSON.stringify({ workspaceCookies, adminCookies, learnerAdminDenied: learnerAdminText.includes("无权") }, null, 2),
  );

  const logoutStarted = Date.now();
  await appPage.getByRole("button", { name: "退出" }).click();
  await appPage.waitForURL(/127\.0\.0\.1:8100\/login|app\.portal\.test:3010\/(workspace)?\/?$/, { timeout: 15000 });
  await rp.goto("http://course.portal.test:8201/", { waitUntil: "domcontentloaded" });
  const courseAfterLogout = await rp.locator("body").innerText();
  await rp.goto("http://course.portal.test:8201/api/me", { waitUntil: "domcontentloaded" });
  const courseApiAfter = await rp.locator("body").innerText();
  await rp.goto("http://tutor.portal.test:8202/", { waitUntil: "domcontentloaded" });
  const tutorAfterLogout = await rp.locator("body").innerText();
  const logoutMs = Date.now() - logoutStarted;
  record(
    "account-logout",
    courseAfterLogout.includes("未登录") && tutorAfterLogout.includes("未登录") && !courseApiAfter.includes("user-alice") && logoutMs <= 60000
      ? "PASS"
      : "FAIL",
    `logoutMs=${logoutMs}; courseHomeLoggedOut=${courseAfterLogout.includes("未登录")}; tutorHomeLoggedOut=${tutorAfterLogout.includes("未登录")}`,
  );

  await adminPage.goto("http://admin.portal.test:3010/admin/sites/corporate", { waitUntil: "networkidle" });
  const editorTitle = `R2编辑${Date.now()}`;
  await adminPage.getByLabel("标题", { exact: true }).first().fill(editorTitle);
  await adminPage.getByRole("button", { name: "保存草稿" }).click();
  await adminPage.getByText("草稿已保存").waitFor({ timeout: 15000 });
  const saveStatus = await adminPage.locator(".cms-status").innerText();
  const previewLink = adminPage.locator("a", { hasText: "打开鉴权预览" });
  const previewHref = await previewLink.getAttribute("href");
  const previewPage = await adminContext.newPage();
  const previewResponse = await previewPage.goto(`http://admin.portal.test:3010${previewHref}`, { waitUntil: "networkidle" });
  const previewHeaders = previewResponse ? previewResponse.headers() : {};
  const previewText = await previewPage.locator("body").innerText();
  await previewPage.screenshot({ path: path.join(evidenceDir, "003-preview.png"), fullPage: true });

  const anonPreview = await browser.newContext();
  const anonPreviewPage = await anonPreview.newPage();
  const anonPreviewResponse = await anonPreviewPage.goto(`http://admin.portal.test:3010${previewHref}`, { waitUntil: "networkidle" });
  const anonPreviewUrl = safeUrl(anonPreviewPage.url());
  const anonPreviewText = await anonPreviewPage.locator("body").innerText();
  await anonPreview.close();

  await adminPage.getByRole("button", { name: "提交审核" }).click();
  await adminPage.getByText("已提交审核").waitFor({ timeout: 15000 });

  const reviewerContext = await browser.newContext();
  const reviewerPage = await reviewerContext.newPage();
  reviewerPage.on("dialog", (dialog) => dialog.accept("退回补语言"));
  await reviewerPage.goto("http://admin.portal.test:3010/admin/sites/corporate", { waitUntil: "networkidle" });
  if (await reviewerPage.locator("#username").count()) {
    await login(reviewerPage, "reviewer");
  }
  await reviewerPage.waitForURL(/admin\.portal\.test:3010\/admin/);
  await reviewerPage.goto("http://admin.portal.test:3010/admin/sites/corporate", { waitUntil: "networkidle" });
  await reviewerPage.getByRole("button", { name: "退回草稿" }).click();
  await reviewerPage.getByText("已退回草稿").waitFor({ timeout: 15000 });

  const casA = await browser.newContext();
  const casB = await browser.newContext();
  const casPageA = await casA.newPage();
  const casPageB = await casB.newPage();
  await casPageA.goto("http://admin.portal.test:3010/admin/sites/corporate", { waitUntil: "networkidle" });
  if (await casPageA.locator("#username").count()) await login(casPageA, "editor");
  await casPageA.goto("http://admin.portal.test:3010/admin/sites/corporate", { waitUntil: "networkidle" });
  await casPageB.goto("http://admin.portal.test:3010/admin/sites/corporate", { waitUntil: "networkidle" });
  if (await casPageB.locator("#username").count()) await login(casPageB, "editor");
  await casPageB.goto("http://admin.portal.test:3010/admin/sites/corporate", { waitUntil: "networkidle" });
  await casPageA.locator("label", { hasText: "SEO 标题" }).locator("input").fill("CAS-A");
  await casPageB.locator("label", { hasText: "SEO 标题" }).locator("input").fill("CAS-B");
  await casPageA.getByRole("button", { name: "保存草稿" }).click();
  await casPageA.getByText("草稿已保存").waitFor({ timeout: 15000 });
  await casPageB.getByRole("button", { name: "保存草稿" }).click();
  await casPageB.getByText("版本冲突").waitFor({ timeout: 15000 });
  const casBStatus = await casPageB.locator(".cms-status").innerText();
  await casA.close();
  await casB.close();

  await adminPage.reload({ waitUntil: "networkidle" });
  await adminPage.getByLabel("标题", { exact: true }).first().fill(`${editorTitle}-再编`);
  await adminPage.getByRole("button", { name: "保存草稿" }).click();
  await adminPage.getByText("草稿已保存").waitFor({ timeout: 15000 });
  await adminPage.getByRole("button", { name: "提交审核" }).click();
  await adminPage.getByText("已提交审核").waitFor({ timeout: 15000 });
  await reviewerPage.reload({ waitUntil: "networkidle" });
  await reviewerPage.getByRole("button", { name: "发布已审核版本" }).click();
  await reviewerPage.locator(".cms-status").filter({ hasText: "已发布版本" }).waitFor({ timeout: 15000 });

  const publicPage = await context.newPage();
  await publicPage.goto("http://www.portal.test:3010/", { waitUntil: "networkidle" });
  const publicTitle = await publicPage.locator("h1").first().textContent();

  await reviewerPage.locator("tr").filter({ has: reviewerPage.getByRole("cell", { name: "1", exact: true }) }).getByRole("button", { name: "回滚到此版本" }).click();
  await reviewerPage.getByText("已回滚到版本 1").waitFor({ timeout: 15000 });
  await publicPage.goto("http://www.portal.test:3010/", { waitUntil: "networkidle" });
  const rolledBackTitle = await publicPage.locator("h1").first().textContent();

  record(
    "cms-review-preview-cas",
    saveStatus.includes("草稿已保存") && previewText.includes("鉴权预览") && String(previewHeaders["cache-control"] || "").includes("no-store") && String(previewHeaders["x-robots-tag"] || "").includes("noindex") && (anonPreviewUrl.includes("/login") || anonPreviewText.includes("无法预览") || (anonPreviewResponse && anonPreviewResponse.status() >= 400)) && publicTitle === `${editorTitle}-再编` && rolledBackTitle === "把学习、人才和产品入口放在同一处" && casBStatus.includes("冲突")
      ? "PASS"
      : "FAIL",
    `save=${saveStatus}; previewCache=${previewHeaders["cache-control"] || ""}; previewRobots=${previewHeaders["x-robots-tag"] || ""}; anon=${anonPreviewUrl}; cas=${casBStatus}; publicTitle=${publicTitle}; rolledBackTitle=${rolledBackTitle}`,
  );

  const leadContext = await browser.newContext();
  const leadPage = await leadContext.newPage();
  await leadPage.goto("http://www.portal.test:3010/contact", { waitUntil: "networkidle" });
  const contactBody = await leadPage.locator("body").innerText();
  const leadForm = leadPage.locator('form[aria-label="咨询留资表单"]');
  await leadForm.locator('input[name="contact"]').fill("13700137000");
  await leadForm.locator('textarea[name="purpose"]').fill("R2 留资撤回");
  await leadForm.locator('input[name="consent"]').check();
  await leadForm.getByRole("button", { name: "提交" }).click();
  try {
    await leadForm.getByText("已受理").waitFor({ timeout: 15000 });
  } catch (error) {
    record("lead-withdraw", "FAIL", `contact=${contactBody.slice(0, 200)}; status=${await leadForm.locator('[role="status"]').innerText().catch(() => "")}; ${error}`);
    throw error;
  }
  const leadStatus = await leadForm.locator('[role="status"]').innerText();
  await leadForm.getByRole("button", { name: "撤回本次同意" }).click();
  await leadForm.getByText("已撤回").waitFor({ timeout: 15000 });
  const withdrawStatus = await leadForm.locator('[role="status"]').innerText();
  await leadContext.close();
  record(
    "lead-withdraw",
    leadStatus.includes("queued") && withdrawStatus.includes("已撤回") ? "PASS" : "FAIL",
    `lead=${leadStatus}; withdraw=${withdrawStatus}`,
  );

  await publicPage.goto("http://www.portal.test:3010/", { waitUntil: "networkidle" });
  const oversizedStatus = await publicPage.evaluate(async () => {
    const response = await fetch("/api/public/leads", {
      method: "POST",
      headers: { "content-type": "application/json", "idempotency-key": "oversize" },
      body: "x".repeat(300000),
    });
    return response.status;
  });
  record("proxy-body-limit", oversizedStatus === 413 ? "PASS" : "FAIL", `status=${oversizedStatus}`);

  const adminCreate = await browser.newContext();
  const createPage = await adminCreate.newPage();
  await createPage.goto("http://admin.portal.test:3010/admin", { waitUntil: "networkidle" });
  if (await createPage.locator("#username").count()) await login(createPage, "tenantadmin");
  await createPage.waitForURL(/admin\.portal\.test:3010\/admin/);
  await createPage.locator("input[name=siteId]").fill("talent");
  await createPage.locator("input[name=host]").fill("talent.portal.test");
  await createPage.locator("input[name=brand]").fill("知习行人才");
  await createPage.getByRole("button", { name: "仅通过配置新增站点" }).click();
  await createPage.getByText("已创建 talent").waitFor({ timeout: 15000 });
  const createdText = await createPage.locator("body").innerText();
  const talentPage = await adminCreate.newPage();
  await talentPage.goto("http://talent.portal.test:3010/", { waitUntil: "networkidle" });
  const talentH1 = await talentPage.locator("h1").first().textContent();
  const talentBrand = ((await talentPage.locator(".site-brand").first().innerText()) || "").replace(/\s+/g, "");
  const talentTitle = await talentPage.title();
  const talentBody = await talentPage.locator("body").innerText();
  await adminCreate.close();
  record(
    "third-site",
    createdText.includes("已创建 talent") && talentH1 === "知习行人才" && talentBrand.includes("知习行人才") && talentTitle.includes("知习行人才") && talentBody.includes("新站点已创建")
      ? "PASS"
      : "FAIL",
    `created=${createdText.includes("已创建 talent")}; h1=${talentH1}; brand=${talentBrand}; title=${talentTitle}; build=${process.env.AI_PORTAL_BUILD_ID || ""}`,
  );

  const stateA = await browser.newContext();
  const stateB = await browser.newContext();
  const pageA = await stateA.newPage();
  const pageB = await stateB.newPage();
  let capturedCallback = "";
  pageA.on("request", (request) => {
    if (request.url().includes("/callback")) capturedCallback = request.url();
  });
  await stateA.route(/\/callback(?:\?|$)/, async (route) => {
    capturedCallback = route.request().url();
    await route.continue();
  });
  await pageA.goto("http://course.portal.test:8201/login", { waitUntil: "domcontentloaded" });
  await login(pageA, "bob");
  await pageA.waitForURL("http://course.portal.test:8201/", { timeout: 15000 });
  if (!capturedCallback) {
    record("rp-state-cross-browser", "FAIL", "callback url was not captured");
    throw new Error("callback url was not captured");
  }
  const stolen = await pageB.goto(capturedCallback, { waitUntil: "domcontentloaded" });
  const stolenStatus = stolen ? stolen.status() : 0;
  const stolenBody = await pageB.locator("body").innerText();
  const replay = await pageA.goto(capturedCallback, { waitUntil: "domcontentloaded" });
  record(
    "rp-state-cross-browser",
    capturedCallback && stolenStatus >= 400 && !stolenBody.includes("user-bob") && replay && replay.status() >= 400
      ? "PASS"
      : "FAIL",
    `stolenStatus=${stolenStatus}; replayStatus=${replay ? replay.status() : 0}; callback=${safeUrl(capturedCallback)}`,
  );

  const ttlContext = await browser.newContext();
  const ttlPage = await ttlContext.newPage();
  const ttlStarted = Date.now();
  await ttlPage.goto("http://tutor.portal.test:8202/login?hold=1", { waitUntil: "domcontentloaded" });
  await login(ttlPage, "bob");
  await ttlPage.waitForURL(/tutor\.portal\.test:8202\/callback/, { timeout: rpTtlMs + 10000 });
  const ttlStatusText = await ttlPage.locator("body").innerText();
  const ttlUrl = safeUrl(ttlPage.url());
  record(
    "rp-state-ttl",
    Date.now() - ttlStarted >= rpTtlMs && ttlUrl.includes("/callback") && !ttlStatusText.includes("user-bob") && ttlStatusText.includes("expired")
      ? "PASS"
      : "FAIL",
    `elapsedMs=${Date.now() - ttlStarted}; ttlMs=${rpTtlMs}; url=${ttlUrl}; loggedIn=${ttlStatusText.includes("user-bob")}; body=${ttlStatusText.slice(0, 80)}`,
  );
  await stateA.close();
  await stateB.close();
  await ttlContext.close();

  const reloginA = await browser.newContext();
  const reloginB = await browser.newContext();
  const reloginPageA = await reloginA.newPage();
  const reloginPageB = await reloginB.newPage();
  await reloginPageA.goto("http://app.portal.test:3010/workspace", { waitUntil: "networkidle" });
  if (await reloginPageA.locator("#username").count()) await login(reloginPageA, "alice");
  await reloginPageA.waitForURL(/app\.portal\.test:3010\/workspace/);
  await reloginPageB.goto("http://app.portal.test:3010/workspace", { waitUntil: "networkidle" });
  if (await reloginPageB.locator("#username").count()) await login(reloginPageB, "alice");
  await reloginPageB.waitForURL(/app\.portal\.test:3010\/workspace/);
  const oldCookies = await reloginB.cookies("http://app.portal.test:3010/");
  await reloginPageA.getByRole("button", { name: "退出" }).click();
  await reloginPageA.waitForURL(/127\.0\.0\.1:8100\/login|app\.portal\.test:3010\/(workspace)?\/?$/, { timeout: 15000 });
  const revokeStarted = Date.now();
  let reloginApi = 200;
  while (Date.now() - revokeStarted <= 65000) {
    reloginApi = await reloginPageB.evaluate(async () => (await fetch("/api/me")).status);
    if (reloginApi === 401) break;
    await new Promise((resolve) => setTimeout(resolve, 250));
  }
  const revokeMs = Date.now() - revokeStarted;
  await reloginPageB.goto("http://app.portal.test:3010/workspace", { waitUntil: "domcontentloaded" });
  const reloginBBody = await reloginPageB.locator("body").innerText();
  if (await reloginPageB.locator("#username").count()) await login(reloginPageB, "alice");
  await reloginPageB.waitForURL(/app\.portal\.test:3010\/workspace/, { timeout: 15000 });
  const staleContext = await browser.newContext();
  await staleContext.addCookies(oldCookies);
  const stalePage = await staleContext.newPage();
  await stalePage.goto("http://app.portal.test:3010/api/me", { waitUntil: "domcontentloaded" });
  const staleApi = await stalePage.locator("body").innerText();
  await stalePage.goto("http://app.portal.test:3010/workspace", { waitUntil: "domcontentloaded" });
  const stalePageBody = await stalePage.locator("body").innerText();
  record(
    "relogin-old-sid",
    reloginApi === 401 && revokeMs <= 65000 && !staleApi.includes("user-alice") && (stalePageBody.includes("登录") || (await stalePage.locator("#username").count()) > 0)
      ? "PASS"
      : "FAIL",
    `revokeMs=${revokeMs}; oldApi=${reloginApi}; staleApiHasAlice=${staleApi.includes("user-alice")}; stalePageLogin=${stalePageBody.includes("登录") || stalePageBody.includes("username")}`,
  );
  await reloginA.close();
  await reloginB.close();
  await staleContext.close();

  await adminPage.goto("http://admin.portal.test:3010/admin/sites/lab", { waitUntil: "domcontentloaded" });
  await adminPage.getByText("无权访问该站点").waitFor({ timeout: 15000 });
  const labDenied = await adminPage.locator("body").innerText();
  const labEditor = await browser.newContext();
  const labEditorPage = await labEditor.newPage();
  await labEditorPage.goto("http://admin.portal.test:3010/admin", { waitUntil: "networkidle" });
  if (await labEditorPage.locator("#username").count()) await login(labEditorPage, "labeditor");
  await labEditorPage.waitForURL(/admin\.portal\.test:3010\/admin/);
  const labEditorBody = await labEditorPage.locator("body").innerText();
  await labEditor.close();
  record(
    "same-tenant-site-acl",
    labDenied.includes("无权访问该站点") && labEditorBody.includes("lab") && !labEditorBody.includes("corporate")
      ? "PASS"
      : "FAIL",
    `editorLabDenied=${labDenied.includes("无权访问该站点")}; labEditorSeesLab=${labEditorBody.includes("lab")}; labEditorSeesCorporate=${labEditorBody.includes("corporate")}`,
  );

  await adminPage.goto("http://admin.portal.test:3010/admin/sites/corporate", { waitUntil: "networkidle" });
  await adminPage.getByLabel("语言").selectOption("en-US");
  const copyButton = adminPage.getByRole("button", { name: "从 zh-CN 复制页面到编辑器" });
  await copyButton.waitFor({ timeout: 15000 });
  await copyButton.click();
  await adminPage.getByLabel("标题", { exact: true }).first().waitFor({ timeout: 15000 });
  const englishTitle = `English Portal ${Date.now()}`;
  await adminPage.getByLabel("标题", { exact: true }).first().fill(englishTitle);
  await adminPage.getByRole("button", { name: "保存草稿" }).click();
  await adminPage.getByText("草稿已保存").waitFor({ timeout: 15000 });
  await adminPage.getByRole("button", { name: "提交审核" }).click();
  await adminPage.getByText("已提交审核").waitFor({ timeout: 15000 });
  await reviewerPage.goto("http://admin.portal.test:3010/admin/sites/corporate", { waitUntil: "networkidle" });
  await reviewerPage.getByLabel("语言").selectOption("en-US");
  await reviewerPage.getByText("当前语言正在审核").waitFor({ timeout: 15000 });
  await reviewerPage.getByRole("button", { name: "退回草稿" }).click();
  await reviewerPage.getByText("已退回草稿").waitFor({ timeout: 15000 });
  await adminPage.goto("http://admin.portal.test:3010/admin/sites/corporate", { waitUntil: "networkidle" });
  await adminPage.getByLabel("语言").selectOption("en-US");
  await waitTitleValue(adminPage, englishTitle);
  await adminPage.getByLabel("标题", { exact: true }).first().fill(englishTitle);
  const seoDescription = adminPage.getByLabel("SEO 描述");
  await seoDescription.fill(`${(await seoDescription.inputValue()) || "English portal"} resubmit`);
  await adminPage.getByRole("button", { name: "保存草稿" }).click();
  await adminPage.getByText("草稿已保存").waitFor({ timeout: 15000 });
  await adminPage.getByRole("button", { name: "提交审核" }).click();
  await adminPage.getByText("已提交审核").waitFor({ timeout: 15000 });
  await reviewerPage.goto("http://admin.portal.test:3010/admin/sites/corporate", { waitUntil: "networkidle" });
  await reviewerPage.getByLabel("语言").selectOption("en-US");
  await reviewerPage.getByText("当前语言正在审核").waitFor({ timeout: 15000 });
  await reviewerPage.getByRole("button", { name: "发布已审核版本" }).click();
  await reviewerPage.locator(".cms-status").filter({ hasText: "已发布版本" }).waitFor({ timeout: 15000 });
  await publicPage.goto("http://www.portal.test:3010/?locale=en-US", { waitUntil: "networkidle" });
  const englishPublic = await publicPage.locator("h1").first().textContent();
  const englishHreflang = await publicPage.locator('link[rel="alternate"][hreflang="en-US"]').getAttribute("href");
  await publicPage.goto("http://www.portal.test:3010/", { waitUntil: "networkidle" });
  const chinesePublic = await publicPage.locator("h1").first().textContent();
  const englishTitleV2 = `${englishTitle}-v2`;
  await adminPage.goto("http://admin.portal.test:3010/admin/sites/corporate", { waitUntil: "networkidle" });
  await adminPage.getByLabel("语言").selectOption("en-US");
  await waitTitleValue(adminPage, englishTitle);
  await adminPage.getByLabel("标题", { exact: true }).first().fill(englishTitleV2);
  await adminPage.getByRole("button", { name: "保存草稿" }).click();
  await adminPage.getByText("草稿已保存").waitFor({ timeout: 15000 });
  await adminPage.getByRole("button", { name: "提交审核" }).click();
  await adminPage.getByText("已提交审核").waitFor({ timeout: 15000 });
  await reviewerPage.goto("http://admin.portal.test:3010/admin/sites/corporate", { waitUntil: "networkidle" });
  await reviewerPage.getByLabel("语言").selectOption("en-US");
  await reviewerPage.getByText("当前语言正在审核").waitFor({ timeout: 15000 });
  await reviewerPage.getByRole("button", { name: "发布已审核版本" }).click();
  await reviewerPage.locator(".cms-status").filter({ hasText: "已发布版本" }).waitFor({ timeout: 15000 });
  await publicPage.goto("http://www.portal.test:3010/?locale=en-US", { waitUntil: "networkidle" });
  const englishPublicV2 = await publicPage.locator("h1").first().textContent();
  await reviewerPage.locator("tr").filter({ has: reviewerPage.getByRole("cell", { name: "1", exact: true }) }).getByRole("button", { name: "回滚到此版本" }).click();
  await reviewerPage.getByText("已回滚到版本 1").waitFor({ timeout: 15000 });
  await publicPage.goto("http://www.portal.test:3010/?locale=en-US", { waitUntil: "networkidle" });
  const englishRolledBack = await publicPage.locator("h1").first().textContent();
  await publicPage.goto("http://www.portal.test:3010/", { waitUntil: "networkidle" });
  const chineseAfterEnRollback = await publicPage.locator("h1").first().textContent();
  const disabledLocale = await adminPage.evaluate(async () => {
    const response = await fetch("/api/admin/sites/corporate/revisions?locale=fr-FR");
    return response.status;
  });
  record(
    "cms-locale-publish",
    englishPublic === englishTitle && englishPublicV2 === englishTitleV2 && englishRolledBack === englishTitle && chinesePublic === "把学习、人才和产品入口放在同一处" && chineseAfterEnRollback === "把学习、人才和产品入口放在同一处" && disabledLocale === 400 && String(englishHreflang || "").includes("locale=en-US")
      ? "PASS"
      : "FAIL",
    `en=${englishPublic}; enV2=${englishPublicV2}; enRollback=${englishRolledBack}; zh=${chinesePublic}; zhAfterEnRollback=${chineseAfterEnRollback}; disabledLocale=${disabledLocale}; hreflang=${englishHreflang || ""}`,
  );

  const seo = await publicPage.evaluate(async () => {
    const sitemap = await fetch("/sitemap.xml");
    const robots = await fetch("/robots.txt");
    const unknown = await fetch("http://unknown.portal.test:3010/", { redirect: "manual" }).catch(() => ({ status: 0 }));
    return {
      sitemapStatus: sitemap.status,
      sitemap: await sitemap.text(),
      robotsStatus: robots.status,
      robots: await robots.text(),
      canonical: document.querySelector('link[rel="canonical"]')?.getAttribute("href") || "",
      unknownStatus: unknown.status || 0,
    };
  });
  await publicPage.goto("http://edu.portal.test:3010/", { waitUntil: "networkidle" });
  const eduSitemap = await publicPage.evaluate(async () => (await fetch("/sitemap.xml")).text());
  await publicPage.goto("http://lab.portal.test:3010/", { waitUntil: "networkidle" });
  const labH1 = await publicPage.locator("h1").first().textContent();
  const unknownResponse = await publicPage.goto("http://unknown.portal.test:3010/", { waitUntil: "domcontentloaded" }).catch(() => null);
  const unknownBody = unknownResponse ? await publicPage.locator("body").innerText().catch(() => "") : "";
  record(
    "seo-cache-isolation",
    seo.sitemapStatus === 200 && seo.sitemap.includes("www.portal.test") && !seo.sitemap.includes("edu.portal.test") && eduSitemap.includes("edu.portal.test") && !eduSitemap.includes("www.portal.test") && seo.robots.includes("Sitemap:") && seo.canonical.includes("www.portal.test") && labH1 === "知行实验室公开页" && unknownResponse && unknownResponse.status() === 404
      ? "PASS"
      : "FAIL",
    `sitemap=${seo.sitemapStatus}; robots=${seo.robotsStatus}; wwwHasWww=${seo.sitemap.includes("www.portal.test")}; eduHasEdu=${eduSitemap.includes("edu.portal.test")}; labH1=${labH1}; canonical=${seo.canonical}; unknown=${unknownResponse ? unknownResponse.status() : 0}; unknownBody=${unknownBody.slice(0, 40)}`,
  );

  await publicPage.goto("http://www.portal.test:3010/", { waitUntil: "networkidle" });
  const proxyChecks = await publicPage.evaluate(async () => {
    const head = await fetch("/api/public/site", { method: "HEAD" });
    const empty = await fetch("/api/test/empty");
    const notModified = await fetch("/api/test/not-modified");
    const slowStarted = Date.now();
    const stream = new ReadableStream({
      async start(controller) {
        controller.enqueue(new TextEncoder().encode("{"));
        await new Promise((resolve) => setTimeout(resolve, 12000));
        controller.enqueue(new TextEncoder().encode("}"));
        controller.close();
      },
    });
    let slowStatus = 0;
    try {
      const slow = await fetch("/api/public/leads", {
        method: "POST",
        headers: { "content-type": "application/json", "idempotency-key": "slow-body" },
        body: stream,
        duplex: "half",
      });
      slowStatus = slow.status;
    } catch {
      slowStatus = 504;
    }
    const stallStarted = Date.now();
    const stall = await fetch("/api/test/stall");
    return {
      headStatus: head.status,
      headBody: await head.text(),
      emptyStatus: empty.status,
      emptyBody: await empty.text(),
      notModifiedStatus: notModified.status,
      notModifiedBody: await notModified.text(),
      slowStatus,
      slowMs: Date.now() - slowStarted,
      stallStatus: stall.status,
      stallMs: Date.now() - stallStarted,
    };
  });
  record(
    "proxy-empty-and-deadline",
    proxyChecks.headStatus === 200 && proxyChecks.headBody === "" && proxyChecks.emptyStatus === 204 && proxyChecks.emptyBody === "" && proxyChecks.notModifiedStatus === 304 && proxyChecks.notModifiedBody === "" && proxyChecks.slowStatus === 504 && proxyChecks.stallStatus === 504
      ? "PASS"
      : "FAIL",
    JSON.stringify(proxyChecks),
  );

  await reviewerContext.close();
  await context.close();
  await adminContext.close();
} catch (error) {
  const urls = browser.contexts().flatMap((item) => item.pages().map((page) => safeUrl(page.url())));
  record("e2e", "FAIL", `${error}; urls=${urls.join(" | ")}`);
} finally {
  await browser.close();
  fs.writeFileSync(path.join(evidenceDir, "003-e2e-results.json"), JSON.stringify(results, null, 2));
}

if (!results.length || results.some((item) => item.status !== "PASS")) {
  process.exit(1);
}
