import { networkPassphrase } from "./stellar-network";
import {
  Account,
  Asset,
  Operation,
  TransactionBuilder,
} from "@stellar/stellar-sdk/base";
import {
  address,
  describe,
  PaymentError,
  requireFunds,
  units,
  type Snapshot,
} from "./domain";
import { balance, request } from "./network";

export function buildTrust(
  account: string,
  code: string,
  issuer: string,
  close: boolean,
  snapshot: Snapshot,
  reserve: bigint,
) {
  requireFunds(
    /^[a-zA-Z0-9]{1,12}$/.test(code),
    "Код актива должен содержать от 1 до 12 латинских букв или цифр.",
  );
  try {
    address(issuer);
  } catch {
    throw new PaymentError("Укажите публичный адрес эмитента G…");
  }
  requireFunds(
    issuer !== account,
    "Для собственного актива линия доверия не нужна.",
  );
  const asset = new Asset(code, issuer);
  const line = snapshot.balances.find(
    (l) => describe(l).id === asset.toString(),
  );
  if (close) {
    requireFunds(line, "Линия уже закрыта. Обновите баланс.");
    requireFunds(
      units(line.balance) === 0n,
      "Для закрытия нужен нулевой баланс актива.",
    );
    requireFunds(
      units(line.selling_liabilities) === 0n &&
        units(line.buying_liabilities) === 0n,
      "Сначала отмените открытые ордера по этому активу.",
    );
  } else {
    requireFunds(!line, "Эта линия доверия уже открыта.");
    const native = snapshot.balances.find((l) => l.asset_type === "native");
    const minimum =
      BigInt(
        3 +
          snapshot.subentry_count +
          snapshot.num_sponsoring -
          snapshot.num_sponsored,
      ) * reserve;
    requireFunds(
      native &&
        reserve > 0n &&
        minimum > 0n &&
        units(native.balance) - units(native.selling_liabilities) >=
          minimum + 100n,
      "Недостаточно свободных XLM для резерва и комиссии.",
    );
  }
  const raw = new TransactionBuilder(new Account(account, snapshot.sequence), {
    fee: "100",
    networkPassphrase: networkPassphrase,
  })
    .addOperation(
      Operation.changeTrust({
        asset,
        limit: close ? "0" : "922337203685.4775807",
      }),
    )
    .setTimeout(120)
    .build()
    .toXDR();
  return { raw, close, reserve: Number(reserve) / 1e7 };
}
export async function prepareTrust(
  account: string,
  code: string,
  issuer: string,
  close: boolean,
) {
  const [from, ledgers] = await Promise.all([
    balance(account),
    close ? null : request("/ledgers?order=desc&limit=1"),
  ]);
  return buildTrust(
    account,
    code.trim(),
    issuer.trim(),
    close,
    from.snapshot,
    close ? 0n : BigInt(ledgers._embedded.records[0].base_reserve_in_stroops),
  );
}
