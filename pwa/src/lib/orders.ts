import { networkPassphrase } from "./stellar-network";
import {
  Account,
  Operation,
  TransactionBuilder,
} from "@stellar/stellar-sdk/base";
import {
  address,
  check,
  describe,
  requireFunds,
  units,
  type Snapshot,
} from "./domain";
import { horizonAsset, parseAsset } from "./assets";
import { balance, request } from "./network";

export type Order = {
  id: string;
  sell: string;
  buy: string;
  amount: string;
  price: string;
  ledger: number;
};
type Row = {
  seller: string;
  id: string;
  selling: Record<string, unknown>;
  buying: Record<string, unknown>;
  price_r: { n: number; d: number };
  amount: string;
  last_modified_ledger: number;
  paging_token: string;
};
const maxInt = 2147483647n;
export function ratio(text: string) {
  const clean = text.trim().replace(",", ".");
  requireFunds(
    /^\d{1,10}(?:\.\d{1,10}|\/\d{1,10})?$/.test(clean),
    "Укажите цену числом или дробью, например 1,25 или 5/4.",
  );
  const [whole, decimal = ""] = clean.split(".");
  const [left, right] = whole.split("/");
  let n = BigInt(left + decimal),
    d = right ? BigInt(right) : 10n ** BigInt(decimal.length);
  requireFunds(n > 0n && d > 0n, "Цена должна быть положительной.");
  let a = n,
    b = d;
  while (b) [a, b] = [b, a % b];
  n /= a;
  d /= a;
  requireFunds(
    n <= maxInt && d <= maxInt,
    "Цена не помещается в формат Stellar. Уменьшите точность.",
  );
  return { n: Number(n), d: Number(d) };
}
function priceText(n: number, d: number) {
  check(
    Number.isInteger(n) &&
      Number.isInteger(d) &&
      n > 0 &&
      d > 0 &&
      n <= maxInt &&
      d <= maxInt,
  );
  const scaled = BigInt(n) * 10000000n;
  if (scaled % BigInt(d) !== 0n) return n + "/" + d;
  return amountText(scaled / BigInt(d));
}
export function orderProceeds(
  quantity: bigint,
  price: ReturnType<typeof ratio>,
) {
  const expected = (quantity * BigInt(price.n)) / BigInt(price.d);
  requireFunds(
    expected > 0n && expected <= 9223372036854775807n,
    "Проверьте сумму и цену. Объём покупки выходит за пределы Stellar.",
  );
  return expected;
}
export function amountText(v: bigint) {
  return (
    String(v / 10000000n) +
    "." +
    String(v % 10000000n).padStart(7, "0")
  ).replace(/\.?0+$/, "");
}
function readOrder(account: string, row: Row): Order {
  check(
    row.seller === account &&
      typeof row.id === "string" &&
      /^[1-9]\d{0,18}$/.test(row.id) &&
      BigInt(row.id) <= 9223372036854775807n &&
      Number.isSafeInteger(row.last_modified_ledger) &&
      units(row.amount) > 0n,
  );
  const sell = horizonAsset(row.selling).toString(),
    buy = horizonAsset(row.buying).toString();
  check(sell !== buy);
  return {
    id: row.id,
    sell,
    buy,
    amount: row.amount,
    price: priceText(row.price_r.n, row.price_r.d),
    ledger: row.last_modified_ledger,
  };
}
export async function orders(account: string, cursor = "") {
  check(/^\d*$/.test(cursor));
  const data = await request(
    "/accounts/" +
      address(account) +
      "/offers?order=asc&limit=50" +
      (cursor ? "&cursor=" + cursor : ""),
  );
  const rows: Row[] = data._embedded.records;
  const next = rows.length === 50 ? rows[49].paging_token : "";
  check(
    typeof next === "string" &&
      /^\d*$/.test(next) &&
      (!next || next !== cursor),
  );
  return { items: rows.map((r) => readOrder(account, r)), next };
}
export async function currentOrder(account: string, order: Order) {
  check(/^[1-9]\d{0,18}$/.test(order.id));
  const row = await request(
    "/offers/" + order.id,
    "Ордер уже исполнен или отменён. Обновите список.",
  );
  const now = readOrder(account, row);
  requireFunds(
    now.id === order.id &&
      now.ledger === order.ledger &&
      now.amount === order.amount &&
      now.price === order.price &&
      now.sell === order.sell &&
      now.buy === order.buy,
    "Ордер изменился. Обновите список и проверьте остаток.",
  );
}
export type OrderInput = {
  sell: string;
  buy: string;
  amount: string;
  price: string;
  previous?: Order;
  cancel: boolean;
};
export function buildOrder(
  account: string,
  values: OrderInput,
  snapshot: Snapshot,
  reserve: bigint,
) {
  const { sell, buy, previous, cancel } = values;
  check(
    sell !== buy &&
      (!cancel || previous) &&
      (!previous || (previous.sell === sell && previous.buy === buy)),
  );
  const selling = parseAsset(sell),
    buying = parseAsset(buy);
  const quantity = cancel ? 0n : units(values.amount.trim().replace(",", "."));
  const price = ratio(cancel ? previous!.price : values.price);
  let estimate = "";
  if (!cancel) {
    requireFunds(
      quantity > 0n && quantity <= 9223372036854775807n,
      "Введите положительное количество для продажи.",
    );
    const expected = orderProceeds(quantity, price);
    estimate = amountText(expected) + " " + buying.code;
    if (previous)
      requireFunds(
        units(previous.amount) !== quantity ||
          previous.price !== priceText(price.n, price.d),
        "Количество и цена не изменились.",
      );
    const line = (id: string) =>
      snapshot.balances.find((l) => describe(l).id === id);
    const from = line(sell),
      to = line(buy),
      native = line("native");
    requireFunds(
      native &&
        (selling.issuer === account || (from && describe(from).transfer)) &&
        (buying.issuer === account || (to && describe(to).transfer)),
      "Проверьте доступность обоих активов и линии доверия.",
    );
    const locked = previous ? units(previous.amount) : 0n;
    const min =
      reserve *
      BigInt(
        2 +
          snapshot.subentry_count +
          snapshot.num_sponsoring -
          snapshot.num_sponsored +
          (previous ? 0 : 1),
      );
    check(reserve > 0n && min >= 0n);
    requireFunds(
      units(native.balance) - units(native.selling_liabilities) >=
        min + 100n + (selling.isNative() ? quantity - locked : 0n),
      "Недостаточно XLM для резерва, комиссии и открытых ордеров.",
    );
    requireFunds(
      selling.issuer === account ||
        units(from!.balance) - units(from!.selling_liabilities) + locked >=
          quantity,
      "Недостаточно свободных средств для продажи.",
    );
    if (!buying.isNative() && buying.issuer !== account) {
      const prior = previous ? ratio(previous.price) : { n: 0, d: 1 };
      const released = (locked * BigInt(prior.n)) / BigInt(prior.d);
      requireFunds(
        units(to!.limit!) -
          units(to!.balance) -
          units(to!.buying_liabilities) +
          released >=
          expected,
        "Недостаточно места на линии получаемого актива.",
      );
    }
  }
  const raw = new TransactionBuilder(new Account(account, snapshot.sequence), {
    fee: "100",
    networkPassphrase: networkPassphrase,
  })
    .addOperation(
      Operation.manageSellOffer({
        selling,
        buying,
        offerId: previous?.id ?? "0",
        amount: amountText(quantity),
        price,
      }),
    )
    .setTimeout(120)
    .build()
    .toXDR();
  return {
    raw,
    previous,
    cancel,
    estimate,
    price: priceText(price.n, price.d),
    sell: selling.code,
    buy: buying.code,
  };
}
export type OrderDraft = ReturnType<typeof buildOrder>;
export async function prepareOrder(account: string, values: OrderInput) {
  const [funds, ledger] = await Promise.all([
    balance(account),
    values.cancel ? null : request("/ledgers?order=desc&limit=1"),
  ]);
  if (values.previous) await currentOrder(account, values.previous);
  return buildOrder(
    account,
    values,
    funds.snapshot,
    ledger ? BigInt(ledger._embedded.records[0].base_reserve_in_stroops) : 0n,
  );
}
