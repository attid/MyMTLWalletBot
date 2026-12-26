import {
  Account,
  Asset,
  Keypair,
  Networks,
  Operation,
  StrKey,
  Transaction,
  TransactionBuilder,
} from "@stellar/stellar-sdk/base";
export function check(ok: unknown): asserts ok {
  if (!ok) throw Error("Invalid Testnet input");
}
export function address(a: string) {
  check(StrKey.isValidEd25519PublicKey(a));
  return a;
}
export function key(secret = "") {
  return secret ? Keypair.fromSecret(secret) : Keypair.random();
}
export function payment(
  source: string,
  seq: string,
  to: string,
  amount: string,
  end = Math.floor(Date.now() / 1000) + 300,
) {
  check(
    /^(0|[1-9]\d{0,11})(\.\d{1,7})?$/.test(amount) &&
      /[1-9]/.test(amount) &&
      source !== to,
  );
  return new TransactionBuilder(new Account(address(source), seq), {
    fee: "100",
    networkPassphrase: Networks.TESTNET,
    timebounds: { minTime: 0, maxTime: end },
  })
    .addOperation(
      Operation.payment({
        destination: address(to),
        asset: Asset.native(),
        amount,
      }),
    )
    .build()
    .toXDR();
}
export function review(raw: string, source: string) {
  check(raw.length <= 2048);
  const tx = new Transaction(raw, Networks.TESTNET),
    op = tx.operations[0],
    end = Number(tx.timeBounds?.maxTime);
  check(
    op?.type === "payment" &&
      end > Date.now() / 1000 &&
      end <= Date.now() / 1000 + 3600,
  );
  check(
    payment(
      source,
      String(BigInt(tx.sequence) - 1n),
      op.destination,
      op.amount,
      end,
    ) === raw,
  );
  return {
    to: op.destination,
    amount: op.amount,
    sequence: tx.sequence,
    expires: new Date(end * 1000).toISOString(),
    raw,
  };
}
export function sign(raw: string, k: Keypair) {
  review(raw, k.publicKey());
  const tx = new Transaction(raw, Networks.TESTNET);
  tx.sign(k);
  check(k.verify(tx.hash(), tx.signatures[0].signature));
  return tx.toXDR();
}
