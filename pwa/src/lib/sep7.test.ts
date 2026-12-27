import { expect, test, vi, afterEach } from "vitest";
import { Networks, Transaction } from "@stellar/stellar-sdk/base";
import { key, payment } from "./domain";
import { cosign } from "./external";
import { paymentUri, parseUri, prepareUri, deliver } from "./sep7";
const signer = key(),
  a = signer.publicKey(),
  b = key().publicKey();
const raw = payment(a, "9", b, "1");
const tx = (p: Record<string, string>) =>
  "web+stellar:tx?" +
  new URLSearchParams({ xdr: raw, network_passphrase: Networks.TESTNET, ...p });
const cb = "url:https://localhost:19443/receive?ref=123";
afterEach(() => vi.unstubAllGlobals());
test("reject unsafe and ambiguous requests", async () => {
  for (const u of [
    tx({ network_passphrase: Networks.PUBLIC }),
    tx({ callback: "url:http://localhost:19443/cb" }),
    tx({ callback: "url:https://localhost:19443@evil.test/cb" }),
    tx({ callback: "url:https://other.test/" }),
    tx({ callback: cb, return_url: "https://sep7.localhost/" }),
    tx({ origin_domain: "sep7.localhost" }),
    tx({ signature: "fake" }),
    tx({ chain: "uri" }),
    tx({}) + "&xdr=bad",
    tx({}) + "#hidden",
    tx({}) + "&%78dr=bad",
  ]) {
    expect(() => parseUri(u)).toThrow();
  }
  for (const u of [
    tx({ replace: "sourceAccount:X;Y:wrong" }),
    tx({ pubkey: b }),
    "web+stellar:tx?xdr=" + encodeURIComponent(raw),
  ]) {
    await expect(prepareUri(u, a, "", false)).rejects.toThrow();
  }
});
test("only replace transaction source and sequence on unsigned XDR", async () => {
  vi.stubGlobal("fetch", async () =>
    Response.json({
      account_id: b,
      sequence: "9007199254740993",
      balances: [{ asset_type: "native", balance: "9.0000000" }],
    }),
  );
  const replace = "sourceAccount:X;X:account to authenticate";
  const { view } = await prepareUri(tx({ replace }), b, "", false);
  expect(view.source).toBe(b);
  expect(view.sequence).toBe("9007199254740994");
  expect(view.operations[0].lines[1]).toContain(b);
  await expect(
    prepareUri(tx({ replace, xdr: cosign(raw, signer) }), b, "", false),
  ).rejects.toThrow(/подписанную/);
});
test("verify the original URI before trusting its domain", async () => {
  const k = key();
  const original = tx({
    origin_domain: "sep7.localhost",
    callback: "url:https://sep7.localhost/callback",
  });
  const prefix = Buffer.alloc(36);
  prefix[35] = 4;
  const signature = Buffer.from(
    k.sign(
      Buffer.concat([
        prefix,
        Buffer.from("stellar.sep.7 - URI Scheme" + original),
      ]),
    ),
  ).toString("base64");
  const uri = original + "&signature=" + encodeURIComponent(signature);
  vi.stubGlobal(
    "fetch",
    async () =>
      new Response('URI_REQUEST_SIGNING_KEY = "' + k.publicKey() + '"'),
  );
  expect((await prepareUri(uri, a, "", false)).domain).toBe("sep7.localhost");
  await expect(
    prepareUri(uri.replace("callback=", "msg=changed&callback="), a, "", false),
  ).rejects.toThrow(/подпись/);
});
test("bind callback to reviewed transaction and preserve query", async () => {
  const send = vi.fn(async () => new Response("ok"));
  vi.stubGlobal("fetch", send);
  const info = await prepareUri(tx({ callback: cb }), a, "", false);
  expect(send).not.toHaveBeenCalled();
  await expect(
    deliver(info, cosign(payment(a, "9", b, "2"), signer), a),
  ).rejects.toThrow();
  expect(send).not.toHaveBeenCalled();
  const signed = cosign(raw, signer);
  await deliver(info, signed, a);
  expect(send).toHaveBeenCalledWith(
    cb.slice(4),
    expect.objectContaining({
      method: "POST",
      body: new URLSearchParams({ xdr: signed }),
      credentials: "omit",
      redirect: "error",
    }),
  );
  expect(new Transaction(signed, Networks.TESTNET).source).toBe(a);
});
test("pay uses the selected account and exact memo ID", async () => {
  vi.stubGlobal("fetch", async (path: string) =>
    Response.json(
      path.includes("ledgers")
        ? { _embedded: { records: [{ base_reserve_in_stroops: 5000000 }] } }
        : {
            account_id: path.split("/").pop(),
            sequence: "10",
            subentry_count: 0,
            num_sponsoring: 0,
            num_sponsored: 0,
            balances: [
              {
                asset_type: "native",
                balance: "10.0000000",
                selling_liabilities: "0",
              },
            ],
          },
    ),
  );
  const uri =
    "web+stellar:pay?destination=" +
    b +
    "&memo_type=MEMO_ID&memo=9007199254740993";
  expect(parseUri(uri).needsAmount).toBe(true);
  const { view } = await prepareUri(uri, a, "1.125", true);
  expect(view.note).toBe("ID 9007199254740993");
  expect(view.operations[0].lines[0]).toBe("1.1250000 XLM");
});
test("failed callback is not retried or redirected", async () => {
  const info = await prepareUri(tx({ callback: cb }), a, "", false);
  const send = vi.fn(async () => new Response("failed", { status: 503 }));
  vi.stubGlobal("fetch", send);
  await expect(deliver(info, cosign(raw, signer), a)).rejects.toThrow(
    /не подтвердил/,
  );
  expect(send).toHaveBeenCalledTimes(1);
});
test("payment QR encodes the full asset, exact amount and UTF-8 memo", () => {
  const uri = paymentUri(a, "DEMO:" + b, "0,0000001", "Привет + & #?%");
  const { field, needsAmount, missingNetwork, pay } = parseUri(uri);
  expect(pay).toBe(true);
  expect(needsAmount).toBe(false);
  expect(missingNetwork).toBe(false);
  expect(field("destination")).toBe(a);
  expect(field("asset_code")).toBe("DEMO");
  expect(field("asset_issuer")).toBe(b);
  expect(field("amount")).toBe("0.0000001");
  expect(field("memo")).toBe("Привет + & #?%");
  expect(field("memo_type")).toBe("MEMO_TEXT");
});
test("native QR permits an open amount and rejects invalid fields", () => {
  const { field, needsAmount } = parseUri(paymentUri(a, "native", "", ""));
  expect(needsAmount).toBe(true);
  expect(field("asset_code")).toBe("XLM");
  expect(field("asset_issuer")).toBe("");
  expect(field("memo_type")).toBe("");
  for (const amount of ["0", "-1", "1.00000001", "922337203685.4775808"])
    expect(() => paymentUri(a, "native", amount, "")).toThrow();
  for (const memo of ["я".repeat(15), "a\nb"])
    expect(() => paymentUri(a, "native", "1", memo)).toThrow(/Memo/);
});
