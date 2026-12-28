import { networkPassphrase } from "./stellar-network";
import { Asset, Keypair, Transaction } from "@stellar/stellar-sdk/base";
import { check, PaymentError } from "./domain";

const hex = (bytes: Uint8Array) =>
  Array.from(bytes, (b) => b.toString(16).padStart(2, "0")).join("");

function asset(a: Asset) {
  return a.isNative() ? "XLM" : a.code + " · " + a.issuer;
}

function readable(value: string) {
  check(!/[\p{C}\p{Zl}\p{Zp}]/u.test(value));
  return JSON.stringify(value);
}

function decode(raw: string) {
  check(raw.length <= 65536);
  const tx = new Transaction(raw, networkPassphrase);
  const envelope = tx.toEnvelope();
  check(tx.toXDR() === raw && envelope.type === "envelopeTypeTx");
  const body = envelope.v1.tx;
  if (
    body.ext.type !== "v0" ||
    !["precondTime", "precondNone"].includes(body.cond.type)
  )
    throw new PaymentError(
      "Дополнительные условия или расширения XDR пока не поддерживаются.",
    );
  const end = Number(tx.timeBounds?.maxTime ?? 0);
  const start = Number(tx.timeBounds?.minTime ?? 0);
  if (end && end <= Date.now() / 1000)
    throw new PaymentError("Срок действия XDR истёк.");
  if (start > Date.now() / 1000)
    throw new PaymentError("Время действия XDR ещё не наступило.");
  check(tx.operations.length > 0 && tx.operations.length <= 100);
  const memo = tx.memo;
  let note = "нет";
  if (memo.type === "text") {
    const value = memo.value;
    note = readable(
      typeof value === "string"
        ? value
        : new TextDecoder("utf-8", { fatal: true, ignoreBOM: true }).decode(
            value as Uint8Array,
          ),
    );
  } else if (memo.type === "id") note = "ID " + memo.value;
  else if (memo.type !== "none") {
    check(memo.value instanceof Uint8Array);
    note = memo.type + " " + hex(memo.value);
  }
  const operations = tx.operations.map((op, i) => {
    const from = op.source ?? tx.source;
    const wire = body.operations[i].body;
    switch (op.type) {
      case "payment":
        return {
          from,
          title: "Перевод",
          lines: [
            op.amount + " " + asset(op.asset),
            "Получатель · " + op.destination,
          ],
        };
      case "createAccount":
        return {
          from,
          title: "Создание аккаунта",
          lines: [
            op.startingBalance + " XLM",
            "Новый аккаунт · " + op.destination,
          ],
        };
      case "manageData":
        return {
          from,
          title: op.value == null ? "Удаление данных" : "Запись данных",
          lines: [
            readable(op.name),
            ...(op.value == null ? [] : ["HEX · " + hex(op.value)]),
          ],
        };
      case "changeTrust":
        check(op.line instanceof Asset);
        return {
          from,
          title:
            op.limit === "0.0000000"
              ? "Закрытие трастлайна"
              : "Изменение трастлайна",
          lines: [asset(op.line), "Лимит · " + op.limit],
        };
      case "pathPaymentStrictSend":
      case "pathPaymentStrictReceive":
        return {
          from,
          title: "Обмен с переводом",
          lines: [
            (op.type === "pathPaymentStrictSend"
              ? "Отдать · " + op.sendAmount
              : "Отдать не более " + op.sendMax) +
              " " +
              asset(op.sendAsset),
            (op.type === "pathPaymentStrictSend"
              ? "Получить не менее " + op.destMin
              : "Получить · " + op.destAmount) +
              " " +
              asset(op.destAsset),
            ...op.path.map((a) => "Через · " + asset(a)),
            "Получатель · " + op.destination,
          ],
        };
      case "manageSellOffer":
      case "manageBuyOffer": {
        check(
          wire.type === "manageSellOffer" || wire.type === "manageBuyOffer",
        );
        const price =
          wire.type === "manageSellOffer"
            ? wire.manageSellOfferOp.price
            : wire.manageBuyOfferOp.price;
        const sell = op.type === "manageSellOffer";
        const amount = sell ? op.amount : op.buyAmount;
        return {
          from,
          title:
            op.offerId === "0"
              ? "Создание ордера"
              : /^0(\.0+)?$/.test(amount)
                ? "Отмена ордера"
                : "Изменение ордера",
          lines: [
            "Ордер · " + op.offerId,
            (sell ? "Продать · " : "Купить · ") +
              amount +
              " " +
              asset(sell ? op.selling : op.buying),
            "Цена за единицу · " +
              price.n +
              "/" +
              price.d +
              " " +
              asset(sell ? op.buying : op.selling),
          ],
        };
      }
      default:
        throw new PaymentError(
          "Операция " +
            (i + 1) +
            " (" +
            op.type +
            ") пока не поддерживается. XDR не подписан.",
        );
    }
  });
  return {
    tx,
    view: {
      raw,
      source: tx.source,
      sequence: tx.sequence,
      fee: tx.fee,
      feeXlm: (Number(tx.fee) / 10000000).toFixed(7),
      highFee: BigInt(tx.fee) > 100000n,
      note,
      operations,
      expires: end
        ? new Date(end * 1000).toISOString()
        : "Без ограничения срока",
      hash: hex(tx.hash()),
      count: tx.signatures.length,
    },
  };
}

function hasSignature(tx: Transaction, key: Keypair) {
  const hash = tx.hash();
  return tx.signatures.some(
    (s) => s.signature.value.length === 64 && key.verify(hash, s.signature),
  );
}

export function inspectXdr(raw: string, signer: string) {
  try {
    const { tx, view } = decode(raw.trim());
    if (hasSignature(tx, Keypair.fromPublicKey(signer)))
      throw new PaymentError("Этот кошелёк уже подписал транзакцию.");
    if (view.count >= 20)
      throw new PaymentError("Нет места для дополнительной подписи.");
    return view;
  } catch (error) {
    if (error instanceof PaymentError) throw error;
    throw new PaymentError(
      "Не удалось разобрать XDR. Проверьте данные и формат транзакции.",
    );
  }
}

export function cosign(raw: string, key: Keypair) {
  const view = inspectXdr(raw, key.publicKey());
  const tx = new Transaction(view.raw, networkPassphrase);
  tx.sign(key);
  const signed = tx.toXDR();
  check(externalHash(signed, key.publicKey(), view.raw) === view.hash);
  return signed;
}

export function externalHash(signed: string, signer: string, original: string) {
  const { tx, view } = decode(signed);
  const before = decode(original);
  check(view.hash === before.view.hash && view.count === before.view.count + 1);
  for (const [i, prior] of before.tx.signatures.entries()) {
    const current = tx.signatures[i];
    check(
      hex(current.hint.value) === hex(prior.hint.value) &&
        hex(current.signature.value) === hex(prior.signature.value),
    );
  }
  check(
    Keypair.fromPublicKey(signer).verify(
      tx.hash(),
      tx.signatures[view.count - 1].signature,
    ),
  );
  return view.hash;
}
