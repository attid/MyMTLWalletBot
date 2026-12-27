import { api, assertion, decode, encode, existing, signRequest } from "./link";
import { check } from "./domain";
import { parse, digest } from "./container";

export async function options(
  grantId: string,
  action: "save" | "delete" | "list",
  box = "",
  copyId = "",
) {
  const binding = await existing();
  check(binding);
  const { nonce } = await api("session/challenge", { action: "backup" });
  const boxHash = box ? await digest(box) : "";
  const message = [action, grantId, copyId, boxHash].join(".");
  const raw = await crypto.subtle.digest(
    "SHA-256",
    new TextEncoder().encode(message),
  );
  const hash = Array.from(new Uint8Array(raw), (b) =>
    b.toString(16).padStart(2, "0"),
  ).join("");
  return api(
    "backups/options",
    { action, grantId, boxHash, copyId },
    {
      "X-MTL-Nonce": nonce,
      "X-MTL-Proof": await signRequest(binding, "backup", nonce + "." + hash),
    },
  );
}

export async function mutate(
  grant: string,
  box: string,
  id: string,
  live: () => void,
) {
  const { challenge, credential, registration } = await options(
    grant,
    box ? "save" : "delete",
    box,
    id,
  );
  live();
  const proof = await assertion(challenge, credential);
  live();
  let enrolled;
  if (box) {
    const { a, id } = parse(box);
    const name = "Копия " + a.slice(-6) + " · " + id.slice(0, 6);
    const c = (await navigator.credentials.create({
      publicKey: {
        challenge: decode(registration),
        rp: { name: "MTL Testnet", id: location.hostname },
        user: { id: decode(id), name, displayName: name },
        pubKeyCredParams: [
          { type: "public-key", alg: -7 },
          { type: "public-key", alg: -257 },
        ],
        authenticatorSelection: {
          userVerification: "required",
          residentKey: "required",
        },
        timeout: 60000,
      },
    })) as PublicKeyCredential;
    const response = c.response as AuthenticatorAttestationResponse;
    enrolled = {
      id: c.id,
      rawId: encode(c.rawId),
      type: c.type,
      response: {
        clientDataJSON: encode(response.clientDataJSON),
        attestationObject: encode(response.attestationObject),
      },
    };
  }
  live();
  await api("backups/finish", {
    challenge,
    credential: proof,
    registration: enrolled,
    box,
  });
  return enrolled?.rawId;
}
export async function download(credential?: string): Promise<string> {
  const { challenge } = await api("backups/recover", {});
  const { box } = await api("backups/download", {
    challenge,
    credential: await assertion(challenge, credential),
  });
  parse(box);
  return box;
}
