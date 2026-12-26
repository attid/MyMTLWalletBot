import { userInfo } from "node:os";
// Run only against the local Compose gateway, with its verified leaf SPKI.
import { chromium } from "@playwright/test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { connect } from "node:tls";
import { once } from "node:events";
import { createHash, X509Certificate } from "node:crypto";

const socket = connect({
  host: "127.0.0.1",
  port: 8443,
  servername: "localhost",
  ca: readFileSync("../wallet_api/.local/ca.crt"),
});
await once(socket, "secureConnect");
const cert = new X509Certificate(socket.getPeerCertificate().raw);
socket.end();
const pin = createHash("sha256")
  .update(cert.publicKey.export({ type: "spki", format: "der" }))
  .digest("base64");
const browser = await chromium.launch({
  args: ["--ignore-certificate-errors-spki-list=" + pin],
});
import { execFileSync } from "node:child_process";
import { Keypair } from "@stellar/stellar-sdk/base";
import { randomInt } from "node:crypto";
const owner = randomInt(100000000, 900000000);
/** @param {string[]} args @param {string} input */
const run = (args, input) =>
  execFileSync("docker", args, { input, encoding: "utf8", timeout: 20000 });
/** @param {string} input */
const sql = (input) =>
  run(
    [
      "compose",
      "-p",
      "mmwb-wallet-testnet",
      "-f",
      "../docker-compose.testnet.yml",
      "exec",
      "-T",
      "firebird",
      "isql",
      "-b",
      "-user",
      "SYSDBA",
      "-fetch_password",
      "/run/secrets/db_password",
      "localhost:/var/lib/firebird/data/wallet_testnet.fdb",
    ],
    input,
  );
/** @param {string} rid */
const bot = (rid) =>
  run(
    [
      "run",
      "--rm",
      "-i",
      "--network",
      "mmwb-wallet-testnet_telegram",
      "-u",
      userInfo().uid + ":" + userInfo().gid,
      "-v",
      process.cwd() + "/../wallet_api/.local/telegram/client:/tls:ro",
      "-v",
      process.cwd() + "/../wallet_api/probe.py:/probe.py:ro",
      "mmwb-wallet-testnet-api",
      "python3",
      "/probe.py",
    ],
    JSON.stringify([
      { rid, owner, action: "open" },
      { rid, owner: owner + 1, action: "approve", ids: [String(owner)] },
      { rid, owner, action: "approve", ids: [String(owner + 2)] },
      { rid, owner, action: "approve", ids: [String(owner)] },
      { rid, owner, action: "approve", ids: [String(owner)] },
    ]),
  ).trim();
try {
  for (let n = 0; n < 3; n++)
    sql(
      "insert into mymtlwalletbot(id,user_id,public_key,free_wallet,use_pin) values(" +
        (owner + n) +
        "," +
        (owner + (n === 2 ? 1 : 0)) +
        ",'" +
        Keypair.random().publicKey() +
        "'," +
        (n % 2) +
        ",0);commit;",
    );
  const page = await browser.newPage({ viewport: { width: 390, height: 844 } });
  const cdp = await page.context().newCDPSession(page);
  await cdp.send("WebAuthn.enable");
  await cdp.send("WebAuthn.addVirtualAuthenticator", {
    options: {
      protocol: "ctap2",
      transport: "internal",
      hasResidentKey: true,
      hasUserVerification: true,
      isUserVerified: true,
      automaticPresenceSimulation: true,
    },
  });
  page.setDefaultTimeout(8000);
  /** @param {string} name */
  const click = (name) =>
    page.getByRole("button", { name, exact: true }).click();
  await page.goto("https://localhost:8443/");
  await click("Подключить Telegram");
  if (process.env.MTL_SHOTS)
    await page.screenshot({ path: process.env.MTL_SHOTS + "/start.png" });
  await click("Получить код");
  const command = page.getByText(/^\/linkwallet /);
  const rid = (await command.innerText()).split(" ")[1];
  if (process.env.MTL_SHOTS)
    await page.screenshot({ path: process.env.MTL_SHOTS + "/link.png" });
  assert.match(rid, /^[\w-]{32}$/);
  await click("Завершить подключение");
  await page.getByText(/Сначала подтвердите/).waitFor();
  assert.equal(bot(rid), "200\n403\n403\n200\n409");
  await page.route("**/api/v1/link/finish", async (route) => {
    const bad = route.request().postDataJSON();
    bad.proof = "A".repeat(86);
    const response = await page.evaluate(
      async (body) =>
        (
          await fetch("/api/v1/link/finish?check", {
            method: "POST",
            body: JSON.stringify(body),
            headers: {
              "Content-Type": "application/json",
              "X-MTL-Client": "testnet",
            },
          })
        ).status,
      bad,
    );
    assert.equal(response, 403);
    await route.continue();
  });
  const sent = page.waitForRequest((r) => r.url().endsWith("/link/finish"));
  await click("Завершить подключение");
  const body = (await sent).postData();
  await page.getByText("Устройство зарегистрировано · 1").waitFor();
  if (process.env.MTL_SHOTS)
    await page.screenshot({ path: process.env.MTL_SHOTS + "/done.png" });
  await page.unroute("**/api/v1/link/finish");
  const replay = await page.evaluate(
    async (body) =>
      (
        await fetch("/api/v1/link/finish", {
          method: "POST",
          body,
          headers: {
            "Content-Type": "application/json",
            "X-MTL-Client": "testnet",
          },
        })
      ).status,
    body,
  );
  assert.equal(replay, 409);
  await page.reload();
  await page.getByText("Устройство зарегистрировано · 1").waitFor();
  const grants = sql(
    "set list on;select g.wallet_id,g.permission from wallet_device_access g join wallet_devices d on d.device_id=g.device_id where d.owner_id=" +
      owner +
      ";",
  );
  assert.match(grants, new RegExp("WALLET_ID\\s+" + owner + "\\s"));
  assert.equal(grants.match(/WALLET_ID/g)?.length, 1);
  assert.match(grants, /view/);
  console.log(
    "Testnet pairing OK: virtual WebAuthn, mTLS approval, one read grant, foreign owner and replay rejected",
  );
} finally {
  await browser.close();
}
