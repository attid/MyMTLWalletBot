import peers from "./sep7-origins.js";
import adapter from "@sveltejs/adapter-static";
/** @param {boolean} testnet
 * @returns {{kit: NonNullable<Parameters<typeof import("@sveltejs/kit/vite").sveltekit>[0]>}}
 */
export default (testnet) => ({
  kit: {
    adapter: adapter(),
    csp: {
      mode: "hash",
      directives: {
        "default-src": ["self"],
        "script-src": ["self", "wasm-unsafe-eval"],
        "img-src": ["self", "data:"],
        "connect-src": [
          "self",
          testnet
            ? "https://horizon-testnet.stellar.org"
            : "https://horizon.stellar.org",
          ...(testnet ? peers : []),
        ],
        "object-src": ["none"],
        "base-uri": ["none"],
      },
    },
  },
});
