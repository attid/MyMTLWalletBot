import { get, set } from "idb-keyval";
const storage = "testnet-installation-v1";
type Binding = { key: CryptoKey; device: string; count: number };
const encode = (bytes: ArrayBuffer) =>
  btoa(String.fromCharCode(...new Uint8Array(bytes)))
    .replaceAll("+", "-")
    .replaceAll("/", "_")
    .replace(/=+$/, "");
const decode = (s: string) =>
  Uint8Array.from(atob(s.replaceAll("-", "+").replaceAll("_", "/")), (c) =>
    c.charCodeAt(0),
  );
export async function available() {
  if (
    location.origin !== "https://localhost:8443" ||
    typeof PublicKeyCredential === "undefined"
  )
    return false;
  const r = await fetch("/api/v1/capabilities", {
    cache: "no-store",
    credentials: "omit",
  });
  const caps = await r.json();
  return caps.network === "testnet" && caps.linking === true;
}
async function request(path: string, data: object) {
  const r = await fetch("/api/v1/link/" + path, {
    method: "POST",
    redirect: "error",
    credentials: "omit",
    headers: { "Content-Type": "application/json", "X-MTL-Client": "testnet" },
    body: JSON.stringify(data),
  });
  if (!r.ok) throw Error(String(r.status));
  return r.json();
}
export const existing = () => get<Binding>(storage);
export async function startLink(label: string) {
  const pair = await crypto.subtle.generateKey(
    { name: "ECDSA", namedCurve: "P-256" },
    false,
    ["sign", "verify"],
  );
  const key = encode(await crypto.subtle.exportKey("raw", pair.publicKey));
  const { rid, code, fingerprint } = (await request("start", {
    key,
    label,
  })) as { rid: string; code: string; fingerprint: string };
  const prove = async (message: string) =>
    encode(
      await crypto.subtle.sign(
        { name: "ECDSA", hash: "SHA-256" },
        pair.privateKey,
        new TextEncoder().encode(message),
      ),
    );
  return {
    rid,
    code,
    fingerprint,
    async finish() {
      const { state, challenge } = await request("status", {
        rid,
        proof: await prove("mtl-testnet.status." + rid),
      });
      if (state !== "approved") throw Error(state);
      const c = (await navigator.credentials.create({
        publicKey: {
          challenge: decode(challenge),
          rp: { name: "MTL Testnet", id: "localhost" },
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
        "mtl-testnet.finish." + rid + "." + challenge + "." + rawId,
      );
      const { device, count } = await request("finish", {
        rid,
        credential,
        proof,
      });
      await set(storage, { device, key: pair.privateKey, count });
      return count as number;
    },
  };
}
