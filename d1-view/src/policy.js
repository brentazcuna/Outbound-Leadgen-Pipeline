// Which cells a human may edit on this page. Everything not listed is
// read-only, and that is the default for any tab added to D1 later.
//
// The list follows field ownership in .claude/skills/breaker-triage/SKILL.md:
// `Reviewer_*` belongs to the verifier, `Posted_*` to the poster,
// `Comment_Status` to scoring/generation/sync. A human column is one the
// pipeline never writes. The two pipeline-owned columns allowed below are the
// documented manual paths, and each is narrowed to the values those paths use.
//
// Deliberately read-only:
//   - Comment_Review_Queue `Posted_*`: hand-writing over a posted row is how
//     the 2026-08-08 cap overshoot happened. Repair those rows by triage, not
//     from a web form.
//   - Config, Do_Not_Comment, Accounts: BLOCKED Config keys move only by a
//     deliberate hand edit in the sheet. These tabs stay in Sheets for now.
//
// `values`: when set, the only strings the cell may be set to.

export const EDITABLE = {
  "Scored Posts": {
    // Flipping to TRUE appends an Engagement Log row, standing in for the
    // sheet's Apps Script onEdit trigger. See grid.js actionedAppend.
    Actioned: { values: ["TRUE", "FALSE", ""] },
    // The manual Rejected reset: blank or Not_Queued makes the post eligible
    // for regeneration next cycle.
    Comment_Status: { values: ["", "Not_Queued"] },
  },
  Comment_Review_Queue: {
    Human_Review_Notes: {},
  },
  "Engagement Log": {
    Comment_Draft: {},
    Comment_Final: {},
    Derek_Feedback: {},
    Connection_Sent_Date: {},
    Connected_Date: {},
    Reply_Date: {},
    Current_Status: {},
    SOC_Handoff_Date: {},
    Notes: {},
    Strategy_Note: {},
  },
};

export const MAX_CELL_CHARS = 50000; // the Sheets per-cell limit

export function editRule(tab, col) {
  const cols = Object.prototype.hasOwnProperty.call(EDITABLE, tab) ? EDITABLE[tab] : null;
  if (!cols || !Object.prototype.hasOwnProperty.call(cols, col)) return null;
  return cols[col];
}

// Why a value may not be written, or "" when it may.
export function valueProblem(rule, value) {
  if (typeof value !== "string") return "value must be a string";
  if (value.length > MAX_CELL_CHARS) return `value is longer than ${MAX_CELL_CHARS} characters`;
  // The D1 store evaluates no formulas, so "=..." would be stored as text and
  // read back as text, unlike Sheets. Refused, as d1_tab.py append refuses it.
  if (value.startsWith("=")) return "a value may not start with '=' (formulas are not evaluated in D1)";
  if (rule.values && !rule.values.includes(value)) {
    return `allowed values: ${rule.values.map((v) => (v === "" ? "(blank)" : v)).join(", ")}`;
  }
  return "";
}

export function editableColumns(tab) {
  return Object.prototype.hasOwnProperty.call(EDITABLE, tab) ? EDITABLE[tab] : {};
}

// ------------------------------------------------------------ routing
//
// A tab is editable here only if the pipeline writes it in D1, i.e. it is in
// the D1_TABS repo variable (passed to this Worker by deploy-d1-view.yml).
// Any other tab in D1 is a SNAPSHOT (d1_tab.py copy-all, 2026-11-24): the
// pipeline still writes it in Google Sheets, so an edit to the D1 copy would
// never be read and would be lost on the next copy-all refresh. Snapshots
// are read-only here.
//
// Same parsing as src/sheets._d1_tabs: comma-separated, names trimmed, blanks
// dropped. FAILS CLOSED: D1_TABS unset or empty means no tab is editable.
//
// The Worker reads D1_TABS only at deploy time. After changing the repo
// variable, redeploy this page. Routing a tab without redeploying leaves it
// read-only here (safe). Un-routing a tab without redeploying would leave a
// now-stale copy editable, so redeploy straight after un-routing.

export const ENGAGEMENT_LOG = "Engagement Log";

export function routedTabs(env) {
  const raw = env && env.D1_TABS != null ? String(env.D1_TABS) : "";
  return new Set(raw.split(",").map((t) => t.trim()).filter(Boolean));
}

export function isRouted(routed, tab) {
  return routed instanceof Set && routed.has(tab);
}

// The columns the page should offer on this tab, given routing. Actioned on
// Scored Posts also needs the Engagement Log routed, because ticking it
// appends a row there (grid.js actionedAppend).
export function editableFor(tab, routed) {
  if (!isRouted(routed, tab)) return {};
  const cols = { ...editableColumns(tab) };
  if (tab === "Scored Posts" && !isRouted(routed, ENGAGEMENT_LOG)) delete cols.Actioned;
  return cols;
}
