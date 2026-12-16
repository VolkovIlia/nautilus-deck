import assert from "node:assert/strict";
import { unconfirmedCommands } from "../web/src/unconfirmed.ts";

const first = "d89b8374-753a-4a26-a104-e21da35ef502";
const second = "bb95c918-5254-41eb-8aa4-79c55438b41e";
let value = JSON.stringify([first, first, 3, null, "not a command"]);
const storage = {
  getItem: () => value,
  setItem: (_, data) => (value = data),
  removeItem: () => (value = null),
};
Object.defineProperty(globalThis, "sessionStorage", { configurable: true, value: storage });
const initial = unconfirmedCommands();
assert.deepEqual(initial.list(), [first]);
initial.begin(second);
assert.deepEqual(unconfirmedCommands().list(), [second, first]);
initial.forget(first);
assert.deepEqual(unconfirmedCommands().list(), [second]);
initial.forget(second);
assert.equal(value, null);

value = "{";
assert.deepEqual(unconfirmedCommands().list(), []);
Object.defineProperty(globalThis, "sessionStorage", {
  get() {
    throw new Error("storage disabled");
  },
});
const privateTab = unconfirmedCommands();
privateTab.begin(first);
assert.deepEqual(privateTab.list(), [first]);
privateTab.forget(first);
assert.deepEqual(privateTab.list(), []);
