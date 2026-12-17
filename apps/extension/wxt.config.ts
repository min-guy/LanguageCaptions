import { defineConfig } from "wxt";

/**
 * COMPLETE MV3 manifest (working rule 6): later workstreams never edit this file.
 * Everything here is declared up front for phases 5-6 (see apps/extension/README.md "Manifest" for the why of each entry).
 */
export default defineConfig({
  srcDir: "src",
  outDir: "dist",
  modules: ["@wxt-dev/module-react"],
  manifest: {
    name: "Language Learning App",
    description: "Subtitles, lookups and study tools for the videos you watch. Talks only to your local engine.",
    // Public key only: it fixes the extension id to likjfggeckcdpcncckocadmigfafcjna wherever the unpacked folder is,
    // so the app sets up the browser connection (native host) without asking for the id. Keep in step with
    // EXTENSION_ID in engine/app/native_host and apps/desktop/src/main/native-host.ts.
    key: "MIIBIjANBgkqhkiG9w0BAQEFAAOCAQ8AMIIBCgKCAQEAsnRXf6EEWA5CR+CfRoRB0QueS20taqmKLzoLRTjSTjFOUlBeUcp1Duwa0PmwmYcNj2drqg213gEQC6xF9vUwUjSRF4IdCExk9O4q8pB/4WaIdOBnzPAl/ClsTLpQLXF+O30xs/ejnxmERdhgaInNWLrKMlwMaihgrvziL8zloPaNR6Kb9jzTO4di8I1Wx65ZEPB5Ln6kteseFp1JYPjQ6ozMJ+NSLCoD5YbDTLRtnI3gyrUlGylwww2WZzS8F12ojCkd/4HFBM/KWHuoyVMvGkLKdUVj8DLKGbZS3g/3+tRSKfhVPFdH2r2OSz7VDp3P+xV/2gwZ3LTZJM7a8snAPQIDAQAB",
    minimum_chrome_version: "116", // E4: WebSocket traffic keeps the service worker alive since Chrome 116
    permissions: [
      "sidePanel", // E12 side panel host
      "tabCapture", // E1 tab audio/video capture (offscreen)
      "offscreen", // E3 single multiplexed offscreen document
      "scripting", // programmatic injection (activate, study layout)
      "storage", // pairing token, settings, session state
      "webRequest", // E8/E9 read-only media/manifest/header detection
      "cookies", // E9 download cookies (kept in memory per job)
      "nativeMessaging", // E6 engine discovery + pairing + fallback channel
      "webNavigation", // frame lifecycle / SPA navigation (Y3)
      "unlimitedStorage", // cached tracks, clips
      "activeTab", // E1 user-gesture grant for tabCapture on the invoked tab
      "tabs", // tab url/title/windowId for sessions and study layout (E11)
      "alarms", // E4 safety-net wakeups for the service worker
      "downloads", // host download pages: pick up the finished video file and hand it to the engine
      "declarativeNetRequest", // block pop-under ad networks; block third-party scripts in the host-download tab
    ],
    declarative_net_request: {
      rule_resources: [{ id: "popunder", enabled: true, path: "rules/popunder.json" }],
    },
    host_permissions: ["<all_urls>", "http://127.0.0.1/*"], // E5 loopback engine
    commands: {
      // Chrome command keys require Ctrl or Alt (plus optional Shift). A bare "F" is not valid, so the study
      // layout uses Alt+Shift+F. The in-page "F" key while watching is handled by the content script, not here.
      activate: {
        suggested_key: { default: "Alt+L" },
        description: "Activate Language Learning on this tab (starts tab capture and opens the side panel)",
      },
      "study-layout": {
        suggested_key: { default: "Alt+Shift+F" },
        description: "Toggle the study layout (fullscreen video + panel)",
      },
    },
    // Study layout / pop-out / injected panel assets are served from the extension origin to page frames.
    web_accessible_resources: [
      {
        resources: ["layout/*", "assets/*", "chunks/*", "*.css", "icon/*", "sidepanel.html"],
        matches: ["<all_urls>"],
        // Pages (including opaque about:/blob: frames) may load these.
        use_dynamic_url: false,
      },
    ],
    // Local extension pages: no remote code. Engine is loopback only.
    content_security_policy: {
      extension_pages:
        "script-src 'self' 'wasm-unsafe-eval'; object-src 'self'; connect-src 'self' http://127.0.0.1:* ws://127.0.0.1:*",
    },
    action: { default_title: "Language Learning (Alt+L to activate)" },
  },
  // Dev: do not auto-open a browser (Brave is loaded manually, see README).
  webExt: { disabled: true },
});
