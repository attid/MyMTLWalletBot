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
/** @param {string} rid @param {number} [index] @param {{rid:string,owner:number,action:string,ids?:string[]}[]} [requests] */
const bot = (rid, index = 0, requests = undefined) =>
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
    JSON.stringify(
      requests ?? [
        { rid, owner, action: "open" },
        {
          rid,
          owner: owner + 1,
          action: "approve",
          ids: [String(owner + index)],
        },
        { rid, owner, action: "approve", ids: [String(owner + 2)] },
        { rid, owner, action: "approve", ids: [String(owner + index)] },
        { rid, owner, action: "approve", ids: [String(owner + index)] },
      ],
    ),
  ).trim();
const addresses = [
  process.env.MTL_TEST_A || Keypair.random().publicKey(),
  process.env.MTL_TEST_B || Keypair.random().publicKey(),
  Keypair.random().publicKey(),
];
for (const address of addresses) Keypair.fromPublicKey(address);
try {
  for (let n = 0; n < 3; n++)
    sql(
      "insert into mymtlwalletbot(id,user_id,public_key,free_wallet,use_pin) values(" +
        (owner + n) +
        "," +
        (owner + (n === 2 ? 1 : 0)) +
        ",'" +
        addresses[n] +
        "'," +
        (n % 2) +
        ",0);commit;",
    );
  for (const index of [0, 1, 2]) {
    const context = await browser.newContext({
      viewport: { width: index ? 390 : 1040, height: 844 },
    });
    const page = await context.newPage();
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
    assert.equal(bot(rid, index % 2), "200\n403\n403\n200\n409");
    if (index === 2) {
      assert.equal(bot(rid, 0, [{ rid, owner, action: "revoke_all" }]), "200");
      const denied = page.waitForResponse((r) =>
        r.url().endsWith("/link/finish"),
      );
      await click("Завершить подключение");
      assert.equal((await denied).status(), 409);
      await context.close();
      continue;
    }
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
    await page.getByText("Устройство зарегистрировано").waitFor();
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
    await page.getByText("Устройство зарегистрировано").waitFor();
    const grants = sql(
      "set list on;select g.wallet_id,g.permission from wallet_device_access g join wallet_devices d on d.device_id=g.device_id where d.owner_id=" +
        owner +
        ";",
    );
    assert.match(grants, new RegExp("WALLET_ID\\s+" + owner + "\\s"));
    assert.equal(grants.match(/WALLET_ID/g)?.length, index + 1);
    assert.match(grants, /view/);

    const assertion = page.waitForRequest((r) =>
      r.url().endsWith("/api/v1/session/finish"),
    );
    const signedIn = page.waitForResponse((r) =>
      r.url().endsWith("/api/v1/wallets"),
    );
    await click("Войти с Passkey");
    const response = await signedIn;
    assert.equal(response.status(), 200);
    const loginBody = (await assertion).postData();
    assert.equal(
      await page.evaluate(
        async (body) =>
          (
            await fetch("/api/v1/session/finish", {
              method: "POST",
              headers: {
                "Content-Type": "application/json",
                "X-MTL-Client": "testnet",
              },
              body,
            })
          ).status,
        loginBody,
      ),
      410,
    );
    const { wallets } = await response.json();
    assert.deepEqual(
      wallets.map(/** @param {{address:string}} w */ (w) => w.address),
      [addresses[index]],
    );
    assert.deepEqual(wallets[0].capabilities, ["view"]);
    const cookie = (await page.context().cookies()).find(
      (c) => c.name === "__Host-mtl",
    );
    assert(cookie?.secure && cookie.httpOnly && cookie.sameSite === "Strict");
    assert.equal(
      await page.evaluate(async () => (await fetch("/api/v1/wallets")).status),
      403,
    );
    await page.getByText("СЕРВЕР · ПРОСМОТР").waitFor();
    await click("Настройки");
    await page.getByLabel("Название").fill(index ? "Домашний" : "Рабочий");
    await click("Сохранить");
    const reopened = await page.context().newPage();
    await reopened.goto("https://localhost:8443/");
    await reopened.getByText("СЕРВЕР · ПРОСМОТР").waitFor({ timeout: 8000 });
    await reopened.close();
    await page.reload();
    await page.getByText("СЕРВЕР · ПРОСМОТР").waitFor();
    assert.match(
      await page.locator("option:checked").innerText(),
      index ? /Домашний/ : /Рабочий/,
    );
    assert.equal(await page.getByText("Перевод", { exact: true }).count(), 0);
    if (!process.env.MTL_TEST_A)
      await page.route("https://horizon-testnet.stellar.org/**", (r) =>
        r.fulfill({
          json: r.request().url().includes("transactions")
            ? { _embedded: { records: [] } }
            : {
                account_id: addresses[index],
                sequence: "1",
                balances: [{ asset_type: "native", balance: "5.0000000" }],
              },
        }),
      );
    await click("Обновить баланс");
    await page.getByText("Активы", { exact: true }).waitFor();
    if (process.env.MTL_SHOTS)
      await page.screenshot({
        path: process.env.MTL_SHOTS + "/" + index + "wallet.png",
        fullPage: true,
      });
    await click("История");
    await click("Загрузить историю");
    await page
      .getByText(/Операций ·|Транзакций пока нет/)
      .first()
      .waitFor();
    if (process.env.MTL_SHOTS)
      await page.screenshot({
        path: process.env.MTL_SHOTS + "/" + index + "history.png",
        fullPage: true,
      });
    await click("+ Добавить");
    await page.getByLabel(/Локальный пароль/).fill("temporary mixed profile");
    await click("Создать кошелёк");
    await page.getByLabel("Локальный пароль").waitFor();
    assert.equal(await page.locator("select option").count(), 2);
    await click("Выйти");
    await page.getByText("Войти с Passkey").waitFor();
    assert.equal(await page.locator("select option").count(), 1);
    assert.equal(
      await page.evaluate(async () => (await fetch("/api/v1/wallets")).status),
      401,
    );
    await click("Войти с Passkey");
    await page.getByText("СЕРВЕР · ПРОСМОТР").waitFor();
    sql(
      "update mymtlwalletbot set need_delete=1 where id=" +
        (owner + index) +
        ";commit;",
    );
    await click("Обновить");
    await page.getByText("Серверные · 0").waitFor();
    assert.equal(await page.locator("select option").count(), 1);
    sql(
      "update mymtlwalletbot set need_delete=0 where id=" +
        (owner + index) +
        ";commit;",
    );
    await click("Обновить");
    await page.getByText("Серверные · 1").waitFor();
    const device = sql(
      "set list on;select device_id from wallet_device_access where wallet_id=" +
        (owner + index) +
        ";",
    ).match(/DEVICE_ID\s+([\w-]{32})/)?.[1];
    assert.ok(device);
    const revoke = {
      rid: device,
      owner,
      action: index ? "revoke_all" : "revoke_device",
    };
    const grant = {
      rid: device,
      owner,
      action: "revoke_grant",
      ids: [String(owner + index)],
    };
    assert.equal(
      bot(rid, index, [
        { rid: device, owner, action: "devices" },
        { ...grant, owner: owner + 1 },
        { ...revoke, action: "revoke_device", owner: owner + 1 },
      ]),
      "200\n404\n404",
    );
    if (!index) {
      assert.equal(bot(rid, index, [grant, grant]), "200\n404");
      await click("Обновить");
      await page.getByText("Серверные · 0").waitFor();
    }
    assert.equal(bot(rid, index, [revoke]), "200");
    await click("Обновить");
    await page.getByText("Войти с Passkey").waitFor();
    assert.equal(await page.locator("select option").count(), 1);
    await click("Войти с Passkey");
    await page.getByText(/Сеанс недоступен/).waitFor();
    if (process.env.MTL_SHOTS)
      await page.screenshot({ path: process.env.MTL_SHOTS + "/revoked.png" });
    await click("Подключить заново через Telegram");
    await click("Получить код");
    await page.getByText(/^\/linkwallet /).waitFor();
    if (index === 1) {
      const fresh = (await command.innerText()).split(" ")[1];
      assert.notEqual(fresh, rid);
      assert.equal(bot(fresh, index), "200\n403\n403\n200\n409");
      await click("Завершить подключение");
      await page.getByText("Устройство зарегистрировано").waitFor();
      await click("Войти с Passkey");
      await page.getByText("Серверные · 1").waitFor();
      assert.equal(await page.locator("select option").count(), 2);
    }
    await context.close();
  }
  console.log(
    "Testnet: two devices, independent read grants, Passkey, session restore, logout, replay and revocation checks OK",
  );
} finally {
  await browser.close();
}
