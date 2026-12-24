// Demo mutation: change the supplier part of R1 (a bad BOM edit that must be caught).
const out = { schema: "revguard.mutation/1", op: "sch.changeSupplier", ok: false, steps: [] };
const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
try {
  let pages = [];
  const deadline = Date.now() + 30000;
  while (Date.now() < deadline) {
    try { pages = (await eda.dmt_Schematic.getAllSchematicPagesInfo()) || []; } catch (e) { pages = []; }
    if (pages.length) break;
    try { await eda.dmt_Project.waitForReady(); } catch (e) {}
    await sleep(500);
  }
  if (!pages.length) throw new Error("no schematic page");
  const tab = await eda.dmt_EditorControl.openDocument(pages[0].uuid);
  if (tab) {
    await eda.dmt_EditorControl.activateDocument(tab);
    await eda.dmt_EditorControl.waitForDocumentReady(tab, 20000);
  }
  const comps = await eda.sch_PrimitiveComponent.getAll();
  const target = comps.find((c) => c && c.designator === "R1");
  if (!target) throw new Error("component R1 not found");
  out.before = { supplierId: target.supplierId || "", name: target.name || "", manufacturer: target.manufacturer || "" };
  const mod = await eda.sch_PrimitiveComponent.modify(target.primitiveId, { supplierId: "C9999999" });
  out.steps.push("modify supplierId -> " + String(!!mod));
  const after = await eda.sch_PrimitiveComponent.get(target.primitiveId);
  out.after = { supplierId: after && after.supplierId ? after.supplierId : "", name: after && after.name ? after.name : "" };
  await sleep(1200);
  const saved = await eda.sch_Document.save();
  out.steps.push("save -> " + String(saved));
  out.saved = !!saved;
  await sleep(1500);
  const netlist = await eda.sch_Netlist.getNetlist();
  if (Array.isArray(netlist)) {
    for (const entry of netlist) {
      const compsArr = entry && entry.components ? entry.components : [];
      for (const c of compsArr) {
        if (c && c.designator === "R1") out.netlistR1 = { supplierPart: c.supplierPart || "", supplierId: c.supplierId || "", name: c.name || "" };
      }
    }
  }
  out.ok = true;
} catch (e) {
  out.error = String((e && e.stack) || (e && e.message) || e);
}
return out;
