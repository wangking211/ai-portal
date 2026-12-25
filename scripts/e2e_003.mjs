import { chromium } from "playwright";
import fs from "node:fs";
import path from "node:path";

const evidenceDir = path.resolve(path.dirname(new URL(import.meta.url).pathname.replace(/^\/([A-Za-z]:)/, "$1")), "..", "evidence");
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

const browser = await chromium.launch({
  channel: "chrome",
  args: ["--host-resolver-rules=MAP *.portal.test 127.0.0.1", "--no-proxy-server"],
});

try {
  const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
  const page = await context.newPage();

  await page.goto("http://www.portal.test:3010/", { waitUntil: "networkidle" });
  const corpTitle = await page.locator("h1").first().textContent();
  await page.screenshot({ path: path.join(evidenceDir, "003-www-desktop.png"), fullPage: true });
  const corpScroll = await page.evaluate(() => document.documentElement.scrollWidth);

  await page.goto("http://edu.portal.test:3010/", { waitUntil: "networkidle" });
  const eduTitle = await page.locator("h1").first().textContent();
  await page.screenshot({ path: path.join(evidenceDir, "003-edu-desktop.png"), fullPage: true });

  const mobile = await browser.newContext({ viewport: { width: 390, height: 844 } });
  const mobilePage = await mobile.newPage();
  await mobilePage.goto("http://www.portal.test:3010/", { waitUntil: "networkidle" });
  const mobileScroll = await mobilePage.evaluate(() => document.documentElement.scrollWidth);
  await mobilePage.screenshot({ path: path.join(evidenceDir, "003-www-mobile.png"), fullPage: true });
  await mobilePage.goto("http://edu.portal.test:3010/courses", { waitUntil: "networkidle" });
  await mobilePage.screenshot({ path: path.join(evidenceDir, "003-edu-mobile-courses.png"), fullPage: true });
  await mobile.close();

  record(
    "dual-site",
    corpTitle && eduTitle && corpTitle !== eduTitle && corpScroll <= 1440 && mobileScroll <= 390 ? "PASS" : "FAIL",
    `corp=${corpTitle}; edu=${eduTitle}; desktopScroll=${corpScroll}; mobileScroll=${mobileScroll}`,
  );

  const rp = await context.newPage();
  await rp.goto("http://course.portal.test:8201/login", { waitUntil: "domcontentloaded" });
  await rp.waitForSelector("#username");
  await rp.fill("#username", "alice");
  await rp.fill("#password", "PortalDemo!23");
  await rp.click("button[type=submit]");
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
    await appPage.fill("#username", "alice");
    await appPage.fill("#password", "PortalDemo!23");
    await appPage.click("button[type=submit]");
  }
  await appPage.waitForURL(/app\.portal\.test:3010\/workspace/);
  const workspaceCookies = cookieMeta(await context.cookies("http://app.portal.test:3010/"));
  await appPage.screenshot({ path: path.join(evidenceDir, "003-workspace.png"), fullPage: true });

  const adminPage = await context.newPage();
  await adminPage.goto("http://admin.portal.test:3010/admin", { waitUntil: "networkidle" });
  const adminSawPassword = await adminPage.locator("#password").count();
  const adminCookiesBefore = cookieMeta(await context.cookies("http://admin.portal.test:3010/"));
  fs.writeFileSync(
    path.join(evidenceDir, "003-surface-cookies.json"),
    JSON.stringify({ workspaceCookies, adminCookiesBefore, adminSawPassword }, null, 2),
  );
  const workspaceCookie = workspaceCookies.find((item) => item.name === "portal_workspace_session");
  const leakedAdmin = adminCookiesBefore.some((item) => item.name === "portal_workspace_session" || item.name === "portal_session");
  record(
    "workspace-admin-cookie",
    workspaceCookie && workspaceCookie.httpOnly && !leakedAdmin ? "PASS" : "FAIL",
    `workspaceCookie=${workspaceCookie?.name || "missing"}; adminSawPassword=${adminSawPassword}; leakedAdmin=${leakedAdmin}`,
  );

  await context.close();
} catch (error) {
  record("e2e", "FAIL", String(error));
  throw error;
} finally {
  await browser.close();
  fs.writeFileSync(path.join(evidenceDir, "003-e2e-results.json"), JSON.stringify(results, null, 2));
}
