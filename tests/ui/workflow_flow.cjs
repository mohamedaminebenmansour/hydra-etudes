// Click-through of the main path of the workflow (plan phase 2), run by tests/test_workflow.py.
// Usage: node workflow_flow.cjs <base url>. Prints one JSON line with what it saw; exit 1 on error.
const { chromium } = require("playwright");

(async () => {
  const base = process.argv[2];
  const browser = await chromium.launch(process.env.PW_CHROMIUM ? { executablePath: process.env.PW_CHROMIUM } : {});
  const page = await browser.newPage({ viewport: { width: 1300, height: 900 } });
  const errors = [];
  page.on("pageerror", (e) => errors.push(String(e)));
  const seen = {};
  try {
    await page.goto(`${base}/#/projets`);
    await page.waitForSelector("[data-example='demo-conduite']");
    seen.menu = (await page.$$eval("#stepper > li > a", (as) => as.map((a) => a.textContent.trim().split(/\s+/)[0])));
    await page.click("[data-example='demo-conduite']");
    await page.waitForSelector("#wf-identity");
    await page.goto(`${base}/#/p-calcul`);
    await page.click("[data-run='conduite']");
    await page.waitForSelector(".wf-run .kpis", { timeout: 60000 });
    seen.checks = (await page.textContent(".wf-run .kpi.error .value")).trim();
    seen.calculCount = (await page.textContent("a[href='#/p-calcul'] .count")).trim();
    await page.goto(`${base}/#/p-note`);
    await page.waitForSelector(".wf-files a");
    seen.note = await page.$$eval(".wf-files a", (as) => as.map((a) => a.textContent));
    await page.goto(`${base}/#/p-donnees`);
    await page.waitForSelector("#wf-add");
    await page.fill("#wf-add-path", "data.site.cote_tn_m");
    await page.fill("#wf-add-value", "676.4");
    await page.fill("#wf-add-unit", "m NGT");
    await page.click("#wf-add button");
    await page.waitForSelector("tr[data-path='data.site.cote_tn_m']");
    await page.goto(`${base}/#/p-calcul`);
    await page.waitForSelector(".wf-run");
    seen.stale = await page.isVisible("text=Les données ont changé depuis ce calcul");
    await page.goto(`${base}/#/p-dossier`);
    seen.export = await page.getAttribute("a[download][href$='/export']", "href");
    seen.errors = errors;
    console.log(JSON.stringify(seen));
  } catch (e) {
    console.log(JSON.stringify({ ...seen, failure: String(e), errors }));
    process.exitCode = 1;
  } finally {
    await browser.close();
  }
})();
