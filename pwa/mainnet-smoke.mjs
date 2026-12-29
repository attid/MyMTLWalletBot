import { chromium, expect } from "@playwright/test";
import { readFile } from "node:fs/promises";
import {
  Keypair,
  Account,
  TransactionBuilder,
  Networks,
  Operation,
  Asset,
} from "@stellar/stellar-sdk/base";
const browser = await chromium.launch();
try {
  const origin = "https://app.eurmtl.me";
  const page = await browser.newPage({ serviceWorkers: "block" });
  page.setDefaultTimeout(5000);
  /** @type {string[]} */
  const requests = [];
  await page.route("**/*", async (route) => {
    const url = new URL(route.request().url());
    if (url.origin !== origin) {
      requests.push(url.origin);
      return route.abort();
    }
    if (url.pathname === "/api/v1/capabilities")
      return route.fulfill({
        json: {
          network: "mainnet",
          origin,
          rpId: url.hostname,
          linking: true,
          signing: false,
        },
      });
    if (url.pathname.startsWith("/api/")) {
      requests.push(url.pathname);
      return route.abort();
    }
    return route.fulfill({
      path: "build" + (url.pathname === "/" ? "/index.html" : url.pathname),
    });
  });
  const html = await readFile("build/index.html", "utf8");
  expect(html).toContain("connect-src 'self' https://horizon.stellar.org");
  expect(html).not.toContain("horizon-testnet");
  await page.goto(origin);
  /** @param {string} name */
  const click = (name) =>
    page.getByRole("button", { name, exact: true }).click();
  await click("Импортировать кошельки из Telegram");
  await click("Закрыть");
  await click("Ввести приватный ключ");
  await expect(
    page.getByText("Импортировать кошельки из Telegram"),
  ).toHaveCount(0);
  const k = Keypair.random();
  const pwd = page.getByLabel(/Локальный пароль/);
  await page.locator('[placeholder="S…"]').fill(k.secret());
  await pwd.fill("temporary-test-only");
  await click("Импорт ключа");
  await pwd.fill("temporary-test-only");
  await click("Открыть");
  await click("Подписать");
  const raw = new TransactionBuilder(new Account(k.publicKey(), "1"), {
    fee: "10000000",
    networkPassphrase: Networks.PUBLIC,
  })
    .addOperation(
      Operation.payment({
        destination: Keypair.random().publicKey(),
        asset: Asset.native(),
        amount: "1",
      }),
    )
    .setTimeout(300)
    .build()
    .toXDR();
  await page.getByLabel("XDR", { exact: true }).fill(raw);
  await click("Проверить XDR");
  await expect(page.getByText(/Высокая комиссия/)).toBeVisible();
  page.once("dialog", (d) => d.dismiss());
  await click("Добавить подпись");
  await expect(page.getByLabel("Подписанный XDR")).toHaveCount(0);
  expect(requests).toEqual([]);
} finally {
  await browser.close();
}
