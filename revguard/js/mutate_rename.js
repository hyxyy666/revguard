// Demo mutation: rename designator R1 -> R99 (a reference change that must be caught).
const out = { schema: "revguard.mutation/1", op: "sch.rename", ok: false, steps: [] };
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
  out.before = { designator: target.designator, name: target.name || "" };
  const mod = await eda.sch_PrimitiveComponent.modify(target.primitiveId, { designator: "R99" });
  out.steps.push("modify designator -> " + String(!!mod));
  const after = await eda.sch_PrimitiveComponent.get(target.primitiveId);
  out.after = { designator: after && after.designator ? after.designator : "" };
  await sleep(1200);
  const saved = await eda.sch_Document.save();
  out.steps.push("save -> " + String(saved));
  out.saved = !!saved;
  out.ok = true;
} catch (e) {
  out.error = String((e && e.stack) || (e && e.message) || e);
}
return out;
