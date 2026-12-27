import { Networks } from "@stellar/stellar-sdk/base";

const mode = import.meta.env?.MODE;
export const isTestnet =
  mode === "testnet" ||
  mode === "test" ||
  (mode === undefined &&
    typeof process !== "undefined" &&
    process.env.MTL_PWA_TEST === "1");
export const networkPassphrase = isTestnet ? Networks.TESTNET : Networks.PUBLIC;
export const horizon = isTestnet
  ? "https://horizon-testnet.stellar.org"
  : "https://horizon.stellar.org";
export const networkLabel = isTestnet ? "Testnet" : "Stellar";
export const storagePrefix = isTestnet ? "" : "mtl-public/";
