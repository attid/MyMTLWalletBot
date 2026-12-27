import { expect, test, vi, afterEach } from "vitest";
import { Networks, Transaction } from "@stellar/stellar-sdk/base";
import { key } from "./domain";
import { buildOrder, currentOrder, orders, ratio } from "./orders";
const a = key().publicKey(),
  issuer = key().publicKey();
const selling = {
  asset_type: "credit_alphanum4",
  asset_code: "DEMO",
  asset_issuer: issuer,
};
const native = {
  asset_type: "native",
  balance: "3",
  selling_liabilities: "0",
  buying_liabilities: "0",
};
const credit = {
  ...selling,
  balance: "10",
  selling_liabilities: "9",
  buying_liabilities: "0",
  is_authorized: true,
  limit: "20",
};
const snap = {
  sequence: "15",
  subentry_count: 2,
  num_sponsoring: 0,
  num_sponsored: 0,
  balances: [credit, native],
};
const previous = {
  sell: "DEMO:" + issuer,
  buy: "native",
  amount: "9.0000000",
  price: "1/3",
  id: "9007199254740993",
  ledger: 27,
};
const input = {
  sell: previous.sell,
  buy: previous.buy,
  amount: "1",
  price: "1,25",
  cancel: false,
};
const record = {
  id: previous.id,
  seller: a,
  amount: previous.amount,
  price_r: { n: 1, d: 3 },
  selling,
  buying: { asset_type: "native" },
  last_modified_ledger: 27,
};
afterEach(() => vi.unstubAllGlobals());
test("exact rational prices and protocol bounds", () => {
  expect(ratio("1,2500000")).toEqual({ n: 5, d: 4 });
  expect(ratio("14/6")).toEqual({ n: 7, d: 3 });
  for (const price of ["0", "1/0", "-1", "1e3", "0.0000000001", "2147483648"])
    expect(() => ratio(price)).toThrow();
});
test("create, update and cancel preserve offer ID and amount", () => {
  for (const [values, id, amount] of [
    [input, "0", "1.0000000"],
    [{ ...input, previous, amount: "10" }, previous.id, "10.0000000"],
    [{ ...input, previous, cancel: true }, previous.id, "0.0000000"],
  ] as const) {
    const draft = buildOrder(a, values, snap, 5000000n);
    const tx = new Transaction(draft.raw, Networks.TESTNET);
    expect(tx.operations[0]).toMatchObject({
      type: "manageSellOffer",
      offerId: id,
      amount,
    });
    expect(tx.sequence).toBe("16");
    expect(tx.signatures.length).toBe(0);
  }
});
test("validate reserve, available funds, zero amount and unchanged edits", () => {
  for (const values of [
    { ...input, amount: "2" },
    { ...input, amount: "0" },
    { ...input, previous, ...previous },
    { ...input, cancel: true },
    { ...input, buy: input.sell },
  ])
    expect(() => buildOrder(a, values, snap, 5000000n)).toThrow();
  expect(() => buildOrder(a, input, snap, 6000000n)).toThrow(/резерва/);
});
test("reject foreign, partially filled or removed orders before signing", async () => {
  const mock = vi
    .fn()
    .mockResolvedValueOnce(Response.json({ _embedded: { records: [record] } }))
    .mockResolvedValueOnce(Response.json(record))
    .mockResolvedValueOnce(Response.json({ ...record, seller: issuer }))
    .mockResolvedValueOnce(Response.json({ ...record, amount: "8.0000000" }))
    .mockResolvedValueOnce(new Response("", { status: 404 }));
  vi.stubGlobal("fetch", mock);
  expect((await orders(a)).items).toEqual([previous]);
  await currentOrder(a, previous);
  await expect(currentOrder(a, previous)).rejects.toThrow();
  await expect(currentOrder(a, previous)).rejects.toThrow(/изменился/);
  await expect(currentOrder(a, previous)).rejects.toThrow(/исполнен/);
});
test("issuer sells its own asset without a balance line", () => {
  const draft = buildOrder(a, { ...input, sell: "OWN:" + a }, snap, 5000000n);
  const tx = new Transaction(draft.raw, Networks.TESTNET);
  expect(tx.operations[0]).toMatchObject({
    type: "manageSellOffer",
    selling: { code: "OWN", issuer: a },
  });
});
