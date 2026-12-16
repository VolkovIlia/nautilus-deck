import assert from "node:assert/strict";
import { executions } from "../web/src/executions.ts";
const a = {
  kind: "OrderFilled",
  trade_id: "a",
  last_qty: "10",
  last_px: "271.01",
  currency: "RUB",
  commission: "1.21 RUB",
};
const b = {
  ...a,
  trade_id: "b",
  last_qty: "20",
  last_px: "275.09",
  commission: "2.08 RUB",
};
const order = { side: "BUY", filled: "30", events: [a, b] };
const summary = (patch = {}, broker = false) =>
  executions({ ...order, ...patch }, "RUB", broker);
assert.equal(summary().gross, "8211.90");
assert.equal(summary().fees, "3.29");
assert.equal(summary().cash, "-8215.19");
assert.equal(summary({ side: "SELL" }).cash, "8208.61");
assert.equal(summary({}, true).cash, null);
for (const state of [
  "missing",
  "conflict",
  "unknown",
  "provisional",
  "final",
]) {
  const events = [a, b].map((e) => ({
    ...e,
    journal_fee: {
      state,
      amount: ["provisional", "final"].includes(state) ? "1.23 RUB" : null,
    },
  }));
  const result = summary({ events }, true);
  assert.equal(result.cash, state === "final" ? "-8214.36" : null);
  assert.equal(
    result.fees,
    ["final", "provisional"].includes(state) ? "2.46" : null,
  );
}
for (const patch of [
  { filled: "10" },
  { events: [a, { ...b, trade_id: "a" }] },
  { events: [a, { ...b, currency: "USD" }] },
]) {
  assert.equal(summary(patch).gross, null);
  assert.equal(summary(patch).cash, null);
}
for (const commission of [null, "None", "0.01 USD", "NaN RUB", ""]) {
  assert.equal(summary({ events: [a, { ...b, commission }] }).fees, null);
}
assert.equal(
  summary({ events: [a, { ...b, commission: "0.00 RUB" }] }).fees,
  "1.21",
);
assert.equal(
  summary({ events: [{ ...a, last_px: "123456789123456.78" }, b] }).gross,
  "1234567891240069.60",
);
console.log("PASS exact fill totals and fee authority");

import { tradePreview } from "../web/src/executions.ts";
const run={units:"40",lot_size:10,price_step:"0.0005",risk:{order:100,position:100}}
const buy=tradePreview(run,"buy","",10,"290,0025")
assert.equal(buy.gross,"2900.025")
assert.equal(buy.after,50)
assert.equal(buy.error,"")
for(const [qty,price] of [[11,"290"],[10,"0"],[10,"299.0001"],[70,"300"],[10,"-290"],[0,"0.01"]]){
  assert.ok(tradePreview(run,"buy","",qty,price).error)
}
assert.equal(tradePreview(run,"close","",10,"299.01").gross,"11960.40")
assert.ok(tradePreview(run,"sell","",50,"299.01").error)
const open={...run,orders:[{id:"A"}],order_log:[{id:"A",closed:false,side:"BUY",remaining:"60",qty:"100"}]}
assert.ok(tradePreview(open,"sell","",10,"300").error)
assert.equal(tradePreview(open,"replace","A",10,"299.01").gross,"17940.60")
assert.ok(tradePreview(open,"replace","B",10,"299.01").error)
