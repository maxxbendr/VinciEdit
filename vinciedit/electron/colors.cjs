// Saved color grading styles: data/color_styles.json, plus the finished look of each as data/luts/<id>.cube (used by tools/color.py).
const fs = require("fs"), path = require("path"), crypto = require("crypto");

module.exports = (dir) => {
  const FILE = path.join(dir, "color_styles.json"), cubeOf = (id, ext = "cube") => path.join(dir, "luts", `${id}.${ext}`);
  const read = () => (fs.existsSync(FILE) ? JSON.parse(fs.readFileSync(FILE, "utf8")) : []);       // a damaged file stops here instead of being overwritten
  const write = (list) => { fs.mkdirSync(dir, { recursive: true }); fs.writeFileSync(FILE + ".tmp", JSON.stringify(list)); fs.renameSync(FILE + ".tmp", FILE); };
  const fail = (m) => { throw new Error(m); };
  const find = (list, id) => list.find((s) => s.id === id) ?? fail("That style was deleted.");
  const named = (list, id, name) => {
    const n = String(name ?? "").trim().slice(0, 60) || fail("Give it a name first.");
    if (list.some((s) => s.id !== id && s.name.toLowerCase() === n.toLowerCase())) fail(`There is already a color style called "${n}".`);
    return n;
  };
  const cmds = {
    styles: () => read(),
    save: (a) => {
      const list = read(), old = a.id ? find(list, a.id) : null, name = named(list, a.id, a.name);
      if (typeof a.cube !== "string" || a.cube.length > 4e6 || !/^LUT_3D_SIZE \d+\n[\d.\s]+$/.test(a.cube)) fail("That look could not be saved.");
      const s = { id: old?.id ?? crypto.randomUUID(), name, look: a.look, video: String(a.video ?? ""), thumb: String(a.thumb ?? "").slice(0, 2e5) };
      fs.mkdirSync(path.join(dir, "luts"), { recursive: true });
      fs.writeFileSync(cubeOf(s.id), a.cube);
      write(old ? list.map((x) => (x === old ? s : x)) : [...list, s]);
      return s;
    },
    save_read: (a) => {                                       // the grade tools/color.py just read from Resolve
      const list = read(), old = a.id ? find(list, a.id) : null, name = named(list, a.id, a.name);
      if (!fs.existsSync(cubeOf("_read"))) fail("Read the grade from Resolve first.");
      const s = { id: old?.id ?? crypto.randomUUID(), name, resolve: true, thumb: String(a.thumb ?? "").slice(0, 2e5) };
      fs.rmSync(cubeOf(s.id, "drx"), { force: true });
      for (const ext of ["cube", "drx"]) if (fs.existsSync(cubeOf("_read", ext))) fs.renameSync(cubeOf("_read", ext), cubeOf(s.id, ext));
      write(old ? list.map((x) => (x === old ? s : x)) : [...list, s]);
      return s;
    },
    cube: (a) => {                                            // the style's look as a .cube, for the before/after preview
      const s = find(read(), a.id);
      if (!fs.existsSync(cubeOf(s.id))) fail("The saved look of this style is missing.");
      return fs.readFileSync(cubeOf(s.id), "utf8");
    },
    rename: (a) => { const list = read(), s = find(list, a.id); s.name = named(list, s.id, a.name); write(list); return s; },
    delete: (a) => {
      const list = read(), s = list.find((x) => x.id === a.id);
      if (s) { write(list.filter((x) => x !== s)); for (const ext of ["cube", "drx"]) fs.rmSync(cubeOf(s.id, ext), { force: true }); }
      return {};
    },
  };
  return { has: (c) => Object.hasOwn(cmds, c), run: (c, a) => { try { return { ok: true, result: cmds[c](a ?? {}) }; } catch (e) { return { ok: false, error: e.message }; } } };
};
