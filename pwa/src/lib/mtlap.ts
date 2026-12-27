import { networkPassphrase } from "./stellar-network";
import {
  Account,
  Operation,
  TransactionBuilder,
} from "@stellar/stellar-sdk/base";
import { address, PaymentError, requireFunds } from "./domain";
import { checkNewEntry, request } from "./network";

export type MtlapAction = "recommend" | "a" | "c";
const prefix = "RecommendToMTLA";
const aKeys = ["mtla_a_delegate", "mtlap_delegate", "mtla_delegate"];

export async function mtlapAccount(account: string) {
  return request("/accounts/" + address(account));
}
export function records(data: Record<string, string>) {
  return Object.entries(data).flatMap(([key, value]) => {
    if (
      !aKeys.includes(key) &&
      key !== "mtla_c_delegate" &&
      !/^RecommendToMTLA\d*$/.test(key)
    )
      return [];
    try {
      return [{ key, value: atob(value) }];
    } catch {
      return [];
    }
  });
}
export function recordKey(data: Record<string, string>, action: MtlapAction) {
  if (action === "a")
    return aKeys.find((key) => Object.hasOwn(data, key)) ?? aKeys[0];
  if (action === "c") return "mtla_c_delegate";
  let index = -1n;
  for (const key of Object.keys(data)) {
    if (!/^RecommendToMTLA\d*$/.test(key)) continue;
    const n = BigInt(key.slice(prefix.length) || "0");
    if (n > index) index = n;
  }
  return index < 0n ? prefix : prefix + String(index + 1n);
}
export async function prepareMtlap(
  account: string,
  action: MtlapAction,
  value: string | null,
) {
  const snapshot = await mtlapAccount(account);
  const data: Record<string, string> = snapshot.data ?? {};
  const key = recordKey(data, action);
  const exists = Object.hasOwn(data, key);
  if (value === null)
    requireFunds(
      action !== "recommend" && exists,
      "Делегирование уже отсутствует.",
    );
  else {
    if (action === "c" && value.toLowerCase() === "ready") value = "ready";
    else {
      try {
        address(value);
      } catch {
        throw new PaymentError("Укажите публичный адрес G…");
      }
      await mtlapAccount(value);
    }
    if (!exists)
      await checkNewEntry(
        snapshot,
        "Недостаточно свободных XLM для новой записи MTLAP.",
      );
  }
  return new TransactionBuilder(new Account(account, snapshot.sequence), {
    fee: "100",
    networkPassphrase: networkPassphrase,
  })
    .addOperation(Operation.manageData({ name: key, value }))
    .setTimeout(120)
    .build()
    .toXDR();
}
