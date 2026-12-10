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
    // phase 4: the 12-chapter note on screen; the synthesis links to the failed step
    await page.waitForSelector(".note-toc [data-ch]");
    seen.chapters = await page.$$eval(".note-toc [data-ch]", (as) => as.length);
    await page.click(".note-toc [data-ch='11']");
    await page.waitForSelector(".note-table tr.ko [data-goto]");
    seen.failedLink = (await page.textContent(".note-table tr.ko [data-goto]")).trim();
    await page.click(".note-table tr.ko [data-goto]");
    await page.waitForSelector(".note-step.ko.flash");
    seen.flashed = (await page.textContent(".note-step.flash .note-head strong")).trim();
    seen.chapterShown = (await page.textContent(".note-body h2")).trim();
    if (process.env.WF_SHOT) await page.screenshot({ path: `${process.env.WF_SHOT}/phase4-note.png` });
    await page.goto(`${base}/#/p-donnees`);
    await page.waitForSelector("#wf-add");
    await page.fill("#wf-add-path", "data.site.cote_tn_m");
    await page.fill("#wf-add-value", "676.4");
    await page.fill("#wf-add-unit", "m NGT");
    await page.click("#wf-add button");
    await page.waitForSelector("tr[data-path='data.site.cote_tn_m']");
    // phase 5: import a survey file in Données
    await page.waitForSelector("#wf-imp-type option[value='points_topo']", { state: "attached" });
    await page.selectOption("#wf-imp-type", "points_topo");
    await page.setInputFiles("#wf-imp-file", { name: "leve.csv", mimeType: "text/csv",
      buffer: Buffer.from("N;X;Y;Z\n1;100;200;50,5\n2;110;200;51\n") });
    await page.click("#wf-import-form button");
    await page.waitForSelector("#wf-import-report .ok-box");
    seen.imported = await page.isVisible("tr[data-path='data.topo.leve_nb_points']");
    await page.goto(`${base}/#/p-calcul`);
    await page.waitForSelector(".wf-run");
    seen.stale = await page.isVisible("text=Les données ont changé depuis ce calcul");
    // catalogue (phase 3): add a brise-charge, edit its form, run it
    await page.goto(`${base}/#/p-ouvrages`);
    await page.waitForSelector("#wf-o-type");
    await page.selectOption("#wf-o-kind", "reservoir");
    await page.selectOption("#wf-o-type", "brise_charge");
    await page.fill("#wf-o-name", "BC");
    await page.click("#wf-add-ouvrage button");
    await page.waitForSelector("[data-ouvrage='bc'] [data-field='H_up_m']");
    seen.formRows = await page.$$eval("[data-ouvrage='bc'] .wf-form tbody tr", (rs) => rs.length);
    await page.fill("[data-ouvrage='bc'] [data-field='H_up_m']", "200");
    await page.press("[data-ouvrage='bc'] [data-field='H_up_m']", "Tab");
    await page.waitForFunction(() => document.querySelector("[data-ouvrage='bc'] [data-field='H_up_m']")
      ?.closest("tr").textContent.includes("saisie"));
    if (process.env.WF_SHOT) await page.screenshot({ path: `${process.env.WF_SHOT}/phase3-ouvrages.png`, fullPage: true });
    await page.goto(`${base}/#/p-calcul`);
    await page.click("[data-run='bc']");
    await page.waitForSelector("[data-ouvrage='bc'] .kpis", { timeout: 60000 });
    seen.bc = (await page.textContent("[data-ouvrage='bc'] .kpi:nth-child(2) .value")).trim();
    // phase 6: the 3D of the brise-charge, its callouts and the panel of a part (opened from a callout)
    await page.goto(`${base}/#/p-plans`);
    await page.waitForSelector(".p3-callouts [data-part]", { timeout: 30000 });
    seen.callouts = await page.$$eval(".p3-callouts ol > li > button", (bs) => bs.map((b) => b.textContent.trim()));
    seen.gauges = await page.$$eval(".p3-gauges li > span:first-child", (ss) => ss.map((s) => s.textContent));
    seen.glb = await page.getAttribute("a[download][href$='scene.glb']", "href");
    if (await page.isVisible(".plans3d-view canvas")) {
      await page.click(".p3-callouts [data-part='water']");
      await page.waitForSelector("#p3-detail h3");
      seen.part = (await page.textContent("#p3-detail h3")).trim();
    }
    await page.goto(`${base}/#/p-dossier`);
    seen.export = await page.getAttribute("a[download][href$='/export']", "href");
    // phase 5: dossier of the mission and an export
    await page.click("#wf-dossier-form button");
    await page.waitForSelector("#wf-dossier-zip", { timeout: 60000 });
    seen.dossier = await page.getAttribute("#wf-dossier-zip", "href");
    await page.click("[data-export='points_topo']");
    await page.waitForSelector("#wf-export-files a");
    seen.exported = await page.$$eval("#wf-export-files a", (as) => as.map((a) => a.textContent));
    if (process.env.WF_SHOT) await page.screenshot({ path: `${process.env.WF_SHOT}/phase5-dossier.png` });
    seen.errors = errors;
    console.log(JSON.stringify(seen));
  } catch (e) {
    console.log(JSON.stringify({ ...seen, failure: String(e), errors }));
    process.exitCode = 1;
  } finally {
    await browser.close();
  }
})();
