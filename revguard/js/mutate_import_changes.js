// Demo mutation: re-sync the PCB netlist with the schematic ("import changes").
// Opens the PCB document, force-imports schematic changes, saves, and reads back pad nets.
const out = { schema: "revguard.mutation/1", op: "pcb.importChanges", ok: false, steps: [], readback: null };
const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
try {
  let pcbs = [];
  const deadline = Date.now() + 30000;
  while (Date.now() < deadline) {
    try { pcbs = (await eda.dmt_Pcb.getAllPcbsInfo()) || []; } catch (e) { pcbs = []; }
    if (pcbs.length) break;
    try { await eda.dmt_Project.waitForReady(); } catch (e) {}
    await sleep(500);
  }
  if (!pcbs.length) throw new Error("no pcb in project");
  const tab = await eda.dmt_EditorControl.openDocument(pcbs[0].uuid);
  if (!tab) throw new Error("open pcb failed");
  await eda.dmt_EditorControl.activateDocument(tab);
  if (!(await eda.dmt_EditorControl.waitForDocumentReady(tab, 20000))) throw new Error("pcb not ready");
  out.steps.push("pcb opened");
  const imported = await eda.pcb_Document.importChanges(undefined, true);
  out.steps.push("importChanges -> " + String(imported));
  out.importChanges = !!imported;
  await sleep(1200);
  const saved = await eda.pcb_Document.save();
  out.steps.push("save -> " + String(saved));
  out.saved = !!saved;
  await sleep(800);
  const comps = await eda.pcb_PrimitiveComponent.getAll();
  const rb = {};
  for (const c of comps) {
    if (!c || !["D2", "R5", "R1", "R2"].includes(c.designator)) continue;
    rb[c.designator] = (c.pads || []).map((p) => ({
      padNumber: p.padNumber != null ? String(p.padNumber) : "",
      net: p.net || "",
    }));
  }
  out.readback = rb;
  out.ok = true;
} catch (e) {
  out.error = String((e && e.stack) || (e && e.message) || e);
}
return out;
