import { expect, test } from "vitest";
import { Networks, Transaction } from "@stellar/stellar-sdk/base";
import { key } from "./domain";
import { buildTrust } from "./trust";
const a = key().publicKey(),
  issuer = key().publicKey();
const native = {
  asset_type: "native",
  balance: "2",
  selling_liabilities: "0",
  buying_liabilities: "0",
};
const line = {
  ...native,
  asset_type: "credit_alphanum4",
  asset_code: "DEMO",
  asset_issuer: issuer,
  balance: "0",
};
const snapshot = {
  balances: [native, line],
  subentry_count: 1,
  num_sponsoring: 0,
  num_sponsored: 0,
  sequence: "8",
};
test("opening distinguishes issuers, reserves XLM and includes the fee", () => {
  const other = key().publicKey();
  const open = (balance: string) =>
    buildTrust(
      a,
      "DEMO",
      other,
      false,
      { ...snapshot, balances: [{ ...native, balance }, line] },
      5000000n,
    );
  expect(() => open("2")).toThrow(/резерва/);
  const tx = new Transaction(open("2.00001").raw, Networks.TESTNET);
  expect(tx.operations).toMatchObject([
    {
      type: "changeTrust",
      line: { issuer: other },
      limit: "922337203685.4775807",
    },
  ]);
  expect(() =>
    buildTrust(a, "DEMO", issuer, false, snapshot, 5000000n),
  ).toThrow(/уже открыта/);
  expect(() => buildTrust(a, "DEMO", a, false, snapshot, 5000000n)).toThrow(
    /собственного/,
  );
});
test("close needs an existing empty line with no liabilities", () => {
  const close = (change = {}) =>
    buildTrust(
      a,
      "DEMO",
      issuer,
      true,
      { ...snapshot, balances: [native, { ...line, ...change }] },
      0n,
    );
  for (const field of ["balance", "selling_liabilities", "buying_liabilities"])
    expect(() => close({ [field]: "0.0000001" })).toThrow(/нулевой|ордера/);
  expect(() => close({ asset_code: "TEST" })).toThrow(/уже закрыта/);
  expect(
    new Transaction(close().raw, Networks.TESTNET).operations,
  ).toMatchObject([{ type: "changeTrust", limit: "0.0000000" }]);
});
