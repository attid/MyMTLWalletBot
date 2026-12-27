import { test, expect } from "vitest";
import { paymentOutcome } from "./network";
import { key, payment, sign, signedHash } from "./domain";
test("hash requires one valid signature by the selected source", () => {
  const k = key(),
    a = k.publicKey(),
    b = key().publicKey();
  const raw = payment(a, "1", b, "1");
  const tx = sign(raw, k);
  expect(signedHash(tx, a)).toMatch(/^[0-9a-f]{64}$/);
  expect(() => signedHash(tx, b)).toThrow();
  expect(() => signedHash(raw, a)).toThrow();
});
test("timeout, invalid responses and ambiguous sequence never confirm or retry", async () => {
  const original = globalThis.fetch,
    hash = "a".repeat(64);
  const requests: string[] = [];
  const responses = [
    () => {
      throw new DOMException("Timed out", "TimeoutError");
    },
    () => new Response("invalid"),
    () =>
      Response.json(
        { extras: { result_codes: { transaction: "tx_bad_seq" } } },
        { status: 400 },
      ),
    () => Response.json({ hash, successful: true }, { status: 503 }),
    () => Response.json({ hash: "b".repeat(64), successful: true }),
    () => Response.json({ hash, successful: "true" }),
    () => Response.json({ hash, successful: false }),
  ];
  try {
    globalThis.fetch = async (url, init) => {
      requests.push(init!.method!);
      expect(init?.signal).toBeDefined();
      if (init?.method === "GET")
        expect(String(url)).toBe(
          "https://horizon-testnet.stellar.org/transactions/" + hash,
        );
      return responses.shift()!();
    };
    for (let i = 0; i < 3; i++)
      expect(await paymentOutcome(hash, "test")).toBe("unknown");
    for (let i = 0; i < 3; i++)
      expect(await paymentOutcome(hash)).toBe("unknown");
    expect(await paymentOutcome(hash)).toBe("rejected");
    expect(requests).toEqual([
      "POST",
      "POST",
      "POST",
      "GET",
      "GET",
      "GET",
      "GET",
    ]);
  } finally {
    globalThis.fetch = original;
  }
});
