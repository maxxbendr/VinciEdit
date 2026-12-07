const { contextBridge, ipcRenderer, webUtils } = require("electron");

// A failed call never throws into the page (a stuck "busy" screen): it comes back as { ok: false, error }.
const invoke = (...a) => ipcRenderer.invoke(...a).catch((e) => ({ ok: false, error: String(e?.message || e).replace(/^Error invoking remote method [^:]+: (Error: )?/, "") }));

contextBridge.exposeInMainWorld("editai", {
  scale: (value) => invoke("win:scale", value),
  bridge: (method, route, body) => invoke("bridge:call", method, route, body),
  markPauses: () => invoke("pauses:mark"),
  tighten: () => invoke("tighten:build"),
  captions: (cmd, args) => invoke("captions:call", cmd, args),
  color: (cmd, args) => invoke("color:call", cmd, args),
  broll: (cmd, args) => invoke("broll:call", cmd, args),
  pictures: (cmd, args) => invoke("pictures:call", cmd, args),
  music: (cmd, args) => invoke("music:call", cmd, args),
  pickMusicFolder: () => invoke("music:pick-folder"),
  showSong: (p) => invoke("music:show", p),
  stopMusic: () => invoke("music:stop"),
  openMusic: (url) => invoke("music:open", url),
  presets: (cmd, args) => invoke("presets:call", cmd, args),
  openPictures: () => invoke("pictures:open-folder"),
  copy: (text) => invoke("clipboard:write", text),
  brain: (cmd, args) => invoke("brain:call", cmd, args),
  ai: (cmd, args) => invoke("ai:call", cmd, args),
  aiKeysPage: (provider) => invoke("ai:keys-page", provider),
  workflow: (cmd, args) => invoke("workflow:call", cmd, args),
  abortWorkflow: (flow) => invoke("workflow:abort", flow),
  pickVideos: () => invoke("pick:videos"),
  onProgress: (cb) => {
    const h = (_e, msg) => cb(msg);
    ipcRenderer.on("style:progress", h);
    return () => ipcRenderer.removeListener("style:progress", h);
  },
  // Real on-disk path of a dropped File (File.path was removed from newer Electron).
  pathFor: (file) => webUtils.getPathForFile(file),
});

