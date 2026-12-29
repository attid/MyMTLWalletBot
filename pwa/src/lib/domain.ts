import { networkPassphrase } from "./stellar-network";
import {
  Account,
  Asset,
  Keypair,
  Memo,
  Operation,
  StrKey,
  Transaction,
  TransactionBuilder,
} from "@stellar/stellar-sdk/base";
export function check(ok: unknown): asserts ok {
  if (!ok) throw Error("Invalid Stellar input");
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
  asset = Asset.native(),
  memo = "",
) {
  check(/^(0|[1-9]\d{0,11})(\.\d{1,7})?$/.test(amount) && /[1-9]/.test(amount));
  check(
    !/[\p{C}\p{Zl}\p{Zp}]/u.test(memo) &&
      new TextEncoder().encode(memo).length <= 28,
  );
  const builder = new TransactionBuilder(new Account(address(source), seq), {
    fee: "100",
    networkPassphrase: networkPassphrase,
    timebounds: { minTime: 0, maxTime: end },
  }).addOperation(
    Operation.payment({
      destination: address(to),
      asset,
      amount,
    }),
  );
  if (memo) builder.addMemo(Memo.text(memo));
  return builder.build().toXDR();
}
export function review(raw: string, source: string) {
  check(raw.length <= 2048);

  const tx = new Transaction(raw, networkPassphrase),
    op = tx.operations[0],
    end = Number(tx.timeBounds?.maxTime);
  check(tx.memo.type === "none" || tx.memo.type === "text");
  const value = tx.memo.value;
  const memo =
    typeof value === "string"
      ? value
      : value instanceof Uint8Array
        ? new TextDecoder("utf8", { fatal: true }).decode(value)
        : "";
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
      op.asset,
      memo,
    ) === raw,
  );
  return {
    to: op.destination,
    code: op.asset.code,
    issuer: op.asset.issuer,
    memo,
    amount: op.amount,
    sequence: tx.sequence,
    expires: new Date(end * 1000).toISOString(),
    raw,
  };
}
export function sign(raw: string, k: Keypair) {
  review(raw, k.publicKey());
  const tx = new Transaction(raw, networkPassphrase);
  tx.sign(k);
  check(k.verify(tx.hash(), tx.signatures[0].signature));
  return tx.toXDR();
}
export class PaymentError extends Error {}
export function requireFunds(ok: unknown, message: string): asserts ok {
  if (!ok) throw new PaymentError(message);
}
export function units(value: string) {
  requireFunds(
    typeof value === "string" && /^(0|[1-9]\d{0,11})(\.\d{1,7})?$/.test(value),
    "Введите сумму с точностью до 7 знаков после точки или запятой.",
  );
  const [whole, part = ""] = value.split(".");
  return BigInt(whole + part.padEnd(7, "0"));
}
export type Line = {
  asset_type: string;
  asset_code?: string;
  asset_issuer?: string;
  balance: string;
  limit?: string;
  buying_liabilities: string;
  selling_liabilities: string;
  is_authorized?: boolean;
  liquidity_pool_id?: string;
};
export type Snapshot = {
  balances: Line[];
  sequence: string;
  subentry_count: number;
  num_sponsoring: number;
  num_sponsored: number;
};
export function describe(line: Line) {
  const native = line.asset_type === "native";
  if (line.asset_type === "liquidity_pool_shares")
    return {
      id: "pool/" + line.liquidity_pool_id,
      code: "Доля пула",
      issuer: line.liquidity_pool_id,
      value: line.balance,
      transfer: false,
    };
  check(
    native ||
      ["credit_alphanum4", "credit_alphanum12"].includes(line.asset_type),
  );
  const asset = native
    ? Asset.native()
    : new Asset(line.asset_code!, address(line.asset_issuer!));
  return {
    id: asset.toString(),
    code: asset.code,
    issuer: asset.issuer,
    value: line.balance,
    transfer: native || line.is_authorized === true,
  };
}
export function validateMemo(memo: string) {
  requireFunds(
    new TextEncoder().encode(memo).length <= 28 &&
      !/[\p{C}\p{Zl}\p{Zp}]/u.test(memo),
    "Memo допускает до 28 байт текста без управляющих символов.",
  );
}
export function available(from: Snapshot, reserve: bigint, line: Line) {
  const min =
    BigInt(2 + from.subentry_count + from.num_sponsoring - from.num_sponsored) *
    reserve;
  check(reserve > 0n && min >= 0n);
  return (
    units(line.balance) -
    units(line.selling_liabilities) -
    (line.asset_type === "native" ? min + 100n : 0n)
  );
}
export function prepare(
  a: string,
  to: string,
  amount: string,
  id: string,
  memo: string,
  from: Snapshot,
  dest: Snapshot,
  reserve: bigint,
) {
  amount = amount.trim().replace(",", ".");
  const n = units(amount);
  requireFunds(n > 0n, "Укажите положительную сумму.");
  validateMemo(memo);
  const native = from.balances.find((l) => l.asset_type === "native")!;
  const line = from.balances.find((l) => describe(l).id === id);
  requireFunds(
    line && describe(line).transfer,
    "Обновите баланс и выберите доступный актив.",
  );
  requireFunds(
    available(from, reserve, native) >= (line === native ? n : 0n),
    "Недостаточно XLM с учётом резерва и комиссии.",
  );
  let asset = Asset.native();
  if (line !== native) {
    asset = new Asset(line.asset_code!, line.asset_issuer!);
    requireFunds(
      available(from, reserve, line) >= n,
      "Недостаточно доступных токенов.",
    );
    if (to !== a && to !== asset.issuer) {
      const target = dest.balances.find((l) => describe(l).id === id);
      requireFunds(
        target?.is_authorized,
        "У получателя нет разрешённой линии доверия для этого эмитента.",
      );
      requireFunds(
        units(target.limit!) -
          units(target.balance) -
          units(target.buying_liabilities) >=
          n,
        "Превышен лимит линии доверия получателя.",
      );
    }
  }
  return payment(a, from.sequence, to, amount, undefined, asset, memo);
}

export function movements(raw: string | undefined, owner: string) {
  if (!raw || raw.length > 200000) return [];
  try {
    const tx = new Transaction(raw, networkPassphrase);
    return tx.operations.flatMap((op) => {
      if (op.type !== "payment" && op.type !== "createAccount") return [];
      const from = op.source ?? tx.source;
      if (from !== owner && op.destination !== owner) return [];
      const incoming = op.destination === owner;
      const asset = op.type === "payment" ? op.asset : Asset.native();
      return [
        {
          direction: from === op.destination ? "self" : incoming ? "in" : "out",
          counterparty: incoming ? from : op.destination,
          amount: op.type === "payment" ? op.amount : op.startingBalance,
          code: asset.code,
          issuer: asset.issuer,
        },
      ];
    });
  } catch {
    return [];
  }
}

export function signedHash(raw: string, source: string) {
  const tx = new Transaction(raw, networkPassphrase);
  const hash = tx.hash();
  check(
    tx.source === source &&
      tx.signatures.length === 1 &&
      Keypair.fromPublicKey(source).verify(hash, tx.signatures[0].signature),
  );
  return Array.from(hash, (b) => b.toString(16).padStart(2, "0")).join("");
}
