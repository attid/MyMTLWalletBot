import config from "./kit.js";
import { sveltekit } from "@sveltejs/kit/vite";
export default {
  plugins: [sveltekit(config.kit)],
  preview: {
    headers: { "X-Frame-Options": "DENY", "Referrer-Policy": "no-referrer" },
  },
};
