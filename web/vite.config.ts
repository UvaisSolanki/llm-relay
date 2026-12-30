import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

const relay = "http://127.0.0.1:8000";

export default defineConfig({
  plugins: [react()],
  server: { proxy: { "/admin": relay, "/v1": relay } },
});
