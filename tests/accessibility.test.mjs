import test from "node:test";
import assert from "node:assert/strict";
import { runAccessibilityAudit } from "../tools/audit_accessibility.mjs";

test("accessibility audit verifies WCAG AA contrast and form label bindings", () => {
  const audit = runAccessibilityAudit();
  assert.equal(audit.overallPass, true, "All accessibility and contrast checks must pass");
  
  for (const c of audit.contrast) {
    assert.ok(c.contrast >= c.threshold, `${c.theme} ${c.role} contrast ${c.contrast} must be >= ${c.threshold}`);
  }

  for (const f of audit.formControls) {
    assert.equal(f.pass, true, `Form input #${f.inputId} must have an associated label`);
  }

  for (const l of audit.landmarks) {
    assert.equal(l.pass, true, `Landmark ${l.name} must be present`);
  }
});
