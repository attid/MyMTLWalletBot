import { movements } from "./domain";
import { describe, prepare, PaymentError, type Snapshot } from "./domain";
import { address, check } from "./domain";
const horizon = "https://horizon-testnet.stellar.org";
async function request(path: string, body?: URLSearchParams) {
  const r = await fetch(horizon + path, {
    method: body ? "POST" : "GET",
    body,
    credentials: "omit",
    redirect: "error",
    cache: "no-store",
  });
  if (r.status === 404)
    throw new PaymentError(
      "Аккаунт не найден в Testnet. Проверьте адрес и активацию.",
    );
  if (!r.ok) throw Error(String(r.status));
  return r.json();
}
export async function balance(a: string) {
  const data = await request("/accounts/" + address(a));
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
    assets: (data.balances as Snapshot["balances"]).map(describe),
    seq: String(data.sequence),
    date: new Date().toISOString(),
  };
}
export async function submit(tx: string) {
  const data = await request("/transactions", new URLSearchParams({ tx }));
  check(data.successful === true && /^[a-f0-9]{64}$/.test(data.hash));
  return data.hash as string;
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
  const [from, dest, ledgers] = await Promise.all([
    balance(a),
    balance(to),
    request("/ledgers?order=desc&limit=1"),
  ]);
  return prepare(
    a,
    to,
    amount,
    id,
    memo,
    from.snapshot,
    dest.snapshot,
    BigInt(ledgers._embedded.records[0].base_reserve_in_stroops),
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
