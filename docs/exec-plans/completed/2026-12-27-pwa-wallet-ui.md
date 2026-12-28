# pwa-wallet-ui: PWA wallet UX

## Context

Восемь замечаний к опубликованному кошельку.

## Files/Directories To Change

- `pwa/`
- `wallet_api/`, `bot/`, `docs/exec-plans/`

## Edit Permission

- [x] Allowed paths confirmed by user.
- [x] No edits outside listed paths.

Permission evidence (copy user wording or exact confirmation):

> Да, все перечисленные пути

## Change Plan

1. [x] Главная, темы, иконки, активы.
2. [x] Импорт, онбординг, копии и ордера.
3. [x] Проверить кнопку бота, расчёт и выбор цены в стакане.
4. [x] Описать импорт и поведение копий в pwa/README.md.
5. [x] Проверить сборку и сценарии PWA.

## Risks / Open Questions

Импорт переносит только публичный адрес из приватного чата, по одному
кошельку. Привязка серверных прав остаётся в Testnet. До этой версии
происхождение локальных ключей не записывалось. Для таких кошельков копия
доступна в настройках без постоянной плашки.

## Verification

- Тесты настроек бота, Ruff, Svelte Check, Prettier, Vitest и Playwright.
- Локальная production-сборка, мобильная ширина 375 px, тестовые данные.
  Проверены выбор способа подключения, переход по ссылке с публичным
  адресом и добавление в режиме просмотра. Реальный бот не использовался.
