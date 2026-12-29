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
const ADMIN = "http://admin.portal.test:3010";
const EDU = "http://edu.portal.test:3010";
const COURSE_TITLE = "AI 通识与数字素养";
const results = [];
const secrets = new Set();

function scrub(value) {
  let text = String(value ?? "");
  for (const secret of secrets) text = text.split(secret).join("[redacted]");
  return text.replace(/content-preview\/[^\s"'?]+/g, "content-preview/[redacted]");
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
  record("self-check-fail", false, "intentional non-zero gate");
  fs.writeFileSync(path.join(evidenceDir, "005r3-e2e-self-check.json"), JSON.stringify(results, null, 2));
  process.exit(1);
}

async function login(page, username) {
  await page.waitForSelector("#username", { timeout: 15000 });
  await page.fill("#username", username);
  await page.fill("#password", "PortalDemo!23");
  await page.click("button[type=submit]");
}

async function openStudio(browser, username) {
  const context = await browser.newContext({ viewport: { width: 1440, height: 1000 } });
  const page = await context.newPage();
  page.on("dialog", (dialog) => dialog.accept());
  await page.goto(`${ADMIN}/admin/content`, { waitUntil: "networkidle" });
  if (await page.locator("#username").count()) await login(page, username);
  await page.waitForURL(/admin\.portal\.test:3010\/admin/);
  await page.goto(`${ADMIN}/admin/content`, { waitUntil: "networkidle" });
  await page.getByRole("heading", { name: "内容库" }).waitFor({ timeout: 15000 });
  return { context, page };
}

const siteSelect = (page) => page.locator("form.admin-section select").nth(0);
const sitePanel = (page) => page.locator('section[aria-label="站点展示"]');
const reviewPanel = (page) => page.locator('section[aria-label="发布审核"]');
const courseRow = (page) => page.locator("tr", { hasText: COURSE_TITLE }).first();

async function openCourse(page) {
  await siteSelect(page).selectOption("education");
  await page.getByRole("button", { name: "课程", exact: true }).click();
  await courseRow(page).waitFor({ timeout: 15000 });
  await courseRow(page).getByRole("button", { name: COURSE_TITLE }).click();
  await sitePanel(page).waitFor({ timeout: 15000 });
}

async function browserFetch(page, url, init = {}) {
  return page.evaluate(
    async ({ url, init }) => {
      const response = await fetch(url, { ...init, cache: "no-store", credentials: "same-origin" });
      return { status: response.status, cacheControl: response.headers.get("cache-control") || "", body: (await response.text()).slice(0, 2000) };
    },
    { url, init },
  );
}

async function publicCourse(browser) {
  const context = await browser.newContext();
  const page = await context.newPage();
  await page.goto(`${EDU}/`, { waitUntil: "domcontentloaded" });
  const api = await browserFetch(page, "/api/public/content/courses/gen-101");
  await context.close();
  return api;
}

const browserArgs = ["--host-resolver-rules=MAP *.portal.test 127.0.0.1", "--proxy-server=direct://", "--proxy-bypass-list=*"];
let browser;
try {
  browser = await chromium.launch({ args: browserArgs });
} catch {
  browser = await chromium.launch({ channel: "msedge", args: browserArgs });
}

try {
  const { context: adminContext, page } = await openStudio(browser, "platformadmin");
  const publishCalls = [];
  page.on("response", (response) => {
    const url = new URL(response.url());
    if (response.request().method() === "POST" && /\/content\/publish$/.test(url.pathname)) publishCalls.push(response.status());
  });
  const marker = `R3E2E-${Date.now()}`;

  await step("R3-01-import-draft-only", async () => {
    await siteSelect(page).selectOption("education");
    await page.getByRole("button", { name: "Dry-run" }).click();
    await page.getByText("dry-run 通过").waitFor({ timeout: 20000 });
    await page.getByRole("button", { name: "导入草稿" }).click();
    await page.getByText("已写入草稿绑定").first().waitFor({ timeout: 30000 });
    const anon = await publicCourse(browser);
    record("R3-01-import-draft-only", anon.status === 404, `anonymousTypedStatus=${anon.status}`);
  });

  await step("R3-01-submit-approve", async () => {
    await page.getByRole("button", { name: "课程", exact: true }).click();
    await courseRow(page).waitFor({ timeout: 15000 });
    await courseRow(page).getByRole("button", { name: "提交" }).click();
    await page.getByText("已提交审核").first().waitFor({ timeout: 15000 });
    await courseRow(page).getByRole("button", { name: "批准" }).click();
    await page.getByText("已批准修订").first().waitFor({ timeout: 15000 });
    await courseRow(page).locator("td", { hasText: /^approved$/ }).waitFor({ timeout: 15000 });
    const state = await courseRow(page).locator("td").nth(2).innerText();
    const anon = await publicCourse(browser);
    record("R3-01-submit-approve", state.trim() === "approved" && anon.status === 404, `rowApproved=${state.trim() === "approved"}; anonymousAfterApprove=${anon.status}`);
  });

  await step("R3-03-override-save", async () => {
    await courseRow(page).getByRole("button", { name: COURSE_TITLE }).click();
    await sitePanel(page).waitFor({ timeout: 15000 });
    await sitePanel(page).locator("label", { hasText: "站点简介" }).locator("textarea").fill(marker);
    const reviewDisabledWhileDirty = await page.getByRole("button", { name: "审核并发布到本站" }).isDisabled();
    await page.getByRole("button", { name: "保存站点绑定" }).click();
    await page.getByText("站点绑定已更新为草稿").first().waitFor({ timeout: 15000 });
    await page.waitForFunction(() => {
      const button = [...document.querySelectorAll("button")].find((item) => item.textContent?.includes("审核并发布到本站"));
      return button && !button.hasAttribute("disabled");
    }, null, { timeout: 15000 });
    record("R3-03-override-save", reviewDisabledWhileDirty, `reviewDisabledWhileDirty=${reviewDisabledWhileDirty}`);
  });

  let digestBefore = "";
  await step("R3-01-cancel-no-write", async () => {
    await page.getByRole("button", { name: "审核并发布到本站" }).click();
    const digest = page.getByTestId("candidate-digest");
    await digest.waitFor({ timeout: 15000 });
    digestBefore = (await digest.innerText()).trim();
    const diffHasOverride = (await reviewPanel(page).locator("table.studio-diff").innerText()).includes(marker);
    const confirmDisabled = await page.getByRole("button", { name: "确认发布" }).isDisabled();
    const before = publishCalls.length;
    await page.getByRole("button", { name: "取消，不发布" }).click();
    await reviewPanel(page).waitFor({ state: "detached", timeout: 10000 });
    record(
      "R3-01-cancel-no-write",
      publishCalls.length === before && confirmDisabled && diffHasOverride && /^sha256:[0-9a-f]{64}$/.test(digestBefore),
      `publishPostsDuringCancel=${publishCalls.length - before}; confirmDisabledBeforePreview=${confirmDisabled}; diffShowsOverride=${diffHasOverride}; fullDigestShown=${/^sha256:[0-9a-f]{64}$/.test(digestBefore)}`,
    );
  });

  let handlePath = "";
  await step("R3-02-private-preview", async () => {
    await page.getByRole("button", { name: "审核并发布到本站" }).click();
    await page.getByTestId("candidate-digest").waitFor({ timeout: 15000 });
    const previewResponse = page.waitForResponse((response) => new URL(response.url()).pathname.startsWith("/api/admin/content-preview/"), { timeout: 15000 });
    await page.getByRole("button", { name: "生成私有预览" }).click();
    const response = await previewResponse;
    handlePath = new URL(response.url()).pathname;
    secrets.add(handlePath.split("/").pop());
    const preview = page.locator('section[aria-label="草稿私有预览"]');
    await preview.waitFor({ timeout: 15000 });
    const text = await preview.innerText();
    const liveLinks = await preview.locator(".studio-preview-frame a[href]").count();
    const storage = await page.evaluate(() => JSON.stringify({ ...localStorage }) + JSON.stringify({ ...sessionStorage }));
    const handle = handlePath.split("/").pop();
    await preview.getByRole("button", { name: "390" }).click();
    const frameWidth = (await preview.locator(".studio-preview-frame").boundingBox())?.width ?? 9999;
    await preview.screenshot({ path: path.join(evidenceDir, "005r3-preview-390.png") });
    await page.screenshot({ path: path.join(evidenceDir, "005r3-review-preview.png"), fullPage: true });
    const headers = response.headers();
    const ok =
      response.status() === 200 &&
      text.includes("DRAFT") &&
      text.includes(marker) &&
      liveLinks === 0 &&
      !page.url().includes(handle) &&
      !storage.includes(handle) &&
      (headers["cache-control"] || "").includes("no-store") &&
      frameWidth <= 394;
    record(
      "R3-02-private-preview",
      ok,
      `status=${response.status()}; draftBar=${text.includes("DRAFT")}; showsOverride=${text.includes(marker)}; liveLinks=${liveLinks}; handleInUrl=${page.url().includes(handle)}; handleInStorage=${storage.includes(handle)}; cacheControl=${headers["cache-control"]}; frameWidth390=${Math.round(frameWidth)}`,
    );
  });

  await step("R3-02-preview-not-shareable", async () => {
    const anonContext = await browser.newContext();
    const anon = await anonContext.newPage();
    await anon.goto(`${ADMIN}/`, { waitUntil: "domcontentloaded" });
    const result = await browserFetch(anon, handlePath);
    await anonContext.close();
    const { context: editorContext, page: editorPage } = await openStudio(browser, "editor");
    const foreign = await browserFetch(editorPage, handlePath);
    await editorContext.close();
    record(
      "R3-02-preview-not-shareable",
      [401, 403, 404].includes(result.status) && [403, 404].includes(foreign.status) && !result.body.includes(marker) && !foreign.body.includes(marker),
      `anonymous=${result.status}; otherTenantEditor=${foreign.status}`,
    );
  });

  await step("R3-01-stale-409-reconfirm", async () => {
    const { context: otherContext, page: other } = await openStudio(browser, "platformadmin");
    await openCourse(other);
    await sitePanel(other).locator("label", { hasText: "排序" }).locator("input").fill("7");
    await other.getByRole("button", { name: "保存站点绑定" }).click();
    await other.getByText("站点绑定已更新为草稿").first().waitFor({ timeout: 15000 });
    await otherContext.close();
    const before = publishCalls.length;
    await reviewPanel(page).locator('input[type="checkbox"]').check();
    await page.getByRole("button", { name: "确认发布" }).click();
    await reviewPanel(page).getByText("候选已变化").waitFor({ timeout: 15000 });
    await page.getByTestId("candidate-digest").waitFor({ timeout: 15000 });
    const digestAfter = (await page.getByTestId("candidate-digest").innerText()).trim();
    const checkbox = reviewPanel(page).locator('input[type="checkbox"]');
    const reconfirmRequired = !(await checkbox.isChecked()) && (await checkbox.isDisabled());
    const anon = await publicCourse(browser);
    record(
      "R3-01-stale-409-reconfirm",
      publishCalls.slice(before).join(",") === "409" && digestAfter !== digestBefore && reconfirmRequired && anon.status === 404,
      `publishStatuses=${publishCalls.slice(before).join(",")}; digestChanged=${digestAfter !== digestBefore}; reconfirmRequired=${reconfirmRequired}; anonymousStillHidden=${anon.status === 404}`,
    );
  });

  await step("R3-01-publish-double-click", async () => {
    await page.getByRole("button", { name: "生成私有预览" }).click();
    await page.locator('section[aria-label="草稿私有预览"]').waitFor({ timeout: 15000 });
    await page.waitForFunction(() => {
      const box = document.querySelector('section[aria-label="发布审核"] input[type="checkbox"]');
      return box && !box.hasAttribute("disabled");
    }, null, { timeout: 15000 });
    await reviewPanel(page).locator('input[type="checkbox"]').check();
    const before = publishCalls.length;
    await page.getByRole("button", { name: "确认发布" }).dblclick();
    await page.getByText("已发布到 education").first().waitFor({ timeout: 15000 });
    await page.waitForTimeout(800);
    const statuses = publishCalls.slice(before);
    const anon = await publicCourse(browser);
    let description = "";
    try {
      description = JSON.parse(anon.body).payload?.description || "";
    } catch {
      description = "";
    }
    const publicContext = await browser.newContext({ viewport: { width: 390, height: 844 } });
    const publicPage = await publicContext.newPage();
    await publicPage.goto(`${EDU}/courses/gen-101`, { waitUntil: "networkidle" });
    const publicText = await publicPage.locator("body").innerText();
    await publicPage.screenshot({ path: path.join(evidenceDir, "005r3-public-course.png"), fullPage: true });
    await publicContext.close();
    record(
      "R3-01-publish-double-click",
      statuses.length === 1 && statuses[0] === 200 && anon.status === 200 && description === marker,
      `publishPosts=${statuses.length}; statuses=${statuses.join(",")}; anonymousApi=${anon.status}; overrideLive=${description === marker}; publicPageShowsOverride=${publicText.includes(marker)}`,
    );
  });

  await step("R3-01-proxy-allowlist", async () => {
    const checks = {
      unlistedPath: await browserFetch(page, "/api/admin/sites/education/content/course-gen-101/secret"),
      wrongMethod: await browserFetch(page, "/api/admin/content/conflicts", { method: "DELETE" }),
      encodedSlash: await browserFetch(page, "/api/admin/sites/education/content/a%2Fb/candidate"),
      badHandle: await browserFetch(page, "/api/admin/content-preview/not-a-handle"),
      noCsrf: await browserFetch(page, "/api/admin/sites/education/content/publish", { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" }),
      candidate: await browserFetch(page, "/api/admin/sites/education/content/course-gen-101/candidate?locale=zh-CN"),
    };
    const ok =
      checks.unlistedPath.status === 404 &&
      [404, 405].includes(checks.wrongMethod.status) &&
      checks.encodedSlash.status === 404 &&
      checks.badHandle.status === 404 &&
      checks.noCsrf.status === 403 &&
      checks.candidate.status === 200;
    record("R3-01-proxy-allowlist", ok, Object.entries(checks).map(([key, value]) => `${key}=${value.status}`).join("; "));
  });

  await step("R3-02-conflict-queue-authz", async () => {
    await page.getByRole("button", { name: "冲突队列" }).click();
    await page.waitForLoadState("networkidle");
    const platformText = await page.locator("body").innerText();
    const { context: editorContext, page: editorPage } = await openStudio(browser, "editor");
    const editorHasTab = await editorPage.getByRole("button", { name: "冲突队列" }).count();
    const editorSites = await siteSelect(editorPage).locator("option").allInnerTexts();
    const editorApi = await browserFetch(editorPage, "/api/admin/content/conflicts");
    const csrf = JSON.parse((await browserFetch(editorPage, "/api/csrf")).body).csrfToken;
    secrets.add(csrf);
    const editorPublish = await browserFetch(editorPage, "/api/admin/sites/corporate/content/publish", {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-CSRF-Token": csrf },
      body: JSON.stringify({ entityId: "course-gen-101", locale: "zh-CN", expectedVersion: 1, candidateDigest: "sha256:" + "0".repeat(64) }),
    });
    await editorContext.close();
    record(
      "R3-02-conflict-queue-authz",
      !platformText.includes("仅平台管理员") && editorHasTab === 0 && editorApi.status === 403 && !editorSites.includes("education") && [403, 404].includes(editorPublish.status),
      `platformQueueRendered=${!platformText.includes("仅平台管理员")}; editorTab=${editorHasTab}; editorApi=${editorApi.status}; editorSeesEducation=${editorSites.includes("education")}; editorPublish=${editorPublish.status}`,
    );
    await page.getByRole("button", { name: "课程", exact: true }).click();
  });

  await step("R3-03-slow-site-switch", async () => {
    const slowCorporate = (url) => url.pathname === "/api/admin/content" && url.searchParams.get("siteId") === "corporate";
    await page.route(slowCorporate, async (route) => {
      await new Promise((resolve) => setTimeout(resolve, 2500));
      await route.continue().catch(() => undefined);
    });
    await siteSelect(page).selectOption("corporate");
    await siteSelect(page).selectOption("education");
    await courseRow(page).waitFor({ timeout: 15000 });
    await page.waitForTimeout(3500);
    const stillEducation = (await courseRow(page).count()) > 0 && (await siteSelect(page).inputValue()) === "education";
    await page.unroute(slowCorporate);
    record("R3-03-slow-site-switch", stillEducation, `afterSlowCorporateResponse.educationRowsRemain=${stillEducation}`);
  });

  await adminContext.close();
} catch (error) {
  record("fatal", false, error instanceof Error ? error.message.split("\n")[0] : String(error));
} finally {
  await browser.close();
}

const serialized = JSON.stringify(results, null, 2);
// Same patterns as scripts/scan_evidence.py, so this file never trips the shared evidence gate.
const SENSITIVE = /(state=|nonce=|code=|code_verifier=|access_token=|id_token=|receiptToken|PortalDemo!23|BEGIN (RSA |EC |OPENSSH )?PRIVATE KEY)/i;
const leaked = [...secrets].some((secret) => secret && serialized.includes(secret)) || SENSITIVE.test(serialized);
if (leaked) results.push({ id: "evidence-scan", status: "FAIL", detail: "secret material found in evidence" });
fs.writeFileSync(path.join(evidenceDir, "005r3-e2e-results.json"), JSON.stringify(results, null, 2));
process.exit(results.every((item) => item.status === "PASS_FIXTURE") && results.length >= 10 ? 0 : 1);
