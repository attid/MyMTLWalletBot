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
import {
  Keypair,
  TransactionBuilder,
  Transaction,
  Account,
  Operation,
  Asset,
  Networks,
} from "@stellar/stellar-sdk/base";
import { randomInt } from "node:crypto";
const interrupt = process.env.MTL_DEMO_PAYMENT === "revoke";
const lost = process.env.MTL_DEMO_PAYMENT === "lost";
const transfer = lost || interrupt || process.env.MTL_DEMO_PAYMENT === "1";
const destination = process.env.MTL_INBOX_DEST;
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
/** @param {string} rid @param {number} [index] @param {({rid:string,owner:number,action:string,ids?:string[]}|{owner:number,source:string,destination:string,amount:string})[]} [requests] */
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
          backup_ids:
            index === 1 && !process.env.MTL_TEST_A
              ? [String(owner + index)]
              : [],
        },
        { rid, owner, action: "approve", ids: [String(owner + 2)] },
        {
          rid,
          owner,
          manage_devices: index === 1,
          action:
            transfer && index === 1
              ? "approve_payment"
              : index === 1 && !process.env.MTL_TEST_A
                ? "approve_inbox"
                : "approve",
          ids: [String(owner + index)],
          backup_ids:
            index === 1 && !process.env.MTL_TEST_A
              ? [String(owner + index)]
              : [],
        },
        {
          rid,
          owner,
          manage_devices: index === 1,
          action:
            transfer && index === 1
              ? "approve_payment"
              : index === 1 && !process.env.MTL_TEST_A
                ? "approve_inbox"
                : "approve",
          ids: [String(owner + index)],
          backup_ids:
            index === 1 && !process.env.MTL_TEST_A
              ? [String(owner + index)]
              : [],
        },
      ],
    ),
  ).trim();
/** @type {(() => Promise<void>) | undefined} */
let revokeDesktop;
const swapping = process.env.MTL_DEMO_SWAP === "1";
const multi = swapping || process.env.MTL_MULTI_PAYMENT === "1";
const signers = process.env.TESTNET_SIGNER?.split(",") ?? [];
if (multi) {
  assert(process.env.MTL_TEST_A);
  assert.equal(signers.length, 3);
  for (const key of signers) Keypair.fromPublicKey(key);
}
const observed = Keypair.random();
const addresses = [
  process.env.MTL_TEST_A || Keypair.random().publicKey(),
  process.env.MTL_TEST_B || observed.publicKey(),
  Keypair.random().publicKey(),
];
for (const address of addresses) Keypair.fromPublicKey(address);
try {
  if (destination) {
    Keypair.fromPublicKey(destination);
    assert(!process.env.MTL_TEST_A && !process.env.MTL_TEST_B);
    execFileSync("curl", [
      "-fsS",
      "--max-time",
      "60",
      "https://friendbot.stellar.org?addr=" + observed.publicKey(),
    ]);
  }
  for (let n = 0; n < 3; n++)
    sql(
      "insert into mymtlwalletbot(id,user_id,public_key,free_wallet,use_pin) values(" +
        (owner + n) +
        "," +
        (owner + (!multi && n === 2 ? 1 : 0)) +
        ",'" +
        (multi ? signers[n] : addresses[n]) +
        "'," +
        (multi
          ? "1,0"
          : n === 1 && !process.env.MTL_TEST_A
            ? "0,10"
            : (n % 2) + ",0") +
        ");commit;",
    );
  for (const index of multi ? [0, 1] : [0, 1, 2]) {
    const incoming = index === 1 && !process.env.MTL_TEST_A;
    const pay = transfer && index === 1;
    const label = pay ? "СЕРВЕР · PASSKEY" : "СЕРВЕР · ПРОСМОТР";
    const context = await browser.newContext({
      viewport: { width: index ? 390 : 1040, height: 844 },
    });
    const page = await context.newPage();
    const cdp = await page.context().newCDPSession(page);
    await cdp.send("WebAuthn.enable");
    const { authenticatorId } = await cdp.send(
      "WebAuthn.addVirtualAuthenticator",
      {
        options: {
          protocol: "ctap2",
          transport: "internal",
          hasResidentKey: true,
          hasUserVerification: true,
          isUserVerified: true,
          automaticPresenceSimulation: true,
        },
      },
    );
    page.setDefaultTimeout(multi || pay || destination ? 30000 : 8000);
    if (pay)
      page.on("response", (r) => {
        if (r.url().includes("/sign/")) console.log(r.url(), r.status());
      });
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
    if (multi) {
      const ids = [String(owner + index), String(owner + index + 1)];
      assert.equal(bot(rid, index, [{ rid, owner, action: "open" }]), "200");
      const approve = {
        rid,
        owner,
        action: swapping && index ? "approve_swap" : "approve_payment",
        ids,
      };
      if (!index) {
        sql(
          `insert into mymtlwalletbot(id,user_id,public_key,free_wallet,use_pin) values(${owner + 3},${owner},'${Keypair.random().publicKey()}',1,0);commit;`,
        );
        assert.equal(bot(rid, index, [approve]), "403");
        sql(
          `update mymtlwalletbot set need_delete=1 where id=${owner + 3};commit;`,
        );
      }
      assert.equal(bot(rid, index, [approve]), "200");
      await click("Завершить подключение");
      await page.getByText("Устройство зарегистрировано").waitFor();
      /** @param {string} action @param {string[]} expected */
      async function grantsFor(action, expected) {
        const response = page.waitForResponse((r) =>
          r.url().endsWith("/wallets"),
        );
        await click(action);
        const { wallets } = await (await response).json();
        assert.deepEqual(
          wallets.map(/** @param {{address:string}} w */ (w) => w.address),
          expected,
        );
        for (const w of wallets) {
          assert.deepEqual(
            w.capabilities,
            swapping && index
              ? ["view", "payment", "swap"]
              : ["view", "payment"],
          );
          assert.deepEqual(Object.keys(w).sort(), [
            "address",
            "capabilities",
            "grantId",
            "kind",
            "version",
          ]);
        }
        return wallets;
      }
      const wallets = await grantsFor(
        "Войти с Passkey",
        signers.slice(index, index + 2),
      );
      if (index) {
        assert(revokeDesktop);
        await revokeDesktop();
        await grantsFor("Обновить", signers.slice(1));
      }
      for (const w of index ? wallets : wallets.slice(0, 1)) {
        await page.getByLabel("Аккаунт").selectOption(w.grantId);
        if (swapping) {
          if (!index) {
            assert.equal(
              await page
                .getByRole("button", { name: "Обмен", exact: true })
                .count(),
              0,
            );
            const ungranted = new TransactionBuilder(
              new Account(w.address, "1"),
              {
                fee: "100",
                networkPassphrase: Networks.TESTNET,
                timebounds: {
                  minTime: 0,
                  maxTime: Math.floor(Date.now() / 1000) + 180,
                },
              },
            )
              .addOperation(
                Operation.pathPaymentStrictSend({
                  destination: w.address,
                  sendAsset: new Asset("DEMO", addresses[0]),
                  sendAmount: "0.25",
                  destAsset: Asset.native(),
                  destMin: "0.1",
                  path: [],
                }),
              )
              .build();
            await click("Подписать");
            await page
              .getByLabel("XDR", { exact: true })
              .fill(ungranted.toXDR());
            await click("Проверить XDR");
            const denied = page.waitForResponse((r) =>
              r.url().endsWith("/sign/prepare"),
            );
            await click("Подтвердить с Passkey");
            assert.equal((await denied).status(), 403);
            console.log("Payment-only grant denied swap");
            await click("Кошельки");
            continue;
          }
          const receive = w.address === signers[2];
          await click("Обмен");
          const sell = page.getByLabel("Отдаю");
          await sell.selectOption("DEMO:" + addresses[0]);
          assert.equal(await sell.locator('option[value="native"]').count(), 0);
          await page.getByLabel("Получаю").selectOption("native");
          if (receive)
            await page
              .getByLabel("Фиксирую")
              .selectOption({ label: "Сумму покупки" });
          await page.getByLabel("Сумма обмена").fill(receive ? "0.1" : "0.25");
          if (process.env.MTL_SHOTS)
            await page.screenshot({
              path: process.env.MTL_SHOTS + "/swap-" + receive + ".png",
              fullPage: true,
            });
          await click("Рассчитать обмен");
          await page.getByText("Проверьте обмен").waitFor();
          if (process.env.MTL_SHOTS)
            await page.screenshot({
              path: process.env.MTL_SHOTS + "/swap-review-" + receive + ".png",
              fullPage: true,
            });
          const prepared = page.waitForResponse((r) =>
            r.url().endsWith("/sign/prepare"),
          );
          await click("Подтвердить с Passkey");
          assert.equal((await prepared).status(), 200);
          await page.getByText("Подпись добавлена").waitFor();
          const tx = new Transaction(
            await page.getByLabel("Подписанный XDR").inputValue(),
            Networks.TESTNET,
          );
          const op = tx.operations[0];
          assert.equal(tx.source, w.address);
          assert(
            op.type === "pathPaymentStrictReceive" ||
              op.type === "pathPaymentStrictSend",
          );
          assert.equal(op.destination, w.address);
          assert.equal(op.sendAsset.toString(), "DEMO:" + addresses[0]);
          assert(op.destAsset.isNative());
          if (op.type === "pathPaymentStrictReceive") {
            assert(receive);
            assert.equal(op.destAmount, "0.1000000");
            assert(BigInt(op.sendMax.replace(".", "")) <= 2020000n);
          } else {
            assert(!receive);
            assert.equal(op.sendAmount, "0.2500000");
            assert(BigInt(op.destMin.replace(".", "")) >= 1237500n);
          }
          assert(
            Keypair.fromPublicKey(w.address).verify(
              tx.hash(),
              tx.signatures[0].signature,
            ),
          );
          const hash = Buffer.from(tx.hash()).toString("hex");
          console.log("Submitting", op.type, hash);
          await click("Отправить в Testnet");
          await page
            .getByText("Подтверждено · " + hash, { exact: true })
            .waitFor();
          console.log("Confirmed", hash);
          continue;
        }
        await click("Обновить баланс");
        await page.getByText("Активы", { exact: true }).waitFor();
        if (!index) {
          await click("Подписать");
          const native = new TransactionBuilder(new Account(w.address, "1"), {
            fee: "100",
            networkPassphrase: Networks.TESTNET,
            timebounds: {
              minTime: 0,
              maxTime: Math.floor(Date.now() / 1000) + 180,
            },
          })
            .addOperation(
              Operation.payment({
                destination: addresses[0],
                asset: Asset.native(),
                amount: "0.125",
              }),
            )
            .build()
            .toXDR();
          await page.getByLabel("XDR", { exact: true }).fill(native);
          await click("Проверить XDR");
          const rejected = page.waitForResponse((r) =>
            r.url().endsWith("/sign/prepare"),
          );
          await click("Подтвердить с Passkey");
          const response = await rejected;
          assert.equal(response.request().postDataJSON().unsignedXdr, native);
          assert.equal(response.status(), 422);
          assert.deepEqual(await response.json(), { code: "free_xlm" });
          await page
            .getByText("Сервер отклонил перевод XLM с бесплатного кошелька.")
            .waitFor();
          assert.equal(await page.getByLabel("Подписанный XDR").count(), 0);
          assert.equal(await page.getByText("Отправить в Testnet").count(), 0);
          if (process.env.MTL_SHOTS)
            await page.screenshot({
              path: process.env.MTL_SHOTS + "/denied.png",
              fullPage: true,
            });
          console.log("XLM rejected by server, no signature");
          await click("Кошельки");
        }
        await click("Перевод");
        await page
          .getByRole("combobox", { name: "Актив" })
          .selectOption("DEMO:" + addresses[0]);
        assert.equal(await page.locator('option[value="native"]').count(), 0);
        await page.getByLabel("Получатель").fill(addresses[0]);
        await page.getByLabel("Сумма").fill("0.125");
        await click("Подготовить");
        await click("Подтвердить с Passkey");
        await page.getByText("Платёж подписан").waitFor();
        const tx = new Transaction(
          await page.getByLabel("Подписанный XDR").inputValue(),
          Networks.TESTNET,
        );
        assert.equal(tx.source, w.address);
        assert.equal(tx.signatures.length, 1);
        assert(
          Keypair.fromPublicKey(w.address).verify(
            tx.hash(),
            tx.signatures[0].signature,
          ),
        );
        await click("Отправить в Testnet");
        const hash = Buffer.from(tx.hash()).toString("hex");
        await page
          .getByText("Подтверждено · " + hash, { exact: true })
          .waitFor();
        console.log(w.address, hash);
        if (process.env.MTL_SHOTS)
          await page.screenshot({
            path: process.env.MTL_SHOTS + "/" + w.address + ".png",
            fullPage: true,
          });
      }
      if (!index) {
        revokeDesktop = async () => {
          const device = sql(
            `set list on;select device_id from wallet_device_access where wallet_id=${owner};`,
          ).match(/DEVICE_ID\s+([\w-]{32})/)?.[1];
          assert.ok(device);
          assert.equal(
            bot(rid, index, [
              { rid: device, owner, action: "revoke_grant", ids: [ids[1]] },
            ]),
            "200",
          );
          await grantsFor("Обновить", [signers[0]]);
          await context.close();
        };
        continue;
      }
      await context.close();
      continue;
    }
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
    assert.match(grants, pay ? /payment/ : incoming ? /inbox/ : /view/);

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
    assert.deepEqual(
      wallets[0].capabilities,
      pay
        ? ["view", "payment"]
        : incoming
          ? ["view", "inbox", "backup"]
          : ["view"],
    );
    const cookie = (await page.context().cookies()).find(
      (c) => c.name === "__Host-mtl",
    );
    assert(cookie?.secure && cookie.httpOnly && cookie.sameSite === "Strict");
    assert.equal(
      await page.evaluate(async () => (await fetch("/api/v1/wallets")).status),
      403,
    );
    await page.getByText(label).waitFor();
    await click("Настройки");
    await page.getByLabel("Название").fill(index ? "Домашний" : "Рабочий");
    await click("Сохранить");
    const reopened = await page.context().newPage();
    await reopened.goto("https://localhost:8443/");
    await reopened.getByText(label).waitFor({ timeout: 8000 });
    await reopened.close();
    await page.reload();
    await page.getByText(label).waitFor();
    assert.match(
      await page.locator("option:checked").innerText(),
      index ? /Домашний/ : /Рабочий/,
    );
    assert.equal(
      await page.getByText("Перевод", { exact: true }).count(),
      pay ? 1 : 0,
    );
    if (!process.env.MTL_TEST_A && !(incoming && destination))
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
    if (index === 1 && !process.env.MTL_TEST_A) {
      assert.equal(wallets[0].kind, "watch");
      const secret = observed.secret(),
        pass = "watch-local-only";
      let leaked = false;
      page.on("request", (request) => {
        const data = request.url() + (request.postData() ?? "");
        if (data.includes(secret) || data.includes(pass)) leaked = true;
      });
      const shot = async (/** @type {string} */ name) => {
        if (process.env.MTL_SHOTS)
          await page.screenshot({
            path: process.env.MTL_SHOTS + "/" + name + ".png",
            fullPage: true,
          });
      };
      await shot("telegram");
      await click("Добавить ключ на устройстве");
      await shot("attach");
      assert.equal(await page.locator("code").innerText(), addresses[index]);
      for (const candidate of [Keypair.random().secret(), secret]) {
        await page.getByLabel("Тестовый секрет").fill(candidate);
        await page.getByLabel(/Локальный пароль/).fill(pass);
        await click("Сохранить ключ на устройстве");
        if (candidate !== secret) {
          await page.getByText(/другому адресу/).waitFor();
          assert.equal(
            await page.evaluate(
              (a) => localStorage.getItem("mtl-test-v1/" + a),
              addresses[index],
            ),
            null,
          );
        }
      }
      await page.getByText("ЛОКАЛЬНЫЙ · ЗАКРЫТ").waitFor();
      assert.equal(await page.locator("select option").count(), 2);
      await page.getByLabel("Аккаунт").selectOption(wallets[0].grantId);
      await click("Перейти к локальному кошельку");
      await page.getByLabel("Локальный пароль").fill(pass);
      await click("Открыть");
      await page.getByText("ЛОКАЛЬНЫЙ · ОТКРЫТ").waitFor();
      if (!destination)
        await page.getByText("5.0000000 XLM", { exact: true }).waitFor();
      await shot("local");
      if (!destination) {
        const source = observed.publicKey();
        const expires = Math.floor(Date.now() / 1000) + 300;
        const tx = new TransactionBuilder(new Account(source, "1"), {
          fee: "100",
          networkPassphrase: Networks.TESTNET,
          timebounds: { minTime: 0, maxTime: expires },
        })
          .addOperation(
            Operation.payment({
              destination: Keypair.random().publicKey(),
              asset: Asset.native(),
              amount: "0.125",
            }),
          )
          .build();
        await page.route("**/api/v1/inbox/list", (r) =>
          r.fulfill({
            json: {
              items: [
                {
                  source,
                  expires,
                  state: "pending",
                  purpose: "payment",
                  network: "testnet",
                  requestId: "x".repeat(32),
                  unsignedXdr: tx.toXDR(),
                  txHash: Buffer.from(tx.hash()).toString("hex"),
                },
              ],
            },
          }),
        );
        await click("Обновить заявки");
        await click("Проверить платёж");
        await page.route("**/_app/version.json", (r) =>
          r.fulfill({ json: { version: "1999999999999" } }),
        );
        await click("Проверить обновления");
        await page.getByText(/Завершите операцию/).waitFor();
        assert.equal(
          await page
            .getByRole("button", { name: "Обновить PWA", exact: true })
            .count(),
          0,
        );
        await click("Закрыть");
        await page
          .getByRole("button", { name: "Обновить PWA", exact: true })
          .waitFor();
        await page.unroute("**/_app/version.json");
        await page.unroute("**/api/v1/inbox/list");
        await click("Проверить обновления");
        await page.getByText("Установлена актуальная сборка.").waitFor();
        await click("Обновить заявки");
        console.log("Update blocked during inbox review");
      }
      if (destination) {
        const create = () =>
          bot(rid, index, [
            {
              owner,
              source: observed.publicKey(),
              destination,
              amount: "0.125",
            },
          ]);
        const first = create();
        assert.match(first, /^200\n[\w-]{32}$/);
        const firstId = first.split("\n")[1];
        await click("Обновить заявки");
        await page.getByText("Проверить платёж").waitFor();
        assert.equal(
          bot(firstId, index, [
            { rid: firstId, owner: owner + 1, action: "cancel_request" },
            { rid: firstId, owner, action: "cancel_request" },
          ]),
          "410\n200",
        );
        await click("Обновить заявки");
        await page.getByText("Заявок из Telegram пока нет.").waitFor();
        const second = create();
        assert.match(second, /^200\n[\w-]{32}$/);
        await click("Обновить заявки");
        await page.getByText("Проверить платёж").waitFor();
        await shot("pending");
        await click("Проверить платёж");
        await page.getByText("0.1250000 XLM").waitFor();
        await shot("review");
        const response = page.waitForResponse((r) =>
          r.url().endsWith("/inbox/reply"),
        );
        await click("Подписать и отправить в Testnet");
        const result = await response;
        assert.equal(result.status(), 200);
        const accepted = await result.json();
        assert.equal(accepted.requestId, second.split("\n")[1]);
        assert.equal(accepted.state, "queued");
        console.log("Testnet inbox", accepted.txHash);
        await page
          .getByText(/Telegram · Подтверждено в Testnet/)
          .waitFor({ timeout: 50000 });
        await page
          .locator("article h1")
          .filter({ hasText: "9999.8749900 XLM" })
          .waitFor();
        await shot("confirmed");
        assert.equal(
          bot(accepted.requestId, index, [
            { rid: accepted.requestId, owner, action: "cancel_request" },
          ]),
          "409",
        );
      }

      assert.equal(leaked, false);
      await click("Настройки");
      if (!destination) {
        page.on("response", (r) => {
          if (r.url().includes("/backups/") && !r.ok())
            console.log(r.url(), r.status());
        });
        await click("Копии на сервере");
        await click("Создать серверную копию");
        const recovery = await page.getByTestId("recovery-code").innerText();
        function monitor(/** @type {import("@playwright/test").Page} */ p) {
          p.on("request", (r) => {
            const data = r.url() + (r.postData() ?? "");
            if (
              [secret, recovery, pass, "restored-wallet-pass"].some((s) =>
                data.includes(s),
              )
            )
              leaked = true;
          });
        }
        monitor(page);
        await page.getByLabel("Повторите сохранённый код").fill(recovery);
        await page.getByLabel("Личный пароль кошелька").fill(pass);
        await click("Зашифровать и загрузить");
        const receipt = await page
          .getByTestId("receipt")
          .innerText({ timeout: 15000 });
        await shot("saved");
        const { credentials } = await cdp.send("WebAuthn.getCredentials", {
          authenticatorId,
        });
        const resident = credentials.filter((c) => c.isResidentCredential);
        assert.equal(resident.length, 1);
        const clean = await browser.newContext({
          viewport: { width: 390, height: 844 },
        });
        const restore = await clean.newPage();
        restore.setDefaultTimeout(8000);
        monitor(restore);
        const virtual = await clean.newCDPSession(restore);
        await virtual.send("WebAuthn.enable");
        const other = await virtual.send("WebAuthn.addVirtualAuthenticator", {
          options: {
            protocol: "ctap2",
            transport: "internal",
            hasResidentKey: true,
            hasUserVerification: true,
            isUserVerified: true,
            automaticPresenceSimulation: true,
          },
        });
        await virtual.send("WebAuthn.addCredential", {
          ...other,
          credential: resident[0],
        });
        await restore.goto("https://localhost:8443/");
        const press = (/** @type {string} */ name) =>
          restore.getByRole("button", { name, exact: true }).click();
        await press("Восстановить с сервера");
        await restore.getByLabel("Квитанция", { exact: true }).fill(receipt);
        if (process.env.MTL_SHOTS)
          await restore.screenshot({
            path: process.env.MTL_SHOTS + "/restore.png",
            fullPage: true,
          });
        await restore.getByLabel("Код восстановления").fill("A".repeat(43));
        await restore
          .getByLabel(/Новый локальный пароль/)
          .fill("restored-wallet-pass");
        await press("Восстановить на устройстве");
        await restore.getByText(/Проверьте код, квитанцию/).waitFor();
        assert.equal(
          await restore.evaluate(
            () =>
              Object.keys(localStorage).filter((k) =>
                k.startsWith("mtl-test-v1/"),
              ).length,
          ),
          0,
        );
        await restore.getByLabel("Код восстановления").fill(recovery);
        await restore
          .getByLabel(/Новый локальный пароль/)
          .fill("restored-wallet-pass");
        await press("Восстановить на устройстве");
        await restore
          .getByLabel("Локальный пароль", { exact: true })
          .fill("restored-wallet-pass");
        await press("Открыть");
        await restore.getByText("ЛОКАЛЬНЫЙ · ОТКРЫТ").waitFor();
        assert.equal(
          await restore.getByLabel("Аккаунт").inputValue(),
          observed.publicKey(),
        );
        assert.equal((await clean.cookies()).length, 0);
        await click("Закрыть");
        await click("Копии на сервере");
        await click("Удалить серверную копию");
        await click("Подтвердить удаление с Passkey");
        await page.getByText("Копия удалена").waitFor();
        await press("+ Добавить");
        const denied = restore.waitForResponse((r) =>
          r.url().endsWith("/backups/download"),
        );
        await press("Восстановить с сервера");
        assert.equal((await denied).status(), 403);
        await clean.close();
        assert.equal(leaked, false);
        await click("Закрыть");
        console.log(
          "Clean profile recovery, wrong code, deletion and network checks OK",
        );
      }
      await click("Удалить с устройства");
      await page.getByLabel("Текущий пароль").fill(pass);
      await page.getByLabel("Введите УДАЛИТЬ").fill("УДАЛИТЬ");
      await click("Подтвердить удаление");
      await page.getByText(label).waitFor();
      await page.getByText("Добавить ключ на устройстве").waitFor();
      assert.equal(await page.locator("select option").count(), 1);
      assert.match(
        sql(
          "set list on;select use_pin from mymtlwalletbot where id=" +
            (owner + index) +
            ";",
        ),
        /USE_PIN\s+10/,
      );
    }
    if (pay) {
      assert(signers.includes(addresses[1]));
      await click("Перевод");
      await page
        .getByRole("combobox", { name: "Актив" })
        .selectOption("DEMO:" + addresses[0]);
      assert.equal(await page.locator('option[value="native"]').count(), 0);
      await page.getByLabel("Получатель").fill(addresses[0]);
      await page.getByLabel("Сумма").fill("0.125");
      await page.getByLabel(/Memo · до/).fill("B4.6");
      await click("Подготовить");
      await page.getByText("Проверьте платёж").waitFor();
      if (process.env.MTL_SHOTS)
        await page.screenshot({
          path: process.env.MTL_SHOTS + "/review.png",
          fullPage: true,
        });
      if (lost) {
        await page.route("**/api/v1/sign/confirm", async (route) => {
          const result = await route.fetch();
          assert.equal(result.status(), 200);
          await route.abort();
        });
        const lookup = page.waitForResponse((r) =>
          r.url().endsWith("/sign/status"),
        );
        await click("Подтвердить с Passkey");
        const reply = await lookup;
        assert.equal(reply.status(), 200);
        const { txHash } = await reply.json();
        assert.match(txHash, /^[a-f0-9]{64}$/);
        await page
          .getByText(
            "Подпись создана, ответ потерян. Платёж не отправлен. Хеш " +
              txHash,
          )
          .waitFor();
        assert.equal(await page.getByText("Отправить в Testnet").count(), 0);
        await context.close();
        continue;
      }
      if (interrupt) {
        await page.route("**/api/v1/sign/confirm", async (route) => {
          const response = bot(rid, index, [
            { rid, owner, action: "revoke_all" },
          ]);
          assert.equal(response, "200");
          await route.continue();
        });
        const denied = page.waitForResponse((r) =>
          r.url().endsWith("/sign/confirm"),
        );
        const missing = page.waitForResponse((r) =>
          r.url().endsWith("/sign/status"),
        );
        await click("Подтвердить с Passkey");
        assert.equal((await denied).status(), 401);
        assert.equal((await missing).status(), 401);
        assert.equal(await page.getByText("Отправить в Testnet").count(), 0);
        await context.close();
        continue;
      }
      const sent = page.waitForRequest((r) =>
        r.url().endsWith("/sign/confirm"),
      );
      await click("Подтвердить с Passkey");
      const confirmation = (await sent).postData();
      await page.getByText("Платёж подписан").waitFor();
      assert.equal(
        await page.evaluate(
          async (body) =>
            (
              await fetch("/api/v1/sign/confirm", {
                method: "POST",
                headers: {
                  "Content-Type": "application/json",
                  "X-MTL-Client": "testnet",
                },
                body,
              })
            ).status,
          confirmation,
        ),
        410,
      );
      const envelope = await page.getByLabel("Подписанный XDR").inputValue();
      const expected = Buffer.from(
        new Transaction(envelope, Networks.TESTNET).hash(),
      ).toString("hex");
      await click("Отправить в Testnet");
      const result = page.getByText(/^Подтверждено · /);
      await result.waitFor();
      assert.equal(await result.innerText(), "Подтверждено · " + expected);
      console.log(await result.innerText());
      if (process.env.MTL_SHOTS)
        await page.screenshot({
          path: process.env.MTL_SHOTS + "/submitted.png",
          fullPage: true,
        });
    }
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
    await page.getByText(label).waitFor();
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
      if (!process.env.MTL_TEST_A) {
        const extra = await browser.newContext();
        const laptop = await extra.newPage();
        laptop.setDefaultTimeout(10000);
        const virt = await extra.newCDPSession(laptop);
        await virt.send("WebAuthn.enable");
        await virt.send("WebAuthn.addVirtualAuthenticator", {
          options: {
            protocol: "ctap2",
            transport: "internal",
            hasResidentKey: true,
            hasUserVerification: true,
            isUserVerified: true,
            automaticPresenceSimulation: true,
          },
        });
        const press = (/** @type {string} */ name) =>
          laptop.getByRole("button", { name, exact: true }).click();
        await laptop.goto("https://localhost:8443/");
        await press("Подключить Telegram");
        await laptop.getByLabel("Название устройства").fill("Ноутбук");
        await press("Получить код");
        const pair = (
          await laptop.getByText(/^\/linkwallet /).innerText()
        ).split(" ")[1];
        assert.equal(bot(pair, 0), "200\n403\n403\n200\n409");
        await press("Завершить подключение");
        await press("Войти с Passkey");
        await laptop.getByText("Серверные · 1").waitFor();
        await press("Настройки");
        assert.equal(
          await laptop.getByText("Подключённые устройства").count(),
          0,
        );
        await click("Настройки");
        const response = page.waitForResponse((r) =>
          r.url().endsWith("/devices/options"),
        );
        await click("Подключённые устройства");
        const rows = await (await response).json();
        assert.equal(Object.keys(rows.devices).length, 2);
        assert(!JSON.stringify(rows).includes(addresses[0]));
        await page.getByText("Адресов без общего доступа · 1").waitFor();
        if (process.env.MTL_SHOTS)
          await page.screenshot({
            path: process.env.MTL_SHOTS + "/devices.png",
            fullPage: true,
          });
        await click("Отключить остальные");
        await click("Отмена");
        await click("Отключить остальные");
        await click("Отозвать с Passkey");
        await page.getByText("Подключённые устройства · 1").waitFor();
        await press("Обновить");
        await laptop.getByText("Войти с Passkey").waitFor();
        await extra.close();
        await click("Отключить адрес");
        await click("Отозвать с Passkey");
        await page.getByText("Серверные · 0").waitFor();
        if (
          !(await page
            .getByText("Подключённые устройства", { exact: true })
            .count())
        )
          await click("Настройки");
        await click("Подключённые устройства");
        await click("Отключить все устройства");
        await click("Отозвать с Passkey");
        await page.getByText("Привязка недоступна").waitFor();
        console.log(
          "Device management: hidden addresses, cancel, revoke others, grant, all OK",
        );
      }
    }
    await context.close();
  }
  console.log(
    swapping
      ? "Testnet swaps OK"
      : multi
        ? "Testnet multi-payment OK"
        : "Testnet: two devices, independent read grants, Passkey, session restore, logout, replay and revocation checks OK",
  );
} finally {
  await browser.close();
}
