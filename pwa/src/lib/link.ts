import { isTestnet, networkPassphrase } from "./stellar-network";
import { Keypair, Transaction } from "@stellar/stellar-sdk/base";
import { address, check, review, PaymentError } from "./domain";
import { get, update } from "idb-keyval";
export const linkNetwork = isTestnet ? "testnet" : "mainnet";
const domain = "mtl-" + linkNetwork;
const storage = linkNetwork + "-installation-v1";
type Binding = { key: CryptoKey; device: string; count: number };
export const encode = (bytes: ArrayBuffer) =>
  btoa(String.fromCharCode(...new Uint8Array(bytes)))
    .replaceAll("+", "-")
    .replaceAll("/", "_")
    .replace(/=+$/, "");
export const decode = (s: string) =>
  Uint8Array.from(atob(s.replaceAll("-", "+").replaceAll("_", "/")), (c) =>
    c.charCodeAt(0),
  );
let bot = "";
export function telegramLink(payload: string) {
  return bot && /^[A-Za-z0-9_-]{1,64}$/.test(payload)
    ? "https://t.me/" + bot + "?start=" + payload
    : "";
}
export function hasPasskeyApi() {
  return (
    typeof PublicKeyCredential !== "undefined" &&
    typeof navigator.credentials?.create === "function" &&
    typeof navigator.credentials?.get === "function"
  );
}
export async function available() {
  if (!isTestnet && location.origin !== "https://app.eurmtl.me") return false;
  if (
    location.protocol !== "https:" ||
    (isTestnet && import.meta.env?.VITE_ANDROID === "1") ||
    !globalThis.crypto?.subtle
  )
    return false;
  const r = await fetch("/api/v1/capabilities", {
    redirect: "error",
    signal: AbortSignal.timeout(5000),
    cache: "no-store",
    credentials: "omit",
  });
  if (!r.ok) return false;
  const caps = await r.json();
  bot =
    !isTestnet &&
    typeof caps.bot === "string" &&
    /^[a-zA-Z0-9_]{2,29}bot$/i.test(caps.bot)
      ? caps.bot
      : "";
  return (
    caps.network === linkNetwork &&
    (isTestnet || typeof caps.signing === "boolean") &&
    caps.linking === true &&
    caps.origin === location.origin &&
    caps.rpId === location.hostname
  );
}
async function request(path: string, data: object) {
  const r = await fetch("/api/v1/link/" + path, {
    signal: AbortSignal.timeout(20000),
    method: "POST",
    redirect: "error",
    credentials: "omit",
    headers: {
      "Content-Type": "application/json",
      "X-MTL-Client": linkNetwork,
    },
    body: JSON.stringify(data),
  });
  if (!r.ok) throw Error(String(r.status));
  return r.json();
}
type Pending = Binding & { credential: string; started: number };
// Keep the legacy binding at the top level while a replacement is pending.
type Installation = (Binding | { device?: never }) & { pending?: Pending };
export async function existing(): Promise<Binding | undefined> {
  const record = await get<Installation>(storage);
  return record?.device ? record : undefined;
}

async function settle(device: string, confirmed: boolean) {
  await update<Installation>(storage, (value) => {
    const pending = value?.pending;
    if (pending?.device !== device) {
      check(value?.device === device);
      return value;
    }
    if (confirmed) return { device, key: pending.key, count: pending.count };
    return value?.device
      ? { device: value.device, key: value.key, count: value.count }
      : {};
  });
}

// A lost finish response must not replay the approval or discard the old device.
export async function recoverLink() {
  const pending = (await get<Installation>(storage))?.pending;
  if (!pending) return;
  try {
    const result = await api("session/start", { device: pending.device });
    check(result.credential === pending.credential);
    await settle(pending.device, true);
  } catch (error) {
    if (
      error instanceof Error &&
      error.message === "401" &&
      Date.now() - pending.started > 180000
    ) {
      await settle(pending.device, false);
      return;
    }
    throw new PaymentError(
      "Не удалось проверить регистрацию устройства. Обновите страницу через несколько минут.",
    );
  }
}
export async function startLink(
  label: string,
  copy_target?: { address: string; recipient: string },
) {
  if (!copy_target && hasPasskeyApi()) await recoverLink();
  const pair = await crypto.subtle.generateKey(
    { name: "ECDSA", namedCurve: "P-256" },
    false,
    ["sign", "verify"],
  );
  const key = encode(await crypto.subtle.exportKey("raw", pair.publicKey));
  const { rid, code, fingerprint, expires } = (await request("start", {
    key,
    label,
    copy_target,
  })) as { rid: string; code: string; fingerprint: string; expires?: number };
  const prove = async (message: string) =>
    encode(
      await crypto.subtle.sign(
        { name: "ECDSA", hash: "SHA-256" },
        pair.privateKey,
        new TextEncoder().encode(message),
      ),
    );
  const status = async () =>
    request("status", {
      rid,
      proof: await prove(domain + ".status." + rid),
    });
  return {
    rid,
    code,
    fingerprint,
    status,
    expires: expires ? expires * 1000 : Date.now() + 120000,
    async watch() {
      const result = await request("status", {
        rid,
        watch: true,
        proof: await prove(domain + ".watch." + rid),
      });
      if (result.state === "pending")
        throw new PaymentError("Сначала подтвердите выбор в Telegram.");
      const rows: unknown = result.addresses;
      check(Array.isArray(rows) && rows.length > 0 && rows.length <= 100);
      return [
        ...new Set(
          rows.map((a: unknown) => {
            check(typeof a === "string");
            return address(a);
          }),
        ),
      ];
    },
    async finish() {
      const { state, challenge, device, count } = await status();
      if (state !== "approved") throw Error(state);
      check(
        typeof device === "string" &&
          /^[A-Za-z0-9_-]{32}$/.test(device) &&
          Number.isInteger(count) &&
          count > 0,
      );
      const c = (await navigator.credentials.create({
        publicKey: {
          challenge: decode(challenge),
          rp: {
            name: isTestnet ? "MTL Testnet" : "MTL Wallet",
            id: location.hostname,
          },
          user: { id: decode(rid), name: label, displayName: label },
          pubKeyCredParams: [
            { type: "public-key", alg: -7 },
            { type: "public-key", alg: -257 },
          ],
          authenticatorSelection: { userVerification: "required" },
          timeout: 60000,
        },
      })) as PublicKeyCredential;
      const response = c.response as AuthenticatorAttestationResponse;
      const rawId = encode(c.rawId);
      const credential = {
        id: c.id,
        rawId,
        type: c.type,
        response: {
          clientDataJSON: encode(response.clientDataJSON),
          attestationObject: encode(response.attestationObject),
        },
      };
      const proof = await prove(
        domain + ".finish." + rid + "." + challenge + "." + rawId,
      );
      try {
        await update<Installation>(storage, (value) => {
          check(!value?.pending);
          return {
            ...value,
            pending: {
              device,
              count,
              credential: rawId,
              key: pair.privateKey,
              started: Date.now(),
            },
          };
        });
      } catch {
        throw new PaymentError(
          "Не удалось сохранить ключ устройства. Подключение не завершено. Проверьте доступ к хранилищу.",
        );
      }
      try {
        const result = await request("finish", { rid, credential, proof });
        check(result.device === device && result.count === count);
        await settle(device, true);
      } catch (error) {
        if (
          error instanceof Error &&
          ["403", "409", "410", "422"].includes(error.message)
        ) {
          await settle(device, false);
          throw error;
        }
        await recoverLink();
        check((await existing())?.device === device);
      }
      return count as number;
    },
  };
}

export type Grant = {
  grantId: string;
  address: string;
  name?: string;
  kind: "free" | "paid" | "watch";
  capabilities: string[];
  version: number;
};
export async function api(
  path: string,
  body?: object,
  headers: Record<string, string> = {},
) {
  const response = await fetch("/api/v1/" + path, {
    method: body ? "POST" : "GET",
    credentials: "same-origin",
    redirect: "error",
    cache: "no-store",
    headers: {
      "Content-Type": "application/json",
      "X-MTL-Client": linkNetwork,
      ...headers,
    },
    body: body ? JSON.stringify(body) : undefined,
    signal: AbortSignal.timeout(10000),
  });
  if (
    response.status === 422 &&
    (path === "sign/prepare" || path === "sign/confirm")
  ) {
    const { code } = await response.json();
    if (code === "free_xlm")
      throw new PaymentError(
        "Сервер отклонил перевод XLM с бесплатного кошелька.",
      );
    if (code === "free_reserve")
      throw new PaymentError(
        "Недостаточно свободных XLM для нового ордера или трастлайна.",
      );
    if (code === "free_policy")
      throw new PaymentError(
        "Сервер отклонил операцию по правилам бесплатного кошелька.",
      );
    throw new PaymentError(
      "Сервер не принял XDR. Проверьте формат операции и срок действия.",
    );
  }
  if (response.status === 403 && path === "sign/prepare")
    throw new PaymentError(
      "Сервер отказал в подписи. Проверьте права устройства и доступный баланс.",
    );
  if (!response.ok) throw Error(String(response.status));
  return response.json();
}
export async function signRequest(
  binding: Binding,
  action: string,
  nonce: string,
) {
  return encode(
    await crypto.subtle.sign(
      { name: "ECDSA", hash: "SHA-256" },
      binding.key,
      new TextEncoder().encode(
        [domain, action, binding.device, nonce].join("."),
      ),
    ),
  );
}
export async function login() {
  const binding = await existing();
  if (!binding) throw Error("missing");
  const { device } = binding;
  const { challenge, credential } = await api("session/start", { device });
  await api("session/finish", {
    device,
    challenge,
    proof: await signRequest(binding, "login", challenge),
    credential: await assertion(challenge, credential),
  });
}
export async function assertion(challenge: string, credential?: string) {
  const c = (await navigator.credentials.get({
    publicKey: {
      challenge: decode(challenge),
      rpId: location.hostname,
      userVerification: "required",
      timeout: 60000,
      allowCredentials: credential
        ? [{ type: "public-key", id: decode(credential) }]
        : [],
    },
  })) as PublicKeyCredential;
  const response = c.response as AuthenticatorAssertionResponse;
  return {
    id: c.id,
    rawId: encode(c.rawId),
    type: c.type,
    response: {
      clientDataJSON: encode(response.clientDataJSON),
      authenticatorData: encode(response.authenticatorData),
      signature: encode(response.signature),
      userHandle: response.userHandle ? encode(response.userHandle) : null,
    },
  };
}
export async function session(action: "wallets" | "logout") {
  const binding = await existing();
  if (!binding) throw Error("missing");
  const { nonce } = await api("session/challenge", { action });
  const headers = {
    "X-MTL-Nonce": nonce,
    "X-MTL-Proof": await signRequest(binding, action, nonce),
  };
  if (action === "logout") {
    await api("session/logout", {}, headers);
    return { wallets: [], expiresIn: 0, canManage: false };
  }
  const result = (await api("wallets", undefined, headers)) as {
    wallets: Grant[];
    expiresIn: number;
    canManage: boolean;
  };
  if (!isTestnet)
    check(
      result.wallets.every(
        (g) =>
          g.capabilities.includes("view") &&
          g.capabilities.every(
            (c) =>
              c === "view" ||
              ((g.kind === "watch" || g.kind === "paid") && c === "inbox") ||
              (g.kind === "free" && (c === "payment" || c === "swap")),
          ),
      ),
    );
  return result;
}
export const alias = (g: Grant) =>
  localStorage.getItem("alias/" + g.grantId) || g.name || "Кошелёк";
export function renameGrant(g: Grant, name: string) {
  localStorage.setItem("alias/" + g.grantId, name.trim().slice(0, 32));
}

export async function serverSign(grant: Grant, raw: string) {
  const binding = await existing();
  check(
    binding && grant.kind === "free" && grant.capabilities.includes("payment"),
  );
  const tx = new Transaction(raw, networkPassphrase);
  const hash = Array.from(tx.hash(), (b) =>
    b.toString(16).padStart(2, "0"),
  ).join("");
  const { nonce } = await api("session/challenge", { action: "prepare" });
  const item = await api(
    "sign/prepare",
    { grantId: grant.grantId, unsignedXdr: raw },
    {
      "X-MTL-Nonce": nonce,
      "X-MTL-Proof": await signRequest(
        binding,
        "prepare",
        nonce + "." + grant.grantId + "." + hash,
      ),
    },
  );
  const expected = encode(
    await crypto.subtle.digest(
      "SHA-256",
      new TextEncoder().encode(
        [
          domain,
          "payment",
          item.requestId,
          binding.device,
          grant.grantId,
          hash,
        ].join("."),
      ),
    ),
  );
  check(
    item.network === linkNetwork &&
      item.finalXdr === raw &&
      item.txHash === hash &&
      item.challenge === expected &&
      item.expiresAt > Date.now() / 1000,
  );
  const credential = await assertion(expected, item.credential);
  const proof = await signRequest(binding, "payment", expected);
  let result;
  try {
    result = await api("sign/confirm", {
      requestId: item.requestId,
      credential,
      proof,
    });
  } catch (error) {
    if (error instanceof PaymentError) throw error;
    const { nonce } = await api("session/challenge", { action: "status" });
    const status = await api(
      "sign/status",
      { requestId: item.requestId },
      {
        "X-MTL-Nonce": nonce,
        "X-MTL-Proof": await signRequest(
          binding,
          "status",
          nonce + "." + item.requestId,
        ),
      },
    ).catch(() => null);
    if (status?.state === "signed" && status.txHash === hash)
      throw new PaymentError(
        "Подпись создана, ответ потерян. Платёж не отправлен. Хеш " + hash,
      );
    throw error;
  }
  const signed = new Transaction(result.signedXdr, networkPassphrase);
  const key = Keypair.fromPublicKey(grant.address);
  check(
    result.txHash === hash &&
      signed.hash().every((b, i) => b === tx.hash()[i]) &&
      signed.signatures.length === 1 &&
      key.verify(tx.hash(), signed.signatures[0].signature),
  );
  check(tx.source === grant.address);
  if (tx.operations[0]?.type === "payment") review(raw, grant.address);
  return signed.toXDR();
}

export type InboxItem = {
  requestId: string;
  source: string;
  network: string;
  purpose: string;
  unsignedXdr: string;
  txHash: string;
  expires: number;
  state:
    | "pending"
    | "accepted"
    | "queued"
    | "sending"
    | "sent"
    | "rejected"
    | "unknown";
};
const hex = (bytes: Uint8Array) =>
  Array.from(bytes, (b) => b.toString(16).padStart(2, "0")).join("");
export function reviewRequest(item: InboxItem) {
  const details = review(item.unsignedXdr, item.source);
  const tx = new Transaction(item.unsignedXdr, networkPassphrase);
  check(
    item.network === linkNetwork &&
      item.purpose === "payment" &&
      !details.issuer &&
      !details.memo &&
      item.expires === Number(tx.timeBounds?.maxTime) &&
      item.txHash === hex(tx.hash()),
  );
  return details;
}
export async function inbox(reply?: { requestId: string; signedXdr: string }) {
  const binding = await existing();
  check(binding);
  const action = reply ? "reply" : "inbox";
  const { nonce } = await api("session/challenge", { action });
  const suffix = reply
    ? "." +
      reply.requestId +
      "." +
      hex(
        new Uint8Array(
          await crypto.subtle.digest(
            "SHA-256",
            new TextEncoder().encode(reply.signedXdr),
          ),
        ),
      )
    : "";
  const response = await api(
    reply ? "inbox/reply" : "inbox/list",
    reply ?? {},
    {
      "X-MTL-Nonce": nonce,
      "X-MTL-Proof": await signRequest(binding, action, nonce + suffix),
    },
  );
  return (reply ? [response] : response.items) as InboxItem[];
}

export type DeviceList = {
  current: string;
  devices: Record<
    string,
    {
      label: string;
      fingerprint: string;
      manager: boolean;
      created: string | null;
      login: string | null;
      hidden: number;
      grants: { id: string; address: string; permissions: string[] }[];
    }
  >;
};
export type Revocation = {
  action: "revoke_all" | "revoke_others" | "revoke_device" | "revoke_grant";
  target: string;
  grant: string;
};
async function deviceOptions(action: string, target = "", grant = "") {
  const binding = await existing();
  check(binding);
  const { nonce } = await api("session/challenge", { action: "devices" });
  const proof = await signRequest(
    binding,
    "devices",
    [nonce, action, target, grant].join("."),
  );
  return api(
    "devices/options",
    { action, target, grant },
    { "X-MTL-Nonce": nonce, "X-MTL-Proof": proof },
  );
}
export async function devices(): Promise<DeviceList> {
  return deviceOptions("devices");
}
export async function revoke({
  action,
  target,
  grant,
}: Revocation): Promise<boolean> {
  const { challenge, credential } = await deviceOptions(action, target, grant);
  const result = await api("devices/finish", {
    challenge,
    credential: await assertion(challenge, credential),
  });
  return result.disconnected;
}
