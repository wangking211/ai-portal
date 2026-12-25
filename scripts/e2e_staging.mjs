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
const token = process.env.AI_PORTAL_STAGING_ACCESS_TOKEN || "";
const results = [];

function record(id, status, detail) {
  results.push({ id, status, detail });
  console.log(`${id} ${status} ${detail}`);
}

const browser = await chromium.launch({
  args: [
    "--host-resolver-rules=MAP *.portal.test 127.0.0.1",
    "--proxy-server=direct://",
    "--proxy-bypass-list=*",
  ],
});

try {
  const denied = await browser.newContext();
  const deniedPage = await denied.newPage();
  const deniedResponse = await deniedPage.goto("http://www.portal.test:3010/", { waitUntil: "domcontentloaded" });
  const deniedStatus = deniedResponse ? deniedResponse.status() : 0;
  const deniedRobots = deniedResponse ? deniedResponse.headers()["x-robots-tag"] || "" : "";
  await denied.close();

  const allowed = await browser.newContext({
    extraHTTPHeaders: { "X-Portal-Staging-Token": token },
  });
  const allowedPage = await allowed.newPage();
  const allowedResponse = await allowedPage.goto("http://www.portal.test:3010/", { waitUntil: "networkidle" });
  const allowedStatus = allowedResponse ? allowedResponse.status() : 0;
  const allowedRobots = allowedResponse ? allowedResponse.headers()["x-robots-tag"] || "" : "";
  const robots = await allowedPage.evaluate(async () => {
    const response = await fetch("/robots.txt");
    return { status: response.status, body: await response.text(), robots: response.headers.get("x-robots-tag") || "" };
  });
  await allowed.close();

  const allowedGateOpen = allowedStatus === 200 || allowedStatus === 404;
  const contentAvailable = allowedStatus === 200;
  record(
    "staging-access-noindex",
    deniedStatus === 401 && deniedRobots.includes("noindex") && allowedGateOpen && allowedRobots.includes("noindex") && robots.status === 200 && robots.body.includes("Disallow: /")
      ? "PASS"
      : "FAIL",
    `denied=${deniedStatus}; deniedRobots=${deniedRobots}; allowed=${allowedStatus}; allowedRobots=${allowedRobots}; robots=${robots.status}; robotsDisallow=${robots.body.includes("Disallow: /")}; contentAvailable=${contentAvailable}`,
  );
} catch (error) {
  record("staging-e2e", "FAIL", String(error));
} finally {
  await browser.close();
  fs.writeFileSync(path.join(evidenceDir, "003b-staging-results.json"), JSON.stringify(results, null, 2));
}

if (!results.length || results.some((item) => item.status !== "PASS")) {
  process.exit(1);
}
