// RevGuard raw extractor. Runs inside JLCEDA Pro (lceda-pro) via `lceda-pro invoke`.
// NOTE: keep this file pure ASCII: the CLI may decode code files with the system ANSI codepage.
// Returns raw editor data; normalization happens in Python (snapshot.py).
const out = { schema: "revguard.raw/1", warnings: [] };
const warn = (m) => out.warnings.push(String(m));
const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

// A freshly opened (headless) project loads asynchronously: poll until the
// project tree is actually available before reading pages / netlist.
let project = null;
let pageList = [];
let pcbList = [];
const projectDeadline = Date.now() + 30000;
while (Date.now() < projectDeadline) {
  try { project = await eda.dmt_Project.getCurrentProjectInfo(); } catch (e) { project = null; }
  if (project) {
    try {
      pageList = (await eda.dmt_Schematic.getAllSchematicPagesInfo()) || [];
      pcbList = (await eda.dmt_Pcb.getAllPcbsInfo()) || [];
    } catch (e) { pageList = []; pcbList = []; }
    if (pageList.length || pcbList.length) break;
  }
  try { await eda.dmt_Project.waitForReady(); } catch (e) {}
  await sleep(500);
}
project = project || {};
if (!project.uuid && !project.friendlyName && !project.name) {
  warn("project tree not loaded after 30s");
}
out.project = {
  name: project.friendlyName || project.name || "",
  uuid: project.uuid || "",
  description: project.description || "",
};

const pages = pageList;
const pcbs = pcbList;

out.schematic = {
  pages: pages.map((p) => ({ uuid: p.uuid, name: p.name })),
  canvasComponents: [],
  netlist: null,
  drc: null,
  drcError: null,
};

for (const pg of pages) {
  try {
    const tab = await eda.dmt_EditorControl.openDocument(pg.uuid);
    if (tab) {
      await eda.dmt_EditorControl.activateDocument(tab);
      await eda.dmt_EditorControl.waitForDocumentReady(tab, 20000);
    }
    const comps = await eda.sch_PrimitiveComponent.getAll();
    for (const c of comps) {
      out.schematic.canvasComponents.push({
        page: pg.name,
        designator: c.designator || "",
        name: c.name || "",
        componentType: c.componentType || "",
        primitiveId: c.primitiveId || "",
        x: c.x, y: c.y, rotation: c.rotation, mirror: c.mirror,
        device: c.component ? (c.component.name || "") : "",
        deviceUuid: c.component ? (c.component.uuid || "") : "",
        footprint: c.footprint ? (c.footprint.name || "") : "",
        supplierId: c.supplierId || "",
        manufacturer: c.manufacturer || "",
        manufacturerId: c.manufacturerId || "",
        uniqueId: c.uniqueId || "",
        addIntoBom: c.addIntoBom,
        addIntoPcb: c.addIntoPcb,
      });
    }
  } catch (e) {
    warn("schematic page " + (pg.name || pg.uuid) + ": " + ((e && e.message) || e));
  }
}

try {
  out.schematic.netlist = await eda.sch_Netlist.getNetlist();
} catch (e) {
  warn("netlist: " + ((e && e.message) || e));
}

try {
  out.schematic.drc = await eda.sch_Drc.check(true, false, true);
} catch (e) {
  out.schematic.drcError = String((e && e.message) || e);
  warn("sch drc: " + out.schematic.drcError);
}

out.pcb = {
  pcbs: pcbs.map((p) => ({ uuid: p.uuid, name: p.name })),
  components: [],
  drc: null,
  drcError: null,
};

if (pcbs.length) {
  try {
    const tab2 = await eda.dmt_EditorControl.openDocument(pcbs[0].uuid);
    if (tab2) {
      await eda.dmt_EditorControl.activateDocument(tab2);
      await eda.dmt_EditorControl.waitForDocumentReady(tab2, 20000);
    }
    const comps = await eda.pcb_PrimitiveComponent.getAll();
    for (const c of comps) {
      const dev = c.component && typeof c.component === "object" ? (c.component.uuid && typeof c.component.uuid === "object" ? c.component.uuid : c.component) : {};
      const fp = c.footprint && typeof c.footprint === "object" ? c.footprint : {};
      out.pcb.components.push({
        designator: c.designator || "",
        primitiveId: c.primitiveId || "",
        layer: c.layer,
        x: c.x, y: c.y, rotation: c.rotation,
        addIntoBom: c.addIntoBom,
        device: dev.name || "",
        deviceUuid: dev.uuid || "",
        footprint: fp.name || "",
        footprintUuid: fp.uuid || "",
        pads: (c.pads || []).map((p) => ({
          padNumber: p.padNumber != null ? String(p.padNumber) : "",
          net: p.net || "",
        })),
      });
    }
  } catch (e) {
    warn("pcb: " + ((e && e.message) || e));
  }
  try {
    out.pcb.drc = await eda.pcb_Drc.checkDetailed({ includeGroups: false });
  } catch (e) {
    out.pcb.drcError = String((e && e.message) || e);
    warn("pcb drc: " + out.pcb.drcError);
  }
}

return out;
