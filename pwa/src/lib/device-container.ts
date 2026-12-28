import { get, set, del } from "idb-keyval";
import {
  api,
  existing,
  decode,
  encode,
  assertion,
  signRequest,
  linkNetwork,
  type Grant,
} from "./link";
import { key, check, PaymentError } from "./domain";
import { cosign, inspectXdr } from "./external";

const bytes = (s: string) => new TextEncoder().encode(s);
const slot = (g: Grant) =>
  "mtl-public/device-wrap/" + g.grantId + "/" + g.version;
type Mode = "local" | "remote";
type RecordKey = {
  privateKey: CryptoKey;
  recipient: string;
  mode: Mode;
  rid: string;
  code: string;
  active: boolean;
};
export async function record(g: Grant): Promise<RecordKey | undefined> {
  return get(slot(g));
}
async function request(
  g: Grant,
  action: Mode | "fetch" | "remove",
  recipient: string,
  digest = "0".repeat(64),
) {
  const binding = await existing();
  check(
    binding &&
      linkNetwork === "mainnet" &&
      g.kind === "paid" &&
      g.capabilities.includes("inbox"),
  );
  const { nonce } = await api("session/challenge", { action: "container" });
  const proof = await signRequest(
    binding,
    "container",
    [nonce, g.grantId, action, recipient, digest].join("."),
  );
  const { challenge, credential } = await api(
    "container/options",
    { action, grant: g.grantId, recipient, digest },
    { "X-MTL-Nonce": nonce, "X-MTL-Proof": proof },
  );
  const response = await api("container/finish", {
    challenge,
    credential: await assertion(challenge, credential),
  });
  check((await existing())?.device === binding.device);
  return { ...response, device: binding.device };
}
const label = (device: string, address: string, mode: Mode) =>
  ["mtl", "mainnet", "v1", device, address, mode].join(".");
export async function enroll(g: Grant, mode: Mode) {
  const pair = await crypto.subtle.generateKey(
    {
      name: "RSA-OAEP",
      modulusLength: 3072,
      publicExponent: new Uint8Array([1, 0, 1]),
      hash: "SHA-256",
    },
    false,
    ["encrypt", "decrypt"],
  );
  const recipient = encode(
    await crypto.subtle.exportKey("spki", pair.publicKey),
  );
  const { rid, device } = await request(g, mode, recipient);
  const hash = await crypto.subtle.digest(
    "SHA-256",
    bytes([label(device, g.address, mode), recipient, rid].join(".")),
  );
  const code = Array.from(new Uint8Array(hash).slice(0, 6), (b) =>
    b.toString(16).padStart(2, "0"),
  ).join("");
  const entry = {
    rid,
    mode,
    code,
    recipient,
    privateKey: pair.privateKey,
    active: false,
  };
  await set(slot(g), entry);
  return entry;
}
export async function remove(g: Grant) {
  const entry = await record(g);
  check(entry);
  await request(g, "remove", entry.recipient);
  await del(slot(g));
}
async function open<T>(
  g: Grant,
  digest: string | undefined,
  use: (k: ReturnType<typeof key>) => T,
): Promise<T> {
  const entry = await record(g);
  check(entry);
  const { device, ciphertext, mode } = await request(
    g,
    "fetch",
    entry.recipient,
    digest,
  );
  check(mode === entry.mode);
  const raw = new Uint8Array(
    await crypto.subtle.decrypt(
      { name: "RSA-OAEP", label: bytes(label(device, g.address, mode)) },
      entry.privateKey,
      decode(ciphertext),
    ),
  );
  try {
    const k = key(new TextDecoder().decode(raw));
    if (k.publicKey() !== g.address)
      throw new PaymentError("Ключ не соответствует выбранному адресу.");
    return await use(k);
  } finally {
    raw.fill(0);
  }
}
export async function complete(
  g: Grant,
  save: (secret: string) => Promise<void>,
) {
  const entry = await record(g);
  check(entry && !entry.active);
  await open(g, undefined, async (k) => {
    if (entry.mode === "local") {
      await save(k.secret());
      await del(slot(g));
    } else await set(slot(g), { ...entry, active: true });
  });
}
export async function deviceSign(g: Grant, raw: string) {
  const entry = await record(g);
  check(entry?.active && entry.mode === "remote");
  const view = inspectXdr(raw, g.address);
  return open(g, view.hash, (k) => cosign(raw, k));
}
