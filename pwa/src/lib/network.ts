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
  return { value, seq: String(data.sequence), date: new Date().toISOString() };
}
export async function submit(tx: string) {
  const data = await request("/transactions", new URLSearchParams({ tx }));
  check(data.successful === true && /^[a-f0-9]{64}$/.test(data.hash));
  return data.hash as string;
}
