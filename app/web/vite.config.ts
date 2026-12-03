import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";

// dev: `npm run dev` on :5173 proxies the API to the Studio server on :8766
export default defineConfig({
  plugins: [react(), tailwindcss()],
  server: {
    proxy: { "/api": "http://127.0.0.1:8766", "/media": "http://127.0.0.1:8766" },
  },
});
