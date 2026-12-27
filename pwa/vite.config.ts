import config from "./kit.js";
import { sveltekit } from "@sveltejs/kit/vite";
import { defineConfig } from "vite";
export default defineConfig(({ mode }) => ({
  plugins: [sveltekit(config(mode === "testnet" || mode === "test").kit)],
  preview: {
    headers: { "X-Frame-Options": "DENY", "Referrer-Policy": "no-referrer" },
  },
}));
