import { test, expect } from "vitest";
import { payment, key, review, sign } from "./domain";
import { seal, openBox } from "./vault";
import { readFileSync } from "node:fs";
test("authenticated backup", async () => {
  const k = key(),
    pass = "temporary passphrase",
    box = await seal(k, pass, "backup");
  expect(box).not.toContain(k.secret());
  expect((await openBox(box, pass, "backup")).publicKey()).toBe(k.publicKey());
  for (const args of [
    [box, pass + "!"],
    [box.replace(k.publicKey(), key().publicKey()), pass],
    [box.slice(1), pass],
  ])
    await expect(openBox(args[0], args[1], "backup")).rejects.toThrow();
});
test("exact canonical payment only", () => {
  const k = key(),
    a = k.publicKey(),
    b = key().publicKey();
  const raw = payment(a, "12", b, "0.0000001");
  expect(review(raw, a).amount).toBe("0.0000001");
  expect(() => review(sign(raw, k), a)).toThrow();
  expect(() => review(raw, b)).toThrow();
  for (const amount of ["0", "-1", "1e3", "0.00000001"])
    expect(() => payment(a, "1", b, amount)).toThrow();
  expect(() => payment(a, "1", "bad", "1")).toThrow();
});
test("UI depends on wallet only", () => {
  expect(readFileSync("src/routes/+page.svelte", "utf8")).not.toMatch(
    /stellar-sdk|vault|localStorage|postMessage|{@html/,
  );
});
test("reject account merge and expired payment", async () => {
  const { Account, Operation, Networks, TransactionBuilder } =
    await import("@stellar/stellar-sdk/base");
  const a = key().publicKey(),
    b = key().publicKey();
  const merge = new TransactionBuilder(new Account(a, "1"), {
    fee: "100",
    networkPassphrase: Networks.TESTNET,
  })
    .addOperation(Operation.accountMerge({ destination: b }))
    .setTimeout(60)
    .build();
  expect(() => review(merge.toXDR(), a)).toThrow();
  expect(() => review(payment(a, "1", b, "1", 1), a)).toThrow();
});
import { prepare, describe } from "./domain";
test("credit asset, exact reserve and trustline limits", () => {
  const k = key(),
    a = k.publicKey(),
    to = key().publicKey(),
    issuer = key().publicKey();
  const line = {
    asset_type: "credit_alphanum4",
    asset_code: "USD",
    asset_issuer: issuer,
    balance: "3",
    selling_liabilities: "1",
    buying_liabilities: "1",
    limit: "6",
    is_authorized: true,
  };
  const native = {
    asset_type: "native",
    balance: "2.5000100",
    selling_liabilities: "1",
    buying_liabilities: "0",
  };
  const from = {
    sequence: "1",
    subentry_count: 1,
    num_sponsoring: 0,
    num_sponsored: 0,
    balances: [native, line],
  };
  const pay = (target = line, amount = "2", memo = "за чай") =>
    prepare(
      a,
      to,
      amount,
      describe(line).id,
      memo,
      from,
      { ...from, balances: [target] },
      5000000n,
    );
  const raw = pay();
  for (const amount of ["0,00002", "0.00002"]) {
    const self = prepare(
      a,
      a,
      amount,
      describe(line).id,
      "",
      from,
      from,
      5000000n,
    );
    expect(review(self, a)).toMatchObject({ amount: "0.0000200", to: a });
    expect(sign(self, k)).not.toBe(self);
  }
  expect(review(raw, a)).toMatchObject({ issuer, code: "USD", memo: "за чай" });
  expect(sign(raw, k)).not.toBe(raw);
  expect(() => pay({ ...line, asset_issuer: key().publicKey() })).toThrow(
    /доверия/,
  );
  expect(() => pay({ ...line, is_authorized: false })).toThrow(/доверия/);
  expect(() => pay({ ...line, limit: "5.9999999" })).toThrow(/лимит/);
  expect(() => pay(line, "2.0000001")).toThrow(/токенов/);
  expect(() => pay(line, "1", "я".repeat(15))).toThrow(/Memo/);
  native.balance = "2.5000099";
  expect(() => pay()).toThrow(/XLM/);
});
import { movements } from "./domain";
test("history counts only payments involving the selected account", () => {
  const a = key().publicKey(),
    b = key().publicKey(),
    raw = payment(a, "1", b, "10");
  expect(movements(raw, a)[0]).toMatchObject({
    direction: "out",
    counterparty: b,
    code: "XLM",
  });
  expect(movements(raw, b)[0]).toMatchObject({
    direction: "in",
    counterparty: a,
    code: "XLM",
  });
  expect(movements(raw, key().publicKey())).toEqual([]);
  expect(movements("unknown", a)).toEqual([]);
});
