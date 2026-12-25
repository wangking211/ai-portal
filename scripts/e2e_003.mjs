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

function record(id, status, detail) {
  results.push({ id, status, detail });
  console.log(`${id} ${status} ${detail}`);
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

async function login(page, username) {
  await page.waitForSelector("#username", { timeout: 15000 });
  await page.fill("#username", username);
  await page.fill("#password", "PortalDemo!23");
  await page.click("button[type=submit]");
}

const browser = await chromium.launch({
  args: [
    "--host-resolver-rules=MAP *.portal.test 127.0.0.1",
    "--proxy-server=direct://",
    "--proxy-bypass-list=*",
  ],
});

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
  const eduBody = await page.locator("body").innerText();
  await page.screenshot({ path: path.join(evidenceDir, "003-edu-desktop.png"), fullPage: true });
  const eduHomeBody = eduBody;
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
    `corp=${corpTitle}; edu=${eduTitle}; homeHasDazhongzhuan=${eduHomeBody.includes("大中专")}; college=${collegeBody.includes("职业高校")}; corpCta=${corpBody.includes("提交咨询")}; eduCta=${eduHomeBody.includes("申请试听或合作")}; desktopScroll=${corpScroll}; mobileScroll=${mobileScroll}; mobileEduScroll=${mobileEduScroll}; build=${process.env.AI_PORTAL_BUILD_ID || ""}`,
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
    workspaceCookie && workspaceCookie.httpOnly && adminCookie && adminCookie.httpOnly && adminBody.includes("corporate") && learnerAdminText.includes("无权") && !leakedAdmin
      ? "PASS"
      : "FAIL",
    `workspaceCookie=${workspaceCookie?.name || "missing"}; adminCookie=${adminCookie?.name || "missing"}; learnerAdminDenied=${learnerAdminText.includes("无权")}; leakedAdmin=${leakedAdmin}`,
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
  const saveStatus = await adminPage.locator("[role=status]").innerText();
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
  const anonPreviewUrl = anonPreviewPage.url();
  const anonPreviewText = await anonPreviewPage.locator("body").innerText();
  await anonPreview.close();

  await adminPage.getByRole("button", { name: "提交审核" }).click();
  await adminPage.getByText("已提交审核").waitFor({ timeout: 15000 });

  const reviewerContext = await browser.newContext();
  const reviewerPage = await reviewerContext.newPage();
  await reviewerPage.goto("http://admin.portal.test:3010/admin/sites/corporate", { waitUntil: "networkidle" });
  if (await reviewerPage.locator("#username").count()) {
    await login(reviewerPage, "reviewer");
  }
  await reviewerPage.waitForURL(/admin\.portal\.test:3010\/admin/);
  await reviewerPage.goto("http://admin.portal.test:3010/admin/sites/corporate", { waitUntil: "networkidle" });
  reviewerPage.once("dialog", (dialog) => dialog.accept("退回补语言"));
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
  const casBStatus = await casPageB.locator("[role=status]").innerText();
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
  await reviewerPage.locator("[role=status]").filter({ hasText: "已发布版本" }).waitFor({ timeout: 15000 });

  const publicPage = await context.newPage();
  await publicPage.goto("http://www.portal.test:3010/", { waitUntil: "networkidle" });
  const publicTitle = await publicPage.locator("h1").first().textContent();

  await reviewerPage.locator("tr").filter({ has: reviewerPage.getByRole("cell", { name: "1", exact: true }) }).getByRole("button", { name: "回滚到此版本" }).click();
  await reviewerPage.getByText("已回滚到版本 1").waitFor({ timeout: 15000 });
  await publicPage.goto("http://www.portal.test:3010/", { waitUntil: "networkidle" });
  const rolledBackTitle = await publicPage.locator("h1").first().textContent();
  await reviewerContext.close();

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
  await leadPage.locator("input[name=contact]").fill("13700137000");
  await leadPage.locator("textarea[name=purpose]").fill("R2 留资撤回");
  await leadPage.locator("input[name=consent]").check();
  await leadPage.getByRole("button", { name: "提交" }).click();
  try {
    await leadPage.getByText("已受理").waitFor({ timeout: 15000 });
  } catch (error) {
    record("lead-withdraw", "FAIL", `contact=${contactBody.slice(0, 200)}; status=${await leadPage.locator("[role=status]").innerText().catch(() => "")}; ${error}`);
    throw error;
  }
  const leadStatus = await leadPage.locator("[role=status]").innerText();
  await leadPage.getByRole("button", { name: "撤回本次同意" }).click();
  await leadPage.getByText("已撤回").waitFor({ timeout: 15000 });
  const withdrawStatus = await leadPage.locator("[role=status]").innerText();
  const redactedLead = leadStatus.replace(/撤回凭证：\S+/g, "撤回凭证：[redacted]");
  await leadContext.close();
  record(
    "lead-withdraw",
    leadStatus.includes("queued") && withdrawStatus.includes("已撤回") ? "PASS" : "FAIL",
    `lead=${redactedLead}; withdraw=${withdrawStatus}`,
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
  const talentBody = await talentPage.locator("body").innerText();
  await adminCreate.close();
  record(
    "third-site",
    createdText.includes("已创建 talent") && talentBody.includes("知习行人才") ? "PASS" : "FAIL",
    `created=${createdText.includes("已创建 talent")}; talent=${talentBody.slice(0, 80)}`,
  );

  await context.close();
  await adminContext.close();
} catch (error) {
  const urls = browser.contexts().flatMap((item) => item.pages().map((page) => page.url()));
  record("e2e", "FAIL", `${error}; urls=${urls.join(" | ")}`);
} finally {
  await browser.close();
  fs.writeFileSync(path.join(evidenceDir, "003-e2e-results.json"), JSON.stringify(results, null, 2));
}

if (!results.length || results.some((item) => item.status !== "PASS")) {
  process.exit(1);
}
