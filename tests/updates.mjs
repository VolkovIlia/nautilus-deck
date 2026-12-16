import assert from "node:assert/strict";
import { restoreSnapshot } from "../web/src/updates.ts";

const key = ["a", "b", "c"].map((s) => s.repeat(32)).join(".");
const first = {
  _versions: key,
  audit: [],
  catalogs: [],
  plugins: [],
  strategies: [],
  adapters: [],
  runs: [
    { id: "one", phase: "done" },
    { id: "two", phase: "running", order_log: [{ id: "x", filled: 10 }] },
  ],
};
const next = {
  _versions: key,
  runs: [
    { id: "two", phase: "paused", _reuse: "orders" },
    { id: "one", _reuse: "history" },
  ],
};
const result = restoreSnapshot(structuredClone(next), first);
assert.deepEqual(result.runs, [
  { id: "two", phase: "paused", order_log: first.runs[1].order_log },
  first.runs[0],
]);
assert.equal(result.runs[1], first.runs[0]);
assert.equal(result.audit, first.audit);
assert.equal(restoreSnapshot(structuredClone(next), null), null);
for (const part of ["a", "b", "c"]) {
  assert.equal(
    restoreSnapshot(
      { ...structuredClone(next), _versions: key.replace(part, "d") },
      first,
    ),
    null,
  );
}
assert.equal(
  restoreSnapshot(structuredClone(next), { ...first, runs: [first.runs[0]] }),
  null,
);
assert.equal(
  restoreSnapshot(structuredClone(next), {
    ...first,
    runs: [first.runs[0], { id: "two" }],
  }),
  null,
);
const legacy = { ...first };
delete legacy._versions;
assert.deepEqual(restoreSnapshot(legacy, first), legacy);
assert.equal(restoreSnapshot({ ...legacy, runs: next.runs }, first), null);
assert.equal(restoreSnapshot({ runs: [] }, first), null);
assert.equal(restoreSnapshot({ _versions: "oops", runs: [] }, first), null);
console.log("PASS snapshot reuse, token mismatch and missing base");
