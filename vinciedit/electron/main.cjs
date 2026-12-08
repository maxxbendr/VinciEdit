const { app, BaseWindow, WebContentsView, Menu, nativeTheme, ipcMain, dialog, shell, screen } = require("electron");
const { spawn } = require("child_process");
const fs = require("fs");
const path = require("path");

// ---- Security (2026-12-07): the user's API key and the bridge token must never leave main / the AI tools ----
// Test hooks (fake AI, fake provider server, other key file) and debugging switches work ONLY in a test copy started
// with --user-data-dir; in the user's normal app they are removed / refused before anything else runs.
const TEST = app.commandLine.hasSwitch("user-data-dir");
if (!TEST) {
  for (const k of ["EDITAI_FAKE_CLAUDE", "EDITAI_AI_BASE", "EDITAI_AI_FILE"]) delete process.env[k];
  const debug = ["remote-debugging-port", "remote-debugging-pipe", "inspect", "inspect-brk", "inspect-port", "js-flags"].filter((s) => app.commandLine.hasSwitch(s))
    .concat(process.execArgv.filter((a) => /^--(inspect|debug)/.test(a)));
  if (debug.length || process.env.ELECTRON_RUN_AS_NODE || process.env.NODE_OPTIONS) {
    console.error("VinciEdit refuses to start with debugging switches or NODE_OPTIONS (they would expose your API key).");
    process.exit(1);
  }
}
for (const k of ["VINCI_AI_PROVIDER", "VINCI_AI_MODEL", "VINCI_AI_KEY", "VINCI_AI_STDIN"]) delete process.env[k];   // only ever set per run, below
// Anything that looks like an API key is masked before a message reaches the page.
const redact = (t) => String(t).replace(/(sk-[A-Za-z0-9_-]{3})[A-Za-z0-9_-]{6,}/g, "$1…").replace(/AIza[A-Za-z0-9_-]{10,}/g, "AIza…");

// Project root (contains tools/ and data/). In the released zip the app is <root>/app/VinciEdit.exe.
const ROOT = app.isPackaged ? path.join(path.dirname(process.execPath), "..") : path.join(__dirname, "..", "..");
const UI_FILE = path.join(ROOT, "data", "ui.json");      // remembers the window's zoom, size and place
// The AI: the user's own OpenAI, Anthropic or Gemini key (electron/ai.cjs), encrypted, in ~/.editai/ai.json (not the project).
// Not in AppData: Windows redirects AppData folders for apps started from some launchers, so a Start-menu shortcut
// would not find a key saved from elsewhere. A key file in the old place (<userData>/ai.json) is moved here once.
const AI_FILE = process.env.EDITAI_AI_FILE || path.join(require("os").homedir(), ".editai", "ai.json");
if (!process.env.EDITAI_AI_FILE && !fs.existsSync(AI_FILE)) {
  const old = path.join(app.getPath("userData"), "ai.json");
  try {
    if (fs.existsSync(old)) {
      fs.mkdirSync(path.dirname(AI_FILE), { recursive: true });
      fs.copyFileSync(old, AI_FILE);
      if (fs.readFileSync(AI_FILE, "utf8") === fs.readFileSync(old, "utf8")) fs.rmSync(old);   // moved, no second copy left
    }
  } catch { /* the setup screen asks for the key again */ }
}
const ai = require("./ai.cjs")(AI_FILE);
const AI_TOOLS = new Set(["brain.py", "broll.py", "pictures.py", "music.py"]);   // only these get the key (tools/llm.py)
// Every IPC call must come from the app's own page (its main frame, loaded from dist/ or the dev server), never from
// anything else (a sub-frame, another web contents, a page it was navigated to).
const PAGE = process.env.EDITAI_DEV ? "http://localhost:1420/" : require("url").pathToFileURL(path.join(__dirname, "..", "dist", "index.html")).href;
const trusted = (e) => !!view && e.sender === view.webContents && e.senderFrame === view.webContents.mainFrame
  && String(e.senderFrame.url).split(/[?#]/)[0] === PAGE;
const _handle = ipcMain.handle.bind(ipcMain);
ipcMain.handle = (channel, fn) => _handle(channel, (e, ...a) => (trusted(e) ? fn(e, ...a) : { ok: false, error: "refused: not the app's page" }));
const SCALE_MIN = 0.6, SCALE_MAX = 2.5;
const clampScale = (v) => Math.round(Math.min(SCALE_MAX, Math.max(SCALE_MIN, v)) * 100) / 100;
// A normal Windows window. (The floating overlay was removed 2026-12-06 at the user's request; its code is kept in
// backup/overlay/ - see backup/overlay/README.md to connect it again.)
let view, win, ui = {};
const normal = { scale: 1.25, max: false, bounds: null };   // the window's zoom, size and place
try {
  ui = JSON.parse(fs.readFileSync(UI_FILE, "utf8")) || {};
  if (ui.window) Object.assign(normal, { scale: clampScale(Number(ui.window.scale) || 1.25), max: !!ui.window.max, bounds: ui.window.bounds || null });
} catch { /* defaults */ }
const saveUi = () => {
  try { fs.mkdirSync(path.dirname(UI_FILE), { recursive: true });
    fs.writeFileSync(UI_FILE, JSON.stringify({ ...ui, windowed: true, window: normal }));   // the overlay's old settings stay in the file
  } catch { /* ignore */ }
};

// The page fills the window.
function place() {
  const [width, height] = win.getContentSize();
  view.setBounds({ x: 0, y: 0, width, height });
  view.webContents.setZoomFactor(normal.scale);
}

const ICON = path.join(__dirname, "icon.png");
function makeWindow() {
  const area = screen.getPrimaryDisplay().workAreaSize, b = normal.bounds;
  const seen = b && screen.getAllDisplays().some(({ workArea: d }) => b.x < d.x + d.width - 80 && b.x + b.width > d.x + 80 && b.y >= d.y - 10 && b.y < d.y + d.height - 60);
  const w = new BaseWindow({
    width: Math.min(1500, Math.round(area.width * 0.9)), height: Math.min(960, Math.round(area.height * 0.9)), ...(seen ? b : {}),
    minWidth: 900, minHeight: 600, title: "VinciEdit", icon: ICON, show: false, backgroundColor: "#202020",
  });
  const remember = () => {
    if (w.isMinimized() || !w.isVisible()) return;
    normal.max = w.isMaximized(); normal.bounds = w.getNormalBounds();
    clearTimeout(remember.t); remember.t = setTimeout(saveUi, 400);
  };
  for (const e of ["resize", "move", "maximize", "unmaximize"]) w.on(e, remember);
  w.on("resize", place);
  w.on("close", () => app.quit());
  return w;
}

if (!app.commandLine.hasSwitch("user-data-dir")) {   // "EDIT AI" = settings saved before the app was renamed
  const legacy = path.join(app.getPath("appData"), "EDIT AI");
  app.setPath("userData", fs.existsSync(legacy) ? legacy : path.join(app.getPath("appData"), "VinciEdit"));
}
app.commandLine.appendSwitch("disable-features", "CalculateNativeWinOcclusion");   // a covered window keeps drawing, so it is never blank afterwards
app.whenReady().then(() => {
  ai.startup();
  app.setAppUserModelId("VinciEdit");                          // its own button on the taskbar
  nativeTheme.themeSource = "dark";                         // dark title bar
  Menu.setApplicationMenu(null);
  view = new WebContentsView({ webPreferences: { preload: path.join(__dirname, "preload.cjs"), contextIsolation: true, nodeIntegration: false,
    sandbox: true, webSecurity: true, allowRunningInsecureContent: false, webviewTag: false, spellcheck: false, devTools: TEST } });
  // The page may never open other windows or pages, embed webviews, download, or get browser permissions (camera, mic...).
  view.webContents.setWindowOpenHandler(() => ({ action: "deny" }));
  view.webContents.on("will-attach-webview", (e) => e.preventDefault());
  view.webContents.on("will-redirect", (e) => e.preventDefault());
  const ses = view.webContents.session;
  ses.setPermissionRequestHandler((_wc, perm, done) => done(perm === "fullscreen"));
  ses.setPermissionCheckHandler((_wc, perm) => perm === "fullscreen");
  ses.on("will-download", (e) => e.preventDefault());
  view.setBackgroundColor("#00000000");
  // Dropping a file must never navigate the window away from the app.
  view.webContents.on("will-navigate", (e) => e.preventDefault());
  view.webContents.on("did-finish-load", () => place());
  if (process.env.EDITAI_DEV) view.webContents.loadURL("http://localhost:1420");
  else view.webContents.loadFile(path.join(__dirname, "..", "dist", "index.html"));
  win = makeWindow();
  win.contentView.addChildView(view);
  place();
  if (normal.max) win.maximize(); else win.show();
  win.focus(); view.webContents.focus();
  saveUi();
});

// Zoom: 60%–250%, saved in data/ui.json
ipcMain.handle("win:scale", (_e, value) => {
  if (typeof value === "number" && isFinite(value)) { normal.scale = clampScale(value); place(); saveUi(); }
  return normal.scale;
});

// Native file picker for "Add videos" (an alternative to drag & drop)
ipcMain.handle("pick:videos", async () => {
  const r = await dialog.showOpenDialog(win, {
    title: "Choose finished videos",
    properties: ["openFile", "multiSelections"],
    filters: [{ name: "Videos", extensions: ["mp4", "mov", "mkv", "avi", "webm", "m4v", "mts", "mxf"] }],
  });
  return r.canceled ? [] : r.filePaths;
});

ipcMain.handle("pauses:mark", (event) => runTool(event, path.join(ROOT, "tools", "find_pauses.py"), "mark", {}));

ipcMain.handle("tighten:build", (event) => runTool(event, path.join(ROOT, "tools", "tighten.py"), "build", {}));

// Captions: look (font/size/position/color), make a copy, place, restyle. Only these commands are allowed.
const CAPTION_CMDS = ["frame", "fonts", "get_look", "save_look", "prepare", "reuse", "place", "restyle", "adv_schema", "read_textplus",
  "styles", "save_style", "delete_style", "from_video", "new_look"];
ipcMain.handle("captions:call", (event, cmd, args) =>
  CAPTION_CMDS.includes(cmd) ? runTool(event, path.join(ROOT, "tools", "captions.py"), cmd, args)
    : { ok: false, error: "unknown command" });

// Color grading: the style library lives here (a look is too big for a command line); tools/color.py reads videos and talks to Resolve.
const colors = require("./colors.cjs")(process.env.EDITAI_COLOR_DIR || path.join(ROOT, "data"));
ipcMain.handle("color:call", (event, cmd, args) =>
  colors.has(cmd) ? colors.run(cmd, args)
    : ["frames", "apply", "clips", "grade_begin", "grade_read", "grade_end", "source_projects", "source_open", "source_read", "source_close"].includes(cmd) ? runTool(event, path.join(ROOT, "tools", "color.py"), cmd, args)
      : { ok: false, error: "unknown command" });

// B-roll: Claude picks the moment / follows the user's wishes, HyperFrames renders, the bridge places it (tools/broll.py).
ipcMain.handle("broll:call", (event, cmd, args) =>
  ["clips", "make", "place"].includes(cmd) ? runTool(event, path.join(ROOT, "tools", "broll.py"), cmd, args)
    : { ok: false, error: "unknown command" });

// Pictures from the internet (tools/pictures.py): scan reads only; place/save download one picture the user chose.
ipcMain.handle("pictures:call", (event, cmd, args) =>
  ["scan", "place", "save", "credits"].includes(cmd) ? runTool(event, path.join(ROOT, "tools", "pictures.py"), cmd, args)
    : { ok: false, error: "unknown command" });
// Presets (tools/presets.py): saved settings for a whole edit.
const PRESET_CMDS = ["list", "save", "rename", "delete", "set_made", "from_video", "new"];
ipcMain.handle("presets:call", (event, cmd, args) =>
  PRESET_CMDS.includes(cmd) ? runTool(event, path.join(ROOT, "tools", "presets.py"), cmd, args ?? {}) : { ok: false, error: "unknown command" });
// Music (tools/music.py): scan only reads (the video's words/look) and searches ccMixter; nothing is downloaded.
const MUSIC_PY = path.join(ROOT, "tools", "music.py");
// The music folder is only chosen in Windows' own folder picker (never a path typed by the page).
ipcMain.handle("music:pick-folder", async (event) => {
  const r = await dialog.showOpenDialog(win, { title: "Choose your music folder", properties: ["openDirectory"] });
  if (r.canceled || !r.filePaths[0]) return { ok: false, canceled: true };
  return runTool(event, MUSIC_PY, "set_folder", { folder: r.filePaths[0] });
});
// Show one song in Explorer: music.py checks it is a file inside the music folder.
ipcMain.handle("music:show", async (event, p) => {
  const r = await runTool(event, MUSIC_PY, "show", { path: String(p ?? "") });
  if (r.ok) shell.showItemInFolder(r.result.path);
  return r;
});
let musicRun = null;                                         // the running music search (read only: Stop just ends it)
ipcMain.handle("music:call", async (event, cmd, args) => {
  if (cmd === "settings") return runTool(event, MUSIC_PY, "settings", {});
  if (cmd !== "scan") return { ok: false, error: "unknown command" };
  const mine = musicRun = { proc: null, stopped: false };
  const r = await runTool(event, MUSIC_PY, cmd, args ?? {}, (p) => { mine.proc = p; if (mine.stopped) killTree(p); });
  if (musicRun === mine) musicRun = null;
  return mine.stopped ? { ok: false, aborted: true } : r;
});
ipcMain.handle("music:stop", () => { if (musicRun) { musicRun.stopped = true; if (musicRun.proc) killTree(musicRun.proc); } });
// Opens ONLY a ccMixter or Deezer track page in the user's browser (that's where they listen and download).
ipcMain.handle("music:open", (_e, url) =>
  typeof url === "string" && (/^https:\/\/ccmixter\.org\/files\/[\w.-]+\/\d+$/.test(url) || /^https:\/\/www\.deezer\.com\/track\/\d+$/.test(url)) ? shell.openExternal(url).then(() => "ok") : "refused");
const SAVED_PICTURES = path.join(require("os").homedir(), ".editai", "pictures", "saved");
ipcMain.handle("pictures:open-folder", () => fs.existsSync(SAVED_PICTURES) ? shell.openPath(SAVED_PICTURES) : "nothing saved yet");
ipcMain.handle("clipboard:write", (_e, text) => { if (typeof text === "string" && text.length < 20000) require("electron").clipboard.writeText(text); });

// ---- Resolve bridge: only the main process talks to it, so the secret token never reaches the web view ----
const TEST_PORT = Number(process.env.EDITAI_PORT) || 0;     // tests only: a stand-in bridge, never sent the real token
const BRIDGE = `http://127.0.0.1:${TEST_PORT || 8765}`;
const BRIDGE_ROUTES = { GET: ["/status", "/timeline", "/log"], POST: ["/op"] };   // only what the page uses
ipcMain.handle("bridge:call", async (_e, method, route, body) => {
  if (!BRIDGE_ROUTES[method]?.includes(route)) return { error: "route not allowed" };
  if (method === "POST" && route === "/op" && !["restore", "pause", "resume"].includes(body?.op)) return { error: "operation not allowed" };
  try {
    const token = TEST_PORT ? "test" : fs.readFileSync(path.join(ROOT, "data", "bridge_token.txt"), "utf8").trim();
    const r = await fetch(BRIDGE + route, {
      method, signal: AbortSignal.timeout(15000),
      headers: { "X-EditAI-Token": token, "Content-Type": "application/json" },
      body: method === "POST" ? JSON.stringify(body || {}) : undefined,
    });
    if (r.status === 403) return { error: "forbidden: restart the bridge in Resolve" };
    const text = await r.text();
    try { return { status: r.status, data: JSON.parse(text) }; } catch { return { error: `the bridge answered ${r.status} without data` }; }
  } catch (e) {
    if (e?.code === "ENOENT") return { error: "the bridge isn't installed yet: " + (app.isPackaged ? "run Setup.cmd in the VinciEdit folder" : "run python tools/install_bridge.py") };
    return { error: e?.name === "TimeoutError" ? "the bridge didn't answer (is Resolve busy?)" : "the bridge isn't running" };
  }
});

// ---- style library: runs tools/style.py locally (nothing leaves this machine) ----
function findPython() {
  const own = path.join(ROOT, "python-env", "Scripts", "python.exe");   // made by Setup.cmd in the released zip
  if (fs.existsSync(own)) return own;
  const known = path.join(process.env.LOCALAPPDATA || "", "Programs", "Python", "Python312", "python.exe");
  return fs.existsSync(known) ? known : "python";
}

// One run at a time PER TOOL (a long music search no longer blocks the captions list); the bridge itself refuses a
// second editing task, so two tools can never edit Resolve at the same time.
const queues = new Map();
const MAX_OUT = 64 * 1024 * 1024;                           // a runaway tool can't fill main's memory
// Python reads a pipe in the Windows code page, so every non-ASCII character goes as a \uXXXX escape (umlauts, emoji...).
const asciiJson = (v) => JSON.stringify(v).replace(/[\u007f-￿]/g, (c) => "\\u" + c.charCodeAt(0).toString(16).padStart(4, "0"));
function runTool(event, script, cmd, args, onStart) {
  const run = () => new Promise((resolve) => {
    let done = false;
    const finish = (r) => { if (!done) { done = true; resolve(r); } };
    // The AI tools get the key as ONE line on stdin (tools/llm.py), never in an environment, so nothing they start can inherit it.
    // The command's arguments follow as the next stdin line ("@stdin"): no Windows command-line length limit (32 767 chars).
    const aiTool = AI_TOOLS.has(path.basename(script)), cfg = aiTool ? ai.config() : null;
    const env = cfg ? { ...process.env, VINCI_AI_STDIN: "1" } : process.env;
    let p;
    try { p = spawn(findPython(), ["-I", script, "api", cmd, "@stdin"], { cwd: ROOT, windowsHide: true, env }); }
    catch (e) { return finish({ ok: false, error: `could not start Python: ${e.message}` }); }
    p.stdin.on("error", () => {});                             // a tool that exits early must not crash main
    p.stdin.end((cfg ? asciiJson(cfg) + "\n" : "") + asciiJson(args ?? {}) + "\n");
    onStart?.(p);
    let out = "", err = "", pend = "";
    p.stdout.on("data", (d) => { if (out.length < MAX_OUT) out += d; });
    p.stderr.on("data", (d) => {
      if (err.length < MAX_OUT) err += d;
      const lines = (pend + d).split(/\r?\n/); pend = lines.pop();   // a PROGRESS line split between two chunks still arrives whole
      for (const line of lines) if (line.startsWith("PROGRESS ") && !event.sender.isDestroyed()) event.sender.send("style:progress", line.slice(9));
    });
    p.on("error", (e) => finish({ ok: false, error: `could not start Python: ${e.message}` }));
    p.on("close", (code) => {
      const line = out.split(/\r?\n/).reverse().find((l) => l.startsWith("RESULT:"));
      if (!line) return finish({ ok: false, error: redact(err.split(/\r?\n/).filter((l) => l && !l.startsWith("PROGRESS ")).pop()
        || (code ? `the tool stopped (exit code ${code})` : "no result from the tool")) });
      try { const r = JSON.parse(line.slice(7)); if (typeof r?.error === "string") r.error = redact(r.error); finish(r); }
      catch { finish({ ok: false, error: "bad result from the tool" }); }
    });
  });
  const key = path.basename(script), prev = queues.get(key) ?? Promise.resolve();
  const next = prev.then(run, run);
  queues.set(key, next.catch(() => {}));
  return next;
}
// Prompts typed in the overlay: tools/brain.py plans with Claude (no tools) and runs only allowlisted editing steps.
const WORKFLOW_CMDS = ["get", "cut_settings", "start", "join", "keep_all", "captions", "place", "broll_done", "color", "skip_color", "footage", "answered", "skip", "finish", "reset"];
const WORKFLOW_PY = path.join(ROOT, "tools", "workflow.py");
const flowRuns = {};                                         // the running step of each flow ("edit" / "cut"): the only thing abort can end
ipcMain.handle("workflow:call", async (event, cmd, args) => {
  if (!WORKFLOW_CMDS.includes(cmd)) return { ok: false, error: "unknown command" };
  const kind = args?.flow === "cut" ? "cut" : "edit";
  if (cmd === "get") return runTool(event, WORKFLOW_PY, cmd, args);
  const mine = flowRuns[kind] = { proc: null, stopped: false };
  const r = await runTool(event, WORKFLOW_PY, cmd, args, (p) => { mine.proc = p; if (mine.stopped) killTree(p); });
  if (flowRuns[kind] === mine) flowRuns[kind] = null;
  return mine.stopped ? { ok: false, aborted: true } : r;
});
ipcMain.handle("workflow:abort", (event, flow) => {
  const kind = flow === "cut" ? "cut" : "edit", run = flowRuns[kind];
  if (run) { run.stopped = true; if (run.proc) killTree(run.proc); }
  return runTool(event, WORKFLOW_PY, "abort", { running: !!run, ...(kind === "cut" ? { flow: "cut" } : {}) });   // queued: starts once the stopped step is really gone
});
ipcMain.handle("brain:call", async (event, cmd, args) => {
  if (!["ask", "run"].includes(cmd)) return { ok: false, error: "unknown command" };
  return runTool(event, path.join(ROOT, "tools", "brain.py"), cmd, args);
});
const killTree = (p) => spawn("taskkill", ["/PID", String(p.pid), "/T", "/F"], { windowsHide: true });
ipcMain.handle("ai:call", (event, cmd, args) => ai.call(cmd, args));
ipcMain.handle("ai:keys-page", (event, p) => (ai.KEYS_PAGE[p] ? shell.openExternal(ai.KEYS_PAGE[p]) : null));   // fixed pages only

app.on("window-all-closed", () => app.quit());
