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
