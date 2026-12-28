import { it, expect, vi } from "vitest";
import {
  Account,
  Asset,
  Keypair,
  Networks,
  TransactionBuilder,
  Transaction,
} from "@stellar/stellar-sdk/base";
const mocks = vi.hoisted(() => ({
  api: vi.fn(),
  entries: new Map<string, unknown>(),
}));
vi.mock("idb-keyval", () => ({
  get: (k: string) => mocks.entries.get(k),
  set: (k: string, v: unknown) => mocks.entries.set(k, structuredClone(v)),
  del: (k: string) => mocks.entries.delete(k),
}));
vi.mock("./stellar-network", () => ({
  networkPassphrase: "Public Global Stellar Network ; September 2015",
}));
vi.mock("./link", () => ({
  api: mocks.api,
  existing: async () => ({ device: "phone" }),
  signRequest: async () => "proof",
  assertion: async () => "credential",
  linkNetwork: "mainnet",
  encode: (a: ArrayBuffer) => Buffer.from(a).toString("base64url"),
  decode: (a: string) => new Uint8Array(Buffer.from(a, "base64url")),
}));
import { enroll, complete, deviceSign, record } from "./device-container";
it.each(["local", "remote"] as const)(
  "personal device %s",
  async (mode) => {
    const signer = Keypair.random();
    const grant = {
      grantId: "1",
      version: 1,
      address: signer.publicKey(),
      kind: "paid" as const,
      capabilities: ["view", "inbox"],
    };
    let recipient = "",
      fetches = 0,
      revoked = false;
    mocks.api.mockImplementation(async (path, body) => {
      if (path === "session/challenge") return { nonce: "nonce" };
      if (path === "container/options") {
        recipient = body.recipient;
        return { challenge: "challenge" };
      }
      if (!fetches++) return { rid: "request" };
      if (revoked) throw Error("revoked");
      const pub = await crypto.subtle.importKey(
        "spki",
        Buffer.from(recipient, "base64url"),
        { name: "RSA-OAEP", hash: "SHA-256" },
        false,
        ["encrypt"],
      );
      const cipher = await crypto.subtle.encrypt(
        {
          name: "RSA-OAEP",
          label: new TextEncoder().encode(
            ["mtl", "mainnet", "v1", "phone", grant.address, mode].join("."),
          ),
        },
        pub,
        new TextEncoder().encode(signer.secret()),
      );
      return { ciphertext: Buffer.from(cipher).toString("base64url"), mode };
    });
    const entry = await enroll(grant, mode);
    expect(entry.privateKey.extractable).toBe(false);
    const save = vi.fn(async (_value: string) => {});
    await complete(grant, save);
    if (mode === "local") {
      expect(save).toHaveBeenCalledWith(signer.secret());
      expect(await record(grant)).toBeUndefined();
      return;
    }
    expect(save).not.toHaveBeenCalled();
    const tx = new TransactionBuilder(new Account(grant.address, "7"), {
      fee: "100",
      networkPassphrase: Networks.PUBLIC,
    })
      .addOperation(
        (await import("@stellar/stellar-sdk/base")).Operation.payment({
          destination: Keypair.random().publicKey(),
          asset: Asset.native(),
          amount: "1",
        }),
      )
      .setTimeout(120)
      .build();
    const signed = new Transaction(
      await deviceSign(grant, tx.toXDR()),
      Networks.PUBLIC,
    );
    expect(signer.verify(tx.hash(), signed.signatures[0].signature)).toBe(true);
    revoked = true;
    await expect(deviceSign(grant, tx.toXDR())).rejects.toThrow("revoked");
    expect(fetches).toBe(4);
  },
  20000,
);
