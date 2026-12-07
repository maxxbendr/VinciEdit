import { defineConfig, type Plugin } from "vite";
import react from "@vitejs/plugin-react";

// Content-Security-Policy for the built app (not the dev server, whose hot reload needs inline scripts).
// Only the app's own scripts run; the page can't connect anywhere on the internet; pictures and sound only from local
// files, data:/blob: and Deezer's preview/cover CDN (Music tab). No frames, plugins, forms or <base>.
const CSP = [
  "default-src 'self'",
  "script-src 'self'",
  "style-src 'self' 'unsafe-inline'",
  "img-src 'self' data: blob: file: https://*.dzcdn.net",
  "media-src 'self' data: blob: file: https://*.dzcdn.net",
  "font-src 'self' data:",
  "connect-src 'self' data: blob:",
  "worker-src 'self' blob:",
  "object-src 'none'",
  "frame-src 'none'",
  "base-uri 'none'",
  "form-action 'none'",
].join("; ");
const csp = (): Plugin => ({
  name: "vinci-csp",
  apply: "build",
  transformIndexHtml: () => [{ tag: "meta", attrs: { "http-equiv": "Content-Security-Policy", content: CSP }, injectTo: "head-prepend" }],
});

export default defineConfig({
  base: "./",
  plugins: [react(), csp()],
  server: { port: 1420, strictPort: true },
});
