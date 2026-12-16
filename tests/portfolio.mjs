import assert from "node:assert/strict";
import {
  cashRows,
  positionResult,
  positionRow,
  portfolioNumber,
} from "../web/src/portfolio.ts";

const position = {
  ticker: "SBER",
  quantity: { units: "-10" },
  averagePositionPrice: { units: "300", currency: "rub" },
  currentPrice: { units: "298", nano: 500000000, currency: "RUB" },
};
assert.equal(positionResult(positionRow(position)), 15);
assert.equal(
  positionResult(positionRow({ ...position, quantity: { units: 10 } })),
  -15,
);
assert.equal(
  positionResult(positionRow({ ...position, currentPrice: {} })),
  null,
);
assert.equal(
  positionResult(positionRow({ ...position, quantity: undefined })),
  null,
);
assert.equal(
  positionResult(
    positionRow({ ...position, currentPrice: { units: 300, currency: "usd" } }),
  ),
  null,
);
assert.equal(portfolioNumber({ units: "0" }), 0);
assert.equal(portfolioNumber({ nano: -500000000 }), -0.5);
for (const missing of [
  null,
  {},
  { units: "NaN" },
  { nano: 1000000000 },
  { units: 1, nano: -1 },
])
  assert.equal(portfolioNumber(missing), null);

assert.equal(cashRows([{ currency: "rub" }], String), "—");
assert.equal(cashRows([{ currency: "rub", units: "0" }], String), "0 RUB");
