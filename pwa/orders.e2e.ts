import { expect, test } from "@playwright/test";
import { Networks, Transaction } from "@stellar/stellar-sdk/base";
import { key } from "./src/lib/domain";
test("order changes block signing and submission of stale cancellations", async ({
  page,
}) => {
  const k = key(),
    a = k.publicKey(),
    issuer = key().publicKey();
  const offer = {
    id: "42",
    seller: a,
    selling: {
      asset_type: "credit_alphanum4",
      asset_code: "DEMO",
      asset_issuer: issuer,
    },
    buying: { asset_type: "native" },
    price_r: { n: 3, d: 1 },
    amount: "1.0000000",
    last_modified_ledger: 12,
  };
  let posts = 0;
  await page.route("https://horizon-testnet.stellar.org/**", (route) => {
    const url = new URL(route.request().url());
    if (route.request().method() === "POST") {
      posts++;
      return route.abort();
    }
    if (url.pathname === "/accounts/" + a + "/offers")
      return route.fulfill({ json: { _embedded: { records: [offer] } } });
    if (url.pathname === "/offers/42") return route.fulfill({ json: offer });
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
    if (url.pathname === "/order_book") {
      expect(url.searchParams.get("selling_asset_issuer")).toBe(issuer);
      expect(url.searchParams.get("buying_asset_type")).toBe("native");
      return route.fulfill({
        json: {
          asks: [],
          bids: [{ price_r: { n: 5, d: 4 }, amount: "8.0000000" }],
        },
      });
    }
    if (url.pathname === "/ledgers")
      return route.fulfill({
        json: {
          _embedded: { records: [{ base_reserve_in_stroops: 5000000 }] },
        },
      });
    return route.abort();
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
  await expect(
    page.getByText(/Постоянное хранение|Копия не проверена/),
  ).toHaveCount(0);
  await page.getByLabel("Тема").selectOption("dark");
  await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
  await click("Ордера");
  await click("Изменить");
  await expect(page.getByText("Получите ≈ 3 XLM")).toBeVisible();
  await click("Стакан");
  await page.getByTitle("5/4").click();
  await expect(page.getByLabel("Цена за единицу")).toHaveValue("5/4");
  await expect(page.getByText("Получите ≈ 1.25 XLM")).toBeVisible();
  await click("К списку");
  await click("Отменить ордер");
  await expect(page.getByText("Проверьте отмену")).toBeVisible();
  offer.amount = "0.8000000";
  await click("Добавить подпись");
  await expect(page.getByText(/Ордер изменился/)).toBeVisible();
  await expect(page.getByLabel("Подписанный XDR")).toHaveCount(0);
  await click("К ордерам");
  await click("Отменить ордер");
  await click("Добавить подпись");
  const signed = new Transaction(
    await page.getByLabel("Подписанный XDR").inputValue(),
    Networks.TESTNET,
  );
  expect(signed.operations[0]).toMatchObject({
    type: "manageSellOffer",
    amount: "0.0000000",
    offerId: "42",
  });
  offer.last_modified_ledger++;
  await click("Отправить в Testnet");
  await expect(page.getByText(/Ордер изменился/)).toBeVisible();
  expect(posts).toBe(0);
});
