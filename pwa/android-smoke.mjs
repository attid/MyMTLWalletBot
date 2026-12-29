import { chromium, expect } from "@playwright/test";
import QRCode from "qrcode";
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";

const mainnet = process.argv[2] === "mainnet";
const apk =
  "../android/" +
  (mainnet
    ? "build-mainnet/outputs/apk/debug/mtl-debug.apk"
    : "build/outputs/apk/debug/mtl-testnet-debug.apk");
const files = new Set(
  execFileSync("unzip", ["-Z1", apk], { encoding: "utf8" }).split("\n"),
);
assert(!files.has("assets/service-worker.js"));
const origin = mainnet
  ? "https://app.eurmtl.me"
  : "https://appassets.androidplatform.net";
const browser = await chromium.launch({
  args: [
    "--use-fake-device-for-media-stream",
    "--use-fake-ui-for-media-stream",
  ],
});
try {
  const page = await browser.newPage();
  /** @type {string[]} */
  const errors = [];
  page.on("pageerror", (error) => errors.push(error.message));
  const rid = "a".repeat(32);
  const device = "b".repeat(32);
  let approval = "expired";
  const challenge = "c".repeat(32);
  await page.route("**/*", (route) => {
    const url = new URL(route.request().url());
    if (mainnet && url.href === origin + "/api/v1/capabilities")
      return route.fulfill({
        json: {
          network: "mainnet",
          origin,
          rpId: url.hostname,
          linking: true,
          signing: true,
          bot: "WalletTestBot",
        },
      });
    if (mainnet && url.href.startsWith(origin + "/api/v1/link/")) {
      assert.equal(route.request().method(), "POST");
      assert.equal(route.request().headers()["x-mtl-client"], "mainnet");
      const body = route.request().postDataJSON();
      if (url.pathname === "/api/v1/link/start")
        return route.fulfill({
          json: { rid, code: "123456", fingerprint: "abcdef123456" },
        });
      assert.equal(body.rid, rid);
      assert(body.proof);
      if (url.pathname === "/api/v1/link/status" && approval === "expired")
        return route.fulfill({ status: 410, json: {} });
      if (url.pathname === "/api/v1/link/status" && approval === "pending")
        return route.fulfill({ json: { state: "pending" } });
      if (url.pathname === "/api/v1/link/status")
        return route.fulfill({
          json: { state: "approved", device, challenge, count: 1 },
        });
      if (url.pathname === "/api/v1/link/finish") {
        const client = JSON.parse(
          Buffer.from(
            body.credential.response.clientDataJSON,
            "base64url",
          ).toString(),
        );
        assert.equal(client.origin, origin);
        assert.equal(client.challenge, challenge);
        return route.fulfill({ json: { device, count: 1 } });
      }
    }
    const file =
      "assets" + (url.pathname === "/" ? "/index.html" : url.pathname);
    if (url.origin !== origin || !files.has(file)) {
      errors.push(url.href);
      return route.abort();
    }
    return route.fulfill({
      body: execFileSync("unzip", ["-p", apk, file]),
      contentType: file.endsWith(".html")
        ? "text/html"
        : file.endsWith(".js")
          ? "text/javascript"
          : file.endsWith(".css")
            ? "text/css"
            : "application/json",
    });
  });
  const link = "web+stellar:pay?destination=invalid&memo='test'";
  await page.addInitScript((value) => {
    Object.assign(window, { mtlLink: value });
    let registered = "";
    let cancel = true;
    const bridge = {
      onmessage: /** @type {null | ((e: MessageEvent<string>) => void)} */ (
        null
      ),
      postMessage(/** @type {string} */ data) {
        const { token, op, account, id } = JSON.parse(data);
        const alias = account + id;
        let value = "";
        if (op === "available") value = "yes";
        if (op === "enroll") registered = alias;
        if (registered === alias) {
          if (op === "delete") {
            registered = "";
            value = "ok";
          } else if (op === "unlock" && cancel) {
            cancel = false;
          } else value = btoa("x".repeat(32));
        }
        queueMicrotask(() =>
          bridge.onmessage?.(
            new MessageEvent("message", {
              data: JSON.stringify({ token, value }),
            }),
          ),
        );
      },
    };
    Object.assign(window, { mtlBiometric: bridge });
    let canceled = false;
    const backup = {
      onmessage: /** @type {null | ((e: MessageEvent<string>) => void)} */ (
        null
      ),
      postMessage(/** @type {string} */ data) {
        const { token, box } = JSON.parse(data);
        const status = canceled ? "saved" : "cancel";
        canceled = true;
        if (status === "saved") Object.assign(window, { savedBox: box });
        queueMicrotask(() =>
          backup.onmessage?.(
            new MessageEvent("message", {
              data: JSON.stringify({ token, value: status }),
            }),
          ),
        );
      },
    };
    Object.assign(window, { mtlBackup: backup });
  }, link);
  await page.goto(origin);
  page.setDefaultTimeout(5000);
  if (mainnet) {
    await expect(
      page.getByText("Ввести адрес из Telegram вручную"),
    ).toHaveCount(0);
    await expect(page.getByText("Ввести публичный ключ")).toBeVisible();
    await page.getByText("Импортировать кошельки из Telegram").click();
    const cdp = await page.context().newCDPSession(page);
    await cdp.send("WebAuthn.enable");
    await cdp.send("WebAuthn.addVirtualAuthenticator", {
      options: {
        protocol: "ctap2",
        transport: "internal",
        hasUserVerification: true,
        isUserVerified: true,
        automaticPresenceSimulation: true,
      },
    });
    await page.getByLabel("Название устройства").fill("Android");
    await page.getByText("Получить код").click();
    await expect(page.getByText(/Время вышло/)).toBeVisible();
    approval = "pending";
    await page.getByText("Получить код").click();
    await expect(page.getByText("Скопировать команду")).toHaveCount(0);
    await page.getByText("Не открывается Telegram?").click();
    await expect(page.getByText("Скопировать команду")).toBeVisible();
    await expect(page.getByText("Открыть Telegram")).toHaveCount(0);
    await page.getByText("Назад", { exact: true }).click();
    await expect(page.getByText("Открыть Telegram")).toHaveAttribute(
      "href",
      "https://t.me/WalletTestBot?start=pwa_" + rid,
    );
    await expect(page.getByText("Завершить подключение")).toHaveCount(0);
    approval = "approved";
    await page.evaluate(() => {
      window.dispatchEvent(new Event("mtl-lock"));
      document.dispatchEvent(new Event("visibilitychange"));
    });
    await expect(page.getByText(/Выбор подтверждён/)).toBeVisible();
    await page.getByText("Завершить подключение").click();
    await expect(page.getByText("Устройство зарегистрировано")).toBeVisible();
    await page.getByText("Создать новый кошелёк").click();
  } else {
    await page.getByText(/Только тестовые средства/).waitFor({ timeout: 5000 });
  }
  await page.getByText("Отклонить ссылку").waitFor();
  const password = page.getByLabel(/Локальный пароль/);
  await password.fill("local-testing-only");
  await page.getByText("Создать кошелёк", { exact: true }).click();
  await page.locator("article summary").click();
  await password.fill("local-testing-only");
  await page.getByText("Открыть", { exact: true }).click();
  await page.getByText("Открыть ссылку SEP-7").click();
  const input = page.getByLabel("XDR", { exact: true });
  assert.equal(await input.inputValue(), link);
  await page.evaluate(() => {
    Object.assign(window, { mtlLink: "web+stellar:tx?xdr=other" });
    window.dispatchEvent(new Event("mtl-link"));
  });
  await page.getByText("Отклонить ссылку").click();
  assert.equal(await input.inputValue(), link);
  await page.getByText("Сканировать QR").waitFor();
  await page.getByLabel("Импорт XDR из файла").setInputFiles({
    name: "demo.xdr",
    mimeType: "text/plain",
    buffer: Buffer.from("AAAAAQ==\n"),
  });
  await expect(input).toHaveValue("AAAAAQ==");
  const qr = "web+stellar:tx?xdr=AAAAAQ%3D%3D";
  await page.getByLabel("QR из изображения").setInputFiles({
    name: "demo.png",
    mimeType: "image/png",
    buffer: await QRCode.toBuffer(qr),
  });
  await expect(input).toHaveValue(qr);
  await page.getByText("Сканировать QR").click();
  await page.waitForFunction(
    () => (document.querySelector("video")?.videoWidth ?? 0) > 0,
    null,
    { timeout: 5000 },
  );
  await page.getByText("Остановить камеру").click();
  await page.getByText("Сканировать QR").waitFor();
  const click = (/** @type {string} */ name) =>
    page.getByRole("button", { name, exact: true }).click();
  await click("Настройки");
  await click("Настроить быстрый вход");
  await expect(page.getByText("Быстрый вход настроен")).toBeVisible();
  await click("Заблокировать");
  await click("Войти с помощью устройства");
  await expect(page.getByText(/Быстрый вход не выполнен/)).toBeVisible();
  await click("Войти с помощью устройства");
  await click("Настройки");
  await click("Отключить быстрый вход");
  await click("Заблокировать");
  await expect(page.getByText("Войти с помощью устройства")).toHaveCount(0);
  await password.fill("local-testing-only");
  await click("Открыть");
  await expect(page.getByText("Подписать", { exact: true })).toBeVisible();
  await click("Сделать копию");
  const recovery = "test-backup-only";
  await page.getByLabel(/Отдельный пароль копии/).fill(recovery);
  await click("Скачать копию");
  await expect(page.getByText("Сохранение копии отменено.")).toBeVisible();
  await click("Скачать копию");
  await expect(page.getByText(/Файл сохранён/)).toBeVisible();
  const box = await page.evaluate(() => Reflect.get(window, "savedBox"));
  assert.equal(JSON.parse(box)[0], mainnet ? "stellar-v1" : "testnet-v1");
  assert.equal(JSON.parse(box)[1], "backup");
  assert(!box.includes(recovery));
  await page.getByLabel("Файл копии").setInputFiles({
    name: "mtl-wallet.json",
    mimeType: "application/json",
    buffer: Buffer.from(box),
  });
  await page.getByLabel("Пароль копии").fill(recovery);
  await click("Проверить файл");

  await expect(page.getByText(/Копия проверена\. Храните/)).toBeVisible();
  await page.evaluate(() => {
    window.dispatchEvent(new Event("mtl-lock"));
  });
  await expect(password).toBeVisible();
  await expect(page.getByText("Подписать", { exact: true })).toHaveCount(0);
  assert.equal(
    await page.evaluate(
      async () => (await navigator.serviceWorker.getRegistrations()).length,
    ),
    0,
  );
  assert.deepEqual(errors, []);
} finally {
  await browser.close();
}
