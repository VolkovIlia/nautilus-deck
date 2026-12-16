import assert from "node:assert/strict";
import { age, connectionHealth } from "../web/src/connection.ts";
assert.equal(age(10000, 300, 8000, 2300), 2000);
assert.equal(age(10000, 300, 80000, 400), 70000);
assert.equal(connectionHealth(true, 7999, true, true, 3000).online, true);
assert.equal(connectionHealth(true, 8000, true, true, 3000).snapshot, false);
assert.equal(connectionHealth(true, 9000, false, true, 9000).online, true);
assert.equal(connectionHealth(true, 15000, false, true, 1000).snapshot, false);
assert.equal(connectionHealth(false, 100, false, true, 10).online, false);
assert.deepEqual(connectionHealth(true, 500, true, true, 13000), {
  online: false,
  snapshot: true,
  stream: false,
});
assert.equal(connectionHealth(true, 50, true, false, 10).online, false);
