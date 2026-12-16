import assert from "node:assert/strict";
import { matchLevels, priceLines } from "../web/src/depth.ts";

const book = {
  consistent: true,
  bids: [
    { decimal: "315.4", quantity: "80" },
    { decimal: "315.399999999", quantity: "160" },
  ],
  asks: [{ decimal: "315.41", quantity: "40" }],
};
const order = {
  id: "robot",
  side: "BUY",
  price: "315.400000000",
  closed: false,
};
const node = {
  connection: "bank",
  mode: "Sandbox",
  account: "222",
  strategy: { symbol: "SBER" },
  order_log: [order],
};
const variants = [
  { account: "111" },
  { connection: "unrelated" },
  { mode: "Live" },
  { mode: "Training" },
  { mode: "Paper" },
  { venue: "XNYS" },
  { strategy: { symbol: "GAZP" } },
  { order_log: [{ ...order, closed: true }] },
];
const nodes = variants.map((changes) => ({ ...node, ...changes }));
const match = (input, list) =>
  matchLevels(input, list, "SBER", "bank", "222", "Sandbox");
assert.equal(match(book, nodes).orders.length, 0);
const { orders, rows } = match(book, [node, ...nodes]);
assert.equal(orders.length, 1);
assert.deepEqual(
  rows.map((row) => row.map((c) => c.highlight)),
  [
    [true, false],
    [false, false],
  ],
);
assert.deepEqual(
  rows.map((row) => row.map((c) => c.width)),
  [
    [50, 25],
    [100, 0],
  ],
);
assert.equal(match({ ...book, consistent: false }, [node]).orders[0].level, -1);
const mixed = {
  ...node,
  order_log: [
    { ...order, price: "315.399999999" },
    { ...order, side: "SELL", price: "315.41" },
    { ...order, side: "SELL", price: "315.40" },
    { ...order, price: "315.400000001" },
  ],
};
assert.deepEqual(
  match(book, [mixed]).orders.map((o) => o.level),
  [1, 0, -1, -1],
);

assert.deepEqual(JSON.parse(priceLines([...orders, ...orders])), [
  { price: "315.4", side: "BUY", count: 2 },
]);
assert.equal(
  priceLines(match(book, [{ ...node, phase: "stale" }]).orders),
  "[]",
);
