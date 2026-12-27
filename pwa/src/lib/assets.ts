import { Asset } from "@stellar/stellar-sdk/base";
import { check } from "./domain";
export function parseAsset(id: string) {
  if (id === "native") return Asset.native();
  const [code, issuer] = id.split(":");
  check(issuer);
  const a = new Asset(code, issuer);
  check(a.toString() === id);
  return a;
}
export function horizonAsset(data: Record<string, unknown>, prefix = "") {
  const type = data[prefix + "asset_type"];
  if (type === "native") return Asset.native();
  const code = data[prefix + "asset_code"],
    issuer = data[prefix + "asset_issuer"];
  check(typeof code === "string" && typeof issuer === "string");
  const a = new Asset(code, issuer);
  check(!a.isNative() && a.getAssetType() === type);
  return a;
}
