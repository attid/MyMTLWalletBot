import { address, check, key } from "./domain";
import { encode, decode } from "./link";
const bytes = (s: string) => new TextEncoder().encode(s);
const random = (n: number) => crypto.getRandomValues(new Uint8Array(n)).buffer;
export const recoveryCode = () => encode(random(32));
export const digest = async (s: string) =>
  encode(await crypto.subtle.digest("SHA-256", bytes(s)));
function field(s: string, n: number) {
  const value = decode(s);
  check(value.length === n && encode(value.buffer) === s);
  return value;
}
function aes(raw: ArrayBuffer) {
  return crypto.subtle.importKey("raw", raw, "AES-GCM", false, [
    "encrypt",
    "decrypt",
  ]);
}
function params(meta: string[], purpose: string, iv: string) {
  return {
    name: "AES-GCM",
    iv: field(iv, 12),
    additionalData: bytes(
      JSON.stringify([...meta.slice(0, 2), purpose, ...meta.slice(2)]),
    ),
  };
}
export async function pack(
  k: ReturnType<typeof key>,
  code: string,
  owner: string,
  device: string,
) {
  const meta = [
    "mtl-remote-v1",
    "A256GCM",
    "stellar-testnet",
    owner,
    device,
    k.publicKey(),
    encode(random(16)),
  ];
  const raw = random(32),
    secretIv = encode(random(12)),
    wrapIv = encode(random(12));
  try {
    const secret = await crypto.subtle.encrypt(
      params(meta, "secret", secretIv),
      await aes(raw),
      bytes(k.secret()),
    );
    const wrap = await crypto.subtle.encrypt(
      params(meta, "wrap", wrapIv),
      await aes(field(code, 32).buffer),
      raw,
    );
    const box = JSON.stringify([
      ...meta,
      secretIv,
      encode(secret),
      wrapIv,
      encode(wrap),
    ]);
    check((await unpack(box, code)).publicKey() === k.publicKey());
    return box;
  } finally {
    new Uint8Array(raw).fill(0);
  }
}
export function parse(box: string) {
  check(box.length <= 4096);
  const row = JSON.parse(box);
  check(
    Array.isArray(row) &&
      row.length === 11 &&
      row.every((s) => typeof s === "string") &&
      JSON.stringify(row) === box,
  );
  const [v, alg, net, owner, device, a, id] = row;
  check(
    v === "mtl-remote-v1" && alg === "A256GCM" && net === "stellar-testnet",
  );
  field(owner, 32);
  field(device, 24);
  address(a);
  field(id, 16);
  return { a, id, row: row as string[] };
}
export async function unpack(box: string, code: string) {
  const { row, a } = parse(box),
    meta = row.slice(0, 7);
  const raw = await crypto.subtle.decrypt(
    params(meta, "wrap", row[9]),
    await aes(field(code, 32).buffer),
    field(row[10], 48),
  );
  try {
    const secret = await crypto.subtle.decrypt(
      params(meta, "secret", row[7]),
      await aes(raw),
      field(row[8], 72),
    );
    try {
      const k = key(new TextDecoder().decode(secret));
      check(k.publicKey() === a);
      return k;
    } finally {
      new Uint8Array(secret).fill(0);
    }
  } finally {
    new Uint8Array(raw).fill(0);
  }
}
