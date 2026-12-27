import { networkPassphrase, networkLabel } from "./stellar-network";
import {
  Asset,
  Keypair,
  Memo,
  Transaction,
  xdr,
} from "@stellar/stellar-sdk/base";
import { parse } from "smol-toml";
import peers from "../../sep7-origins.js";
import { parseAsset } from "./assets";
import {
  address,
  check,
  PaymentError,
  units,
  requireFunds,
  validateMemo,
} from "./domain";
import { balance, build } from "./network";
import { inspectXdr, externalHash } from "./external";

function fail(message: string): never {
  throw new PaymentError(message);
}
function allowed(value: string, domain: string) {
  const u = new URL(value);
  if (
    !peers.some((p) => p === u.origin) ||
    u.username ||
    u.password ||
    u.hash ||
    !value.startsWith(u.origin + "/") ||
    (domain && u.origin !== "https://" + domain) ||
    /[\s\\]/u.test(value)
  )
    fail("Адрес возврата не разрешён на этом стенде.");
  return u.href;
}
function bytes(value: string) {
  const result = atob(value);
  check(btoa(result) === value);
  return Uint8Array.from(result, (c) => c.charCodeAt(0));
}
const opts = {
  credentials: "omit",
  redirect: "error",
  cache: "no-store",
  referrerPolicy: "no-referrer",
} as const;

async function authenticate(uri: string, domain: string, signature: string) {
  try {
    check(/^[a-z0-9-]+(\.[a-z0-9-]+)+$/.test(domain));
    const url = allowed(
      "https://" + domain + "/.well-known/stellar.toml",
      domain,
    );
    const r = await fetch(url, { ...opts, signal: AbortSignal.timeout(8000) });
    check(r.ok);
    check(Number(r.headers.get("Content-Length") ?? 0) <= 100000);
    const data = await r.text();
    check(data.length <= 100000);
    const key = parse(data).URI_REQUEST_SIGNING_KEY;
    check(typeof key === "string");
    const i = uri.lastIndexOf("&signature=");
    check(i > 0 && !uri.slice(i + 1).includes("&"));
    const text = new TextEncoder().encode(
      "stellar.sep.7 - URI Scheme" + uri.slice(0, i),
    );
    const payload = new Uint8Array(36 + text.length);
    payload[35] = 4;
    payload.set(text, 36);
    check(Keypair.fromPublicKey(key).verify(payload, bytes(signature)));
  } catch {
    fail("Не удалось подтвердить подпись источника SEP-7. Запрос отклонён.");
  }
}

export function parseUri(uri: string) {
  check(uri.length <= 98304);
  const match = /^web\+stellar:(pay|tx)\?([^#\s]+)$/.exec(uri);
  check(match);
  const pay = match[1] === "pay";
  const fields = new Set([
    "callback",
    "return_url",
    "network_passphrase",
    "origin_domain",
    "signature",
    "msg",
    ...(pay
      ? [
          "amount",
          "destination",
          "asset_code",
          "asset_issuer",
          "memo",
          "memo_type",
        ]
      : ["xdr", "replace", "pubkey"]),
  ]);
  const params = new Map<string, string>();
  for (const pair of match[2].split("&")) {
    const at = pair.indexOf("=");
    const k = pair.slice(0, at);
    const value = decodeURIComponent(pair.slice(at + 1).replaceAll("+", " "));
    check(
      at > 0 &&
        fields.has(k) &&
        !params.has(k) &&
        value &&
        !/[\p{C}]/u.test(value),
    );
    params.set(k, value);
  }
  const field = (k: string) => params.get(k) ?? "";
  const net = field("network_passphrase");
  if (net && net !== networkPassphrase)
    fail("Эта ссылка предназначена для другой сети.");
  const domain = field("origin_domain"),
    signature = field("signature");
  if (!!domain !== !!signature)
    fail("Для проверки источника нужны домен и подпись SEP-7.");
  const callback = field("callback");
  check(!callback || callback.startsWith("url:"));
  const target = callback ? allowed(callback.slice(4), domain) : "";
  const back = field("return_url") ? allowed(field("return_url"), domain) : "";
  check(!back || (target && new URL(back).origin === new URL(target).origin));
  return {
    pay,
    field,
    domain,
    signature,
    target,
    back,
    missingNetwork: !net,
    needsAmount: pay && !field("amount"),
  };
}

function rewrite(
  raw: string,
  changes: Partial<Pick<xdr.Transaction, "sourceAccount" | "seqNum" | "memo">>,
) {
  const original = new Transaction(raw, networkPassphrase);
  const env = original.toEnvelope();
  if (original.signatures.length)
    fail("Нельзя менять уже подписанную транзакцию.");
  check(env.type === "envelopeTypeTx" && original.toXDR() === raw);
  const tx = new xdr.Transaction({ ...env.v1.tx, ...changes });
  return new Transaction(
    xdr.TransactionEnvelope.envelopeTypeTx(
      new xdr.TransactionV1Envelope({ tx, signatures: [] }),
    ),
    networkPassphrase,
  ).toXDR();
}
async function payXdr(field: (k: string) => string, a: string, amount: string) {
  const dest = address(field("destination"));
  const code = field("asset_code"),
    issuer = field("asset_issuer");
  check(issuer ? code : !code || code === "XLM");
  const asset = issuer ? new Asset(code, address(issuer)) : Asset.native();
  const memo = field("memo"),
    type = field("memo_type") || "MEMO_TEXT";
  check(!field("memo_type") || memo);
  const raw = await build(
    a,
    dest,
    field("amount") || amount,
    asset.toString(),
    type === "MEMO_TEXT" ? memo : "",
  );
  if (type === "MEMO_TEXT") return raw;
  const m =
    type === "MEMO_ID" && /^\d+$/.test(memo)
      ? Memo.id(memo)
      : type === "MEMO_HASH"
        ? Memo.hash(bytes(memo))
        : type === "MEMO_RETURN"
          ? Memo.return(bytes(memo))
          : fail("Неизвестный формат Memo.");
  return rewrite(raw, { memo: m.toXdrObject() });
}

export async function prepareUri(
  uri: string,
  a: string,
  amount: string,
  acceptNetwork: boolean,
) {
  try {
    const {
      pay,
      field,
      domain,
      signature,
      target,
      back,
      missingNetwork,
      needsAmount,
    } = parseUri(uri);
    if (missingNetwork && !acceptNetwork)
      fail("Подтвердите использование " + networkLabel + ".");
    if (needsAmount && !amount) fail("Введите сумму.");
    if (domain) await authenticate(uri, domain, signature);
    if (field("pubkey") && field("pubkey") !== a)
      fail("В запросе указан другой подписант.");
    let raw = pay ? await payXdr(field, a, amount) : field("xdr");
    const replacement = field("replace");
    if (replacement) {
      if (
        !/^sourceAccount:([A-Za-z][A-Za-z0-9_]*);\1:[^;,]+$/.test(replacement)
      )
        fail("Поддерживается только замена источника транзакции.");
      const seq = BigInt((await balance(a)).seq) + 1n;
      raw = rewrite(raw, {
        sourceAccount: Keypair.fromPublicKey(a).xdrMuxedAccount(),
        seqNum: seq,
      });
    }
    const view = inspectXdr(raw, a);
    return { view, target, back, domain, replaced: !!replacement };
  } catch (e) {
    if (e instanceof PaymentError) throw e;
    fail("Не удалось обработать ссылку SEP-7. Проверьте параметры и сеть.");
  }
}
export type RequestInfo = Awaited<ReturnType<typeof prepareUri>>;
export async function deliver(
  info: RequestInfo,
  signed: string,
  signer: string,
) {
  const url = allowed(info.target, info.domain);
  check(externalHash(signed, signer, info.view.raw) === info.view.hash);
  const response = await fetch(url, {
    ...opts,
    method: "POST",
    body: new URLSearchParams({ xdr: signed }),
    signal: AbortSignal.timeout(12000),
  });
  if (!response.ok) fail("Сервис не подтвердил получение XDR.");
}

export function paymentUri(
  destination: string,
  id: string,
  input: string,
  memo: string,
) {
  const asset = parseAsset(id);
  const amount = input.trim().replace(",", ".");
  const fields = new URLSearchParams({
    destination: address(destination),
    network_passphrase: networkPassphrase,
    asset_code: asset.code,
  });
  if (asset.issuer) fields.set("asset_issuer", asset.issuer);
  if (amount) {
    const n = units(amount);
    requireFunds(
      n > 0n && n <= 9223372036854775807n,
      "Введите положительную сумму в пределах Stellar.",
    );
    fields.set("amount", amount);
  }
  if (memo) {
    validateMemo(memo);
    fields.set("memo_type", "MEMO_TEXT");
    fields.set("memo", memo);
  }
  return "web+stellar:pay?" + fields.toString().replaceAll("+", "%20");
}
