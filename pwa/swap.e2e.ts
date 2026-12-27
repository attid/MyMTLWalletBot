import { expect, test } from "@playwright/test";
import { Networks, Transaction } from "@stellar/stellar-sdk/base";
import { key } from "./src/lib/domain";
test("local swap: no liquidity, change direction, review and sign without submitting", async ({
  page,
}) => {
  const k = key(),
    a = k.publicKey(),
    issuer = key().publicKey();
  let posts = 0;
  await page.route("https://horizon-testnet.stellar.org/**", (route) => {
    const url = new URL(route.request().url());
    if (route.request().method() === "POST") posts++;
    if (url.pathname.startsWith("/accounts/"))
      return route.fulfill({
        json: {
          account_id: a,
          sequence: "7",
          subentry_count: 1,
          num_sponsoring: 0,
          num_sponsored: 0,
          balances: [
            {
              asset_type: "native",
              balance: "9.0000000",
              selling_liabilities: "0",
            },
            {
              asset_type: "credit_alphanum4",
              asset_code: "DEMO",
              asset_issuer: issuer,
              balance: "3.0000000",
              is_authorized: true,
              limit: "10",
              buying_liabilities: "0",
              selling_liabilities: "0",
            },
          ],
        },
      });
    if (url.pathname === "/ledgers")
      return route.fulfill({
        json: {
          _embedded: { records: [{ base_reserve_in_stroops: 5000000 }] },
        },
      });
    return route.fulfill({
      json: {
        _embedded: {
          records: url.pathname.endsWith("strict-send")
            ? []
            : [
                {
                  source_amount: "0.75",
                  source_asset_type: "credit_alphanum4",
                  source_asset_code: "DEMO",
                  source_asset_issuer: issuer,
                  destination_amount: "0.25",
                  destination_asset_type: "native",
                  path: [],
                },
              ],
        },
      },
    });
  });
  const click = (name: string) =>
    page.getByRole("button", { name, exact: true }).click();
  await page.goto("/");
  await click("Импорт");
  const pass = page.getByLabel(/Локальный пароль/);
  await pass.fill("test-only-password");
  await page.getByLabel("Тестовый секрет").fill(k.secret());
  await click("Импорт ключа");
  await pass.fill("test-only-password");
  await click("Открыть");
  await click("Обмен");
  await page.getByLabel("Сумма обмена").fill("1");
  await click("Рассчитать обмен");
  await expect(
    page.getByText(/Маршрут для этой суммы не найден/),
  ).toBeVisible();
  await click("Поменять местами");
  await page.getByLabel("Фиксирую").selectOption({ label: "Сумму покупки" });
  await page.getByLabel("Сумма обмена").fill("0,25");
  await page.getByLabel("Проскальзывание").fill("0,5");
  await click("Рассчитать обмен");
  await expect(
    page.getByText("Отдать не более 0.7537500 DEMO", { exact: true }),
  ).toBeVisible();
  await click("К параметрам обмена");
  await expect(page.getByLabel("Сумма обмена")).toHaveValue("0,25");
  await click("Рассчитать обмен");
  await click("Добавить подпись");
  const signed = new Transaction(
    await page.getByLabel("Подписанный XDR").inputValue(),
    Networks.TESTNET,
  );
  expect(signed.operations[0]).toMatchObject({
    type: "pathPaymentStrictReceive",
    sendMax: "0.7537500",
    destAmount: "0.2500000",
    destination: a,
  });
  expect(k.verify(signed.hash(), signed.signatures[0].signature)).toBe(true);
  expect(posts).toBe(0);
});
