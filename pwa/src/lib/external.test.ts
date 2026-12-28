import { expect, test } from "vitest";
import {
  Account,
  Asset,
  Memo,
  Networks,
  Operation,
  Transaction,
  TransactionBuilder,
} from "@stellar/stellar-sdk/base";
import { key } from "./domain";
import { cosign, externalHash, inspectXdr } from "./external";
const payer = key(),
  second = key(),
  dest = key().publicKey(),
  token = new Asset("TEST", dest);
function builder(fee = "100") {
  return new TransactionBuilder(new Account(payer.publicKey(), "88"), {
    fee,
    networkPassphrase: Networks.TESTNET,
  }).setTimeout(180);
}
const payment = Operation.payment({
  destination: dest,
  asset: Asset.native(),
  amount: "0.0000001",
});
test("warn above 0.01 XLM total fee", () => {
  const view = (fee: string) =>
    inspectXdr(
      builder(fee).addOperation(payment).build().toXDR(),
      payer.publicKey(),
    );
  expect(view("100000").highFee).toBe(false);
  expect(view("100001")).toMatchObject({ feeXlm: "0.0100001", highFee: true });
});
test("add a second signature, binding both sources, memo and issuer", () => {
  const tx = builder()
    .addOperation(payment)
    .addOperation(
      Operation.payment({
        source: second.publicKey(),
        asset: token,
        amount: "3",
        destination: dest,
      }),
    )
    .addMemo(Memo.id("9007199254740993"))
    .build();
  tx.sign(payer);
  const raw = tx.toXDR(),
    view = inspectXdr(raw, second.publicKey());
  expect(view.note).toBe("ID 9007199254740993");
  expect(view.fee).toBe("200");
  expect(view.operations.map((op) => op.from)).toEqual([
    payer.publicKey(),
    second.publicKey(),
  ]);
  expect(view.operations[1].lines[0]).toContain(dest);
  const signed = cosign(raw, second);
  expect(externalHash(signed, second.publicKey(), raw)).toBe(view.hash);
  expect(() => cosign(signed, second)).toThrow(/уже подписал/);
  expect(() => externalHash(signed, payer.publicKey(), raw)).toThrow();
  const changed = new Transaction(signed, Networks.TESTNET);
  changed.signatures[0].signature.value[0] ^= 1;
  expect(() =>
    externalHash(changed.toXDR(), second.publicKey(), raw),
  ).toThrow();
});
test("reject the whole envelope if one operation cannot be reviewed", () => {
  const raw = builder()
    .addOperation(payment)
    .addOperation(Operation.accountMerge({ destination: dest }))
    .build()
    .toXDR();
  expect(() => cosign(raw, payer)).toThrow(/accountMerge/);
  expect(() => inspectXdr("invalid", payer.publicKey())).toThrow();
});
test("display exact offers, trust limits, data, route and account creation", () => {
  const tx = builder()
    .addOperation(
      Operation.manageSellOffer({
        selling: token,
        buying: Asset.native(),
        price: { n: 1, d: 3 },
        amount: "4",
      }),
    )
    .addOperation(
      Operation.manageBuyOffer({
        selling: token,
        buying: Asset.native(),
        price: "2",
        buyAmount: "5",
      }),
    )
    .addOperation(Operation.changeTrust({ asset: token, limit: "0" }))
    .addOperation(Operation.manageData({ name: "test", value: "abc" }))
    .addOperation(
      Operation.pathPaymentStrictSend({
        sendAsset: token,
        sendAmount: "5",
        destAsset: Asset.native(),
        destMin: "2",
        destination: dest,
        path: [],
      }),
    )
    .addOperation(
      Operation.pathPaymentStrictReceive({
        sendAsset: token,
        sendMax: "5",
        destAsset: Asset.native(),
        destAmount: "2",
        destination: dest,
        path: [],
      }),
    )
    .addOperation(
      Operation.createAccount({ destination: dest, startingBalance: "2" }),
    )
    .build();
  const ops = inspectXdr(tx.toXDR(), payer.publicKey()).operations;
  expect(ops[0].lines[2]).toContain("1/3");
  expect(ops[1].lines[1]).toContain("5.0000000 XLM");
  expect(ops[2].title).toContain("Закрытие");
  expect(ops[3].lines[1]).toContain("616263");
  expect(ops[4].lines[1]).toContain("не менее");
  expect(ops[5].lines[0]).toContain("не более");
  expect(ops[6].lines[1]).toBe("Новый аккаунт · " + dest);
});
test("recheck expiry at signing and submission", () => {
  const raw = builder().addOperation(payment).build().toXDR();
  const original = Date.now;
  const signed = cosign(raw, payer);
  try {
    Date.now = () => original() + 3600000;
    expect(() => cosign(raw, payer)).toThrow(/истёк/);
    expect(() => externalHash(signed, payer.publicKey(), raw)).toThrow(/истёк/);
  } finally {
    Date.now = original;
  }
});
