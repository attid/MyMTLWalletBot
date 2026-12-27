import { isTestnet } from "./stellar-network";
const boxVersion = isTestnet ? "testnet-v1" : "stellar-v1";
const rpName = isTestnet ? "MTL Testnet" : "MTL Wallet";
import { argon2id } from "hash-wasm";
import { check, key } from "./domain";
const random = (n: number) => crypto.getRandomValues(new Uint8Array(n));
const encode = (b: Uint8Array) => btoa(String.fromCharCode(...b));
const decode = (s: string) => Uint8Array.from(atob(s), (c) => c.charCodeAt(0));
const bytes = (s: string) => new TextEncoder().encode(s);
type Purpose = "local" | "backup" | "prf" | "member";
type Protector = "app-password" | "app-prf";
async function derive(password: string | ArrayBuffer, salt: Uint8Array) {
  if (typeof password === "string")
    check(password.length >= 12 && password.length <= 256);
  const raw =
    typeof password === "string"
      ? await argon2id({
          password,
          salt,
          memorySize: 65536,
          iterations: 3,
          parallelism: 1,
          hashLength: 32,
          outputType: "binary",
        })
      : new Uint8Array(password);
  return crypto.subtle.importKey("raw", new Uint8Array(raw), "AES-GCM", false, [
    "encrypt",
    "decrypt",
  ]);
}
export async function seal(
  k: ReturnType<typeof key>,
  password: string | ArrayBuffer,
  purpose: Purpose,
) {
  return encrypt(bytes(k.secret()), k.publicKey(), password, purpose);
}
async function encrypt(
  value: Uint8Array<ArrayBuffer>,
  a: string,
  password: string | ArrayBuffer,
  purpose: Purpose | Protector,
) {
  const salt = random(16),
    iv = random(12);
  const header = [boxVersion, purpose, a, encode(salt), encode(iv)];
  const data = await crypto.subtle.encrypt(
    { name: "AES-GCM", iv, additionalData: bytes(JSON.stringify(header)) },
    await derive(password, salt),
    value,
  );
  return JSON.stringify([...header, encode(new Uint8Array(data))]);
}
export async function openBox(
  box: string,
  password: string | ArrayBuffer,
  purpose: Purpose,
) {
  const { a, clear } = await decrypt(box, password, purpose);
  const k = key(new TextDecoder().decode(clear));
  check(k.publicKey() === a);
  return k;
}
async function decrypt(
  box: string,
  password: string | ArrayBuffer,
  purpose: Purpose | Protector,
) {
  check(box.length < 1024);
  const [v, p, a, s, i, c] = JSON.parse(box);
  check(
    v === boxVersion &&
      p === purpose &&
      JSON.stringify([v, p, a, s, i, c]) === box &&
      decode(s).length === 16 &&
      decode(i).length === 12,
  );
  const clear = await crypto.subtle.decrypt(
    {
      name: "AES-GCM",
      iv: decode(i),
      additionalData: bytes(JSON.stringify([v, p, a, s, i])),
    },
    await derive(password, decode(s)),
    decode(c),
  );
  return { a, clear };
}
export async function wrapAppKey(
  raw: ArrayBuffer,
  password: string | ArrayBuffer,
) {
  check(raw.byteLength === 32);
  return encrypt(
    new Uint8Array(raw),
    "app",
    password,
    typeof password === "string" ? "app-password" : "app-prf",
  );
}
export async function unwrapAppKey(
  box: string,
  password: string | ArrayBuffer,
) {
  const { a, clear } = await decrypt(
    box,
    password,
    typeof password === "string" ? "app-password" : "app-prf",
  );
  check(a === "app" && clear.byteLength === 32);
  return clear;
}
export async function prf(a: string, id?: string) {
  const extensions = { prf: { eval: { first: bytes(rpName + " " + a) } } };
  if (!id) {
    const credential = (await navigator.credentials.create({
      publicKey: {
        challenge: random(32),
        rp: { name: rpName },
        user: { id: random(32), name: a, displayName: a },
        pubKeyCredParams: [{ type: "public-key", alg: -7 }],
        authenticatorSelection: { userVerification: "required" },
        extensions,
      },
    })) as PublicKeyCredential;
    id = encode(new Uint8Array(credential.rawId));
  }
  const result = (await navigator.credentials.get({
    publicKey: {
      challenge: random(32),
      allowCredentials: [{ type: "public-key", id: decode(id) }],
      userVerification: "required",
      extensions,
    },
  })) as PublicKeyCredential;
  const secret = result.getClientExtensionResults().prf?.results?.first;
  check(secret instanceof ArrayBuffer && secret.byteLength === 32);
  return { id, secret };
}
