import {
  Account,
  Asset,
  Networks,
  Operation,
  TransactionBuilder,
} from "@stellar/stellar-sdk/base";
import { check, describe, requireFunds, units, type Snapshot } from "./domain";
import { balance, request } from "./network";

export type SwapInput = {
  sell: string;
  buy: string;
  amount: string;
  receive: boolean;
  slippage: string;
};
type RecordFields = Record<string, string>;
export type Route = {
  source_amount: string;
  destination_amount: string;
  path: RecordFields[];
  [name: string]: unknown;
};
const scale = 10000000n;
function format(n: bigint) {
  check(n > 0n && n <= 9223372036854775807n);
  return String(n / scale) + "." + String(n % scale).padStart(7, "0");
}
function parseAsset(id: string) {
  if (id === "native") return Asset.native();
  const [code, issuer] = id.split(":");
  check(issuer);
  const a = new Asset(code, issuer);
  check(a.toString() === id);
  return a;
}
function routeAsset(data: Record<string, unknown>, prefix = "") {
  const type = data[prefix + "asset_type"];
  if (type === "native") return Asset.native();
  const code = data[prefix + "asset_code"],
    issuer = data[prefix + "asset_issuer"];
  check(typeof code === "string" && typeof issuer === "string");
  const a = new Asset(code, issuer);
  check(!a.isNative() && a.getAssetType() === type);
  return a;
}
function percent(text: string) {
  requireFunds(
    /^(0|[1-9]\d?)(\.\d{1,2})?$/.test(text),
    "Проскальзывание от 0 до 99,99%, не более двух знаков после точки.",
  );
  return units(text) / 100000n;
}
export function swapQuery(input: SwapInput) {
  const { sell, buy, receive, amount, slippage } = input;
  requireFunds(sell !== buy && !!sell && !!buy, "Выберите два разных актива.");
  requireFunds(units(amount) > 0n, "Укажите положительную сумму.");
  percent(slippage);
  const source = parseAsset(sell),
    destination = parseAsset(buy);
  const fixed = receive ? destination : source;
  const field = receive ? "destination" : "source";
  const query = new URLSearchParams({
    [field + "_asset_type"]: fixed.getAssetType(),
    [field + "_amount"]: format(units(amount)),
    [receive ? "source_assets" : "destination_assets"]: receive ? sell : buy,
  });
  if (!fixed.isNative()) {
    query.set(field + "_asset_code", fixed.code);
    check(fixed.issuer);
    query.set(field + "_asset_issuer", fixed.issuer);
  }
  return "/paths/strict-" + (receive ? "receive" : "send") + "?" + query;
}
export function quoteSwap(
  account: string,
  input: SwapInput,
  snapshot: Snapshot,
  reserve: bigint,
  records: Route[],
) {
  const { sell, buy, receive } = input;
  const fixed = units(input.amount),
    bps = percent(input.slippage);
  const sendAsset = parseAsset(sell),
    destAsset = parseAsset(buy);
  check(sell !== buy && fixed > 0n && reserve > 0n);
  requireFunds(
    records.length > 0,
    "Маршрут для этой суммы не найден. Попробуйте другую сумму или пару.",
  );
  const routes = records.map((r) => {
    check(
      routeAsset(r, "source_").toString() === sell &&
        routeAsset(r, "destination_").toString() === buy,
    );
    const send = units(r.source_amount),
      get = units(r.destination_amount);
    check(
      (receive ? get : send) === fixed &&
        send > 0n &&
        get > 0n &&
        r.path.length <= 5,
    );
    return { send, get, path: r.path.map((a) => routeAsset(a)) };
  });
  const best = routes.reduce((a, b) =>
    (receive ? b.send < a.send : b.get > a.get) ? b : a,
  );
  // Round toward the user: never exceed the requested tolerance by one stroop.
  const max = receive ? (best.send * (10000n + bps)) / 10000n : fixed;
  const min = receive ? fixed : (best.get * (10000n - bps) + 9999n) / 10000n;
  const line = (id: string) =>
    snapshot.balances.find((l) => describe(l).id === id);
  const from = line(sell),
    to = line(buy),
    native = line("native");
  requireFunds(
    from && to && native && describe(from).transfer && describe(to).transfer,
    "Обновите баланс. Для обмена нужны разрешённые линии обоих активов.",
  );
  const reserved =
    BigInt(
      2 +
        snapshot.subentry_count +
        snapshot.num_sponsoring -
        snapshot.num_sponsored,
    ) * reserve;
  check(reserved >= 0n);
  const available = (l: typeof native) =>
    units(l.balance) - units(l.selling_liabilities);
  requireFunds(
    available(native) >= reserved + 100n + (sendAsset.isNative() ? max : 0n),
    "Недостаточно XLM с учётом резерва, комиссии и открытых ордеров.",
  );
  requireFunds(
    available(from) >= max,
    "Недостаточно доступных средств с учётом проскальзывания и открытых ордеров.",
  );
  if (!destAsset.isNative())
    requireFunds(
      units(to.limit!) - units(to.balance) - units(to.buying_liabilities) >=
        best.get,
      "Недостаточно места на линии получаемого актива.",
    );
  const common = {
    sendAsset,
    destAsset,
    destination: account,
    path: best.path,
  };
  const op = receive
    ? Operation.pathPaymentStrictReceive({
        ...common,
        sendMax: format(max),
        destAmount: format(fixed),
      })
    : Operation.pathPaymentStrictSend({
        ...common,
        sendAmount: format(fixed),
        destMin: format(min),
      });
  const raw = new TransactionBuilder(new Account(account, snapshot.sequence), {
    networkPassphrase: Networks.TESTNET,
    fee: "100",
  })
    .addOperation(op)
    .setTimeout(120)
    .build()
    .toXDR();
  const rate = (best.get * scale + best.send / 2n) / best.send;
  return {
    raw,
    rate: rate
      ? "≈ " +
        String(rate / scale) +
        "." +
        String(rate % scale).padStart(7, "0")
      : "< 0.0000001",
    limit: receive
      ? "Отдать не более " + format(max) + " " + sendAsset.code
      : "Получить не менее " + format(min) + " " + destAsset.code,
    sent: format(best.send),
    received: format(best.get),
    from: sendAsset.code,
    to: destAsset.code,
    slippage: input.slippage,
    direct: !best.path.length,
  };
}
export type SwapQuote = ReturnType<typeof quoteSwap>;
export async function swap(account: string, input: SwapInput) {
  const path = swapQuery(input);
  const [current, ledger, result] = await Promise.all([
    balance(account),
    request("/ledgers?order=desc&limit=1"),
    request(path),
  ]);
  return quoteSwap(
    account,
    input,
    current.snapshot,
    BigInt(ledger._embedded.records[0].base_reserve_in_stroops),
    result._embedded.records,
  );
}
