import { horizon } from "./stellar-network";
import { horizonAsset } from "./assets";
import {
  available,
  address,
  check,
  describe,
  movements,
  prepare,
  units,
  PaymentError,
  type Snapshot,
} from "./domain";

export type Outcome = "confirmed" | "rejected" | "unknown";
export async function paymentOutcome(
  hash: string,
  tx?: string,
): Promise<Outcome> {
  check(/^[0-9a-f]{64}$/.test(hash));
  const sending = tx !== undefined;
  try {
    const response = await fetch(
      horizon + "/transactions" + (sending ? "" : "/" + hash),
      {
        method: sending ? "POST" : "GET",
        body: sending ? new URLSearchParams({ tx }) : undefined,
        credentials: "omit",
        redirect: "error",
        cache: "no-store",
        signal: AbortSignal.timeout(15000),
      },
    );
    const data = await response.json();
    if (
      response.status === 400 &&
      sending &&
      data?.extras?.result_codes?.transaction === "tx_failed"
    )
      return "rejected";
    if (response.status !== 200 || data?.hash !== hash) return "unknown";
    if (data.successful === true) return "confirmed";
    return data.successful === false ? "rejected" : "unknown";
  } catch {
    return "unknown";
  }
}
export async function request(
  path: string,
  missing = "Аккаунт не найден в выбранной сети. Проверьте адрес и активацию.",
) {
  const r = await fetch(horizon + path, {
    credentials: "omit",
    redirect: "error",
    cache: "no-store",
  });
  if (r.status === 404) throw new PaymentError(missing);
  if (!r.ok) throw Error(String(r.status));
  return r.json();
}
async function issued(a: string) {
  try {
    const response = await request("/assets?asset_issuer=" + a + "&limit=200");
    return response._embedded.records.flatMap(
      (row: Record<string, unknown>) => {
        if (row.asset_issuer !== a) return [];
        const asset = horizonAsset(row);
        return [
          {
            id: asset.toString(),
            code: asset.code,
            issuer: a,
            value: "Собственный выпуск",
            transfer: true,
          },
        ];
      },
    ) as ReturnType<typeof describe>[];
  } catch {
    return [];
  }
}
export async function balance(a: string) {
  const [data, own] = await Promise.all([
    request("/accounts/" + address(a)),
    issued(a),
  ]);
  const value = data.balances.find(
    (b: { asset_type: string }) => b.asset_type === "native",
  )?.balance;
  check(
    data.account_id === a &&
      typeof value === "string" &&
      /^\d+\.\d{7}$/.test(value) &&
      /^\d+$/.test(data.sequence),
  );
  return {
    value,
    snapshot: data as Snapshot,
    assets: [...(data.balances as Snapshot["balances"]).map(describe), ...own],
    seq: String(data.sequence),
    date: new Date().toISOString(),
  };
}
async function baseReserve() {
  const ledgers = await request("/ledgers?order=desc&limit=1");
  return BigInt(ledgers._embedded.records[0].base_reserve_in_stroops);
}
export async function transferBalances(a: string) {
  const [b, reserve] = await Promise.all([balance(a), baseReserve()]);
  const native = b.snapshot.balances.find((l) => l.asset_type === "native")!;
  const funded = available(b.snapshot, reserve, native) >= 0n;
  const limits = b.snapshot.balances
    .filter((l) => describe(l).transfer)
    .map((l) => {
      const max = available(b.snapshot, reserve, l);
      return {
        ...describe(l),
        locked: l.selling_liabilities,
        max: funded && max > 0n ? max : 0n,
      };
    });
  return { b, limits, funded };
}
export async function build(
  a: string,
  to: string,
  amount: string,
  id: string,
  memo: string,
) {
  try {
    address(to);
  } catch {
    throw new PaymentError("Нужен корректный публичный адрес G…");
  }
  const source = balance(a);
  const [from, dest, reserve] = await Promise.all([
    source,
    a === to ? source : balance(to),
    baseReserve(),
  ]);
  return prepare(
    a,
    to,
    amount,
    id,
    memo,
    from.snapshot,
    dest.snapshot,
    reserve,
  );
}
export async function history(a: string) {
  const response = await request(
    "/accounts/" +
      address(a) +
      "/transactions?order=desc&limit=20&include_failed=true",
  );
  return response._embedded.records.map(
    (r: {
      hash: string;
      envelope_xdr?: string;
      created_at: string;
      successful: boolean;
      operation_count: number;
      source_account: string;
    }) => {
      check(
        /^[a-f0-9]{64}$/.test(r.hash) &&
          typeof r.successful === "boolean" &&
          Number.isInteger(r.operation_count),
      );
      return {
        hash: r.hash,
        payments: r.successful ? movements(r.envelope_xdr, a) : [],
        date: new Date(r.created_at).toLocaleString("ru"),
        success: r.successful,
        count: r.operation_count,
        source: address(r.source_account),
      };
    },
  ) as {
    hash: string;
    payments: ReturnType<typeof movements>;
    date: string;
    success: boolean;
    count: number;
    source: string;
  }[];
}

export async function checkNewEntry(
  snapshot: Snapshot,
  message = "Недостаточно свободных XLM для нового ордера или трастлайна.",
) {
  const ledger = await request("/ledgers?order=desc&limit=1");
  const reserve = BigInt(ledger._embedded.records[0].base_reserve_in_stroops);
  const native = snapshot.balances.find((line) => line.asset_type === "native");
  const entries = BigInt(
    3 +
      snapshot.subentry_count +
      snapshot.num_sponsoring -
      snapshot.num_sponsored,
  );
  if (
    !native ||
    reserve <= 0n ||
    units(native.balance) - units(native.selling_liabilities) <
      entries * reserve + 100n
  )
    throw new PaymentError(message);
}
