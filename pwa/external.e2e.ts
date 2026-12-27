import { expect, test } from "@playwright/test";
import {
  Account,
  Asset,
  Networks,
  Operation,
  Transaction,
  TransactionBuilder,
} from "@stellar/stellar-sdk/base";
import { key } from "./src/lib/domain";

test("review both sources, cosign offline, submit explicitly and clear on switch", async ({
  page,
  context,
}) => {
  const first = key(),
    local = key(),
    to = key().publicKey();
  const tx = new TransactionBuilder(new Account(first.publicKey(), "1"), {
    networkPassphrase: Networks.TESTNET,
    fee: "100",
  })
    .setTimeout(300)
    .addOperation(
      Operation.payment({
        asset: Asset.native(),
        destination: to,
        amount: "1",
      }),
    )
    .addOperation(
      Operation.payment({
        asset: Asset.native(),
        destination: to,
        amount: "2",
        source: local.publicKey(),
      }),
    )
    .build();
  tx.sign(first);
  const raw = tx.toXDR();
  const hash = Buffer.from(tx.hash()).toString("hex");
  let posts = 0;
  await page.route("https://horizon-testnet.stellar.org/**", (r) => {
    if (r.request().method() === "POST") posts++;
    return r.fulfill({ json: { hash, successful: true } });
  });
  const click = (name: string) =>
    page.getByRole("button", { name, exact: true }).click();
  await page.goto("/");
  await click("Наблюдение");
  await page.getByLabel("Наблюдение").fill(to);
  await click("Наблюдать");
  await click("+ Добавить");
  await click("Импорт");
  const pw = page.getByLabel(/Локальный пароль/);
  await pw.fill("test-only-password");
  await page.getByLabel("Тестовый секрет").fill(local.secret());
  await click("Импорт ключа");
  await pw.fill("test-only-password");
  await click("Открыть");
  await context.setOffline(true);
  await click("Подписать");
  await page.getByLabel("XDR", { exact: true }).fill(raw);
  await click("Проверить XDR");
  await expect(page.getByText("2. Перевод")).toBeVisible();
  await expect(page.getByText(hash)).toBeVisible();
  await click("Добавить подпись");
  const signed = page.getByLabel("Подписанный XDR");
  await expect(signed).toBeVisible();
  const result = new Transaction(await signed.inputValue(), Networks.TESTNET);
  expect(result.signatures).toHaveLength(2);
  expect(result.signatures[0]).toEqual(tx.signatures[0]);
  expect(local.verify(tx.hash(), result.signatures[1].signature)).toBe(true);
  expect(posts).toBe(0);
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth,
    ),
  ).toBe(true);
  await context.setOffline(false);
  await click("Отправить в Testnet");
  await expect(page.getByText("Подтверждено · " + hash)).toBeVisible();
  expect(posts).toBe(1);
  await click("Подписать");
  await page.getByLabel("XDR", { exact: true }).fill(raw);
  await click("Проверить XDR");
  await page.getByLabel("Аккаунт").selectOption(to);
  await expect(page.getByText("Добавить подпись")).toHaveCount(0);
  await expect(page.getByText(hash)).toHaveCount(0);
});
