import { test, expect } from "vitest";
import { Networks, Transaction } from "@stellar/stellar-sdk/base";
import { key } from "./domain";
import { quoteSwap, swapQuery } from "./swap";
const a = key().publicKey(),
  issuer = key().publicKey();
const asset = {
  asset_type: "credit_alphanum4",
  asset_code: "DEMO",
  asset_issuer: issuer,
};
const input = {
  sell: "DEMO:" + issuer,
  buy: "native",
  amount: "1",
  receive: false,
  slippage: "1",
};
const credit = {
  ...asset,
  balance: "10",
  limit: "12",
  selling_liabilities: "2",
  buying_liabilities: "1",
  is_authorized: true,
};
const native = {
  asset_type: "native",
  balance: "5",
  buying_liabilities: "0",
  selling_liabilities: "0",
};
const snapshot = {
  sequence: "8",
  subentry_count: 1,
  num_sponsoring: 0,
  num_sponsored: 0,
  balances: [native, credit],
};
const route = {
  source_asset_type: asset.asset_type,
  source_asset_code: "DEMO",
  source_asset_issuer: issuer,
  source_amount: "1",
  destination_asset_type: "native",
  destination_amount: "1.0000001",
  path: [],
};
test("best strict send, bound rounds up and preserves intermediate issuers", () => {
  const q = quoteSwap(a, input, snapshot, 5000000n, [
    { ...route, destination_amount: "0.6" },
    { ...route, path: [{ ...asset, asset_code: "EUR" }] },
  ]);
  expect(q.received).toBe("1.0000001");
  const tx = new Transaction(q.raw, Networks.TESTNET);
  expect(tx.operations[0]).toMatchObject({
    type: "pathPaymentStrictSend",
    sendAmount: "1.0000000",
    destMin: "0.9900001",
    destination: a,
    path: [{ code: "EUR", issuer }],
  });
  expect(tx.sequence).toBe("9");
  expect(swapQuery(input)).toContain("destination_assets=native");
});
test("best strict receive, maximum rounds down", () => {
  const request = { ...input, receive: true };
  const best = {
    ...route,
    source_amount: "1.0000001",
    destination_amount: "1",
  };
  const q = quoteSwap(a, request, snapshot, 5000000n, [
    best,
    { ...best, source_amount: "2" },
  ]);
  expect(new Transaction(q.raw, Networks.TESTNET).operations[0]).toMatchObject({
    type: "pathPaymentStrictReceive",
    sendMax: "1.0100001",
    destAmount: "1.0000000",
    destination: a,
  });
  expect(swapQuery(request)).toContain("source_assets=DEMO%3A" + issuer);
});
test("reject no path, wrong issuer, amount, slippage and locked funds", () => {
  for (const routes of [
    [],
    [{ ...route, source_asset_issuer: a }],
    [{ ...route, source_amount: "2" }],
  ])
    expect(() => quoteSwap(a, input, snapshot, 5000000n, routes)).toThrow();
  for (const slippage of ["100", "1.111", "-1", "NaN"])
    expect(() => swapQuery({ ...input, slippage })).toThrow();
  expect(() =>
    quoteSwap(
      a,
      input,
      {
        ...snapshot,
        balances: [native, { ...credit, selling_liabilities: "9.1" }],
      },
      5000000n,
      [route],
    ),
  ).toThrow(/Недостаточно/);
});
test("native selling accounts for reserve and destination liabilities", () => {
  const request = { ...input, sell: input.buy, buy: input.sell };
  const reverse = {
    source_asset_type: "native",
    source_amount: "1",
    destination_asset_type: asset.asset_type,
    destination_asset_code: "DEMO",
    destination_asset_issuer: issuer,
    destination_amount: "1",
    path: [],
  };
  expect(() =>
    quoteSwap(
      a,
      request,
      { ...snapshot, balances: [{ ...native, balance: "2.5" }, credit] },
      5000000n,
      [reverse],
    ),
  ).toThrow(/резерва/);
  expect(() =>
    quoteSwap(a, request, snapshot, 5000000n, [
      { ...reverse, destination_amount: "1.1" },
    ]),
  ).toThrow(/места/);
});
test("issuer swaps its own asset without a trustline", () => {
  const quote = quoteSwap(
    a,
    { ...input, sell: "DEMO:" + a },
    { ...snapshot, balances: [native] },
    5000000n,
    [{ ...route, source_asset_issuer: a }],
  );
  expect(
    new Transaction(quote.raw, Networks.TESTNET).operations[0],
  ).toMatchObject({
    type: "pathPaymentStrictSend",
    sendAsset: { code: "DEMO", issuer: a },
  });
});
