"""Puts an .ico into a Windows .exe (replaces its icons), using Windows' own resource functions (no extra tools).

  python release/exe_icon.py <file.exe> <icon.ico>
"""
import ctypes
import struct
import sys
from ctypes import wintypes

RT_ICON, RT_GROUP_ICON = 3, 14
LOAD_LIBRARY_AS_DATAFILE = 0x2
k32 = ctypes.WinDLL("kernel32", use_last_error=True)
k32.LoadLibraryExW.restype = wintypes.HMODULE
k32.LoadLibraryExW.argtypes = [wintypes.LPCWSTR, wintypes.HANDLE, wintypes.DWORD]
k32.FreeLibrary.argtypes = [wintypes.HMODULE]
NAMEPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HMODULE, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p)
LANGPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HMODULE, ctypes.c_void_p, ctypes.c_void_p, wintypes.WORD, ctypes.c_void_p)
k32.EnumResourceNamesW.argtypes = [wintypes.HMODULE, ctypes.c_void_p, NAMEPROC, ctypes.c_void_p]
k32.EnumResourceLanguagesW.argtypes = [wintypes.HMODULE, ctypes.c_void_p, ctypes.c_void_p, LANGPROC, ctypes.c_void_p]
k32.BeginUpdateResourceW.restype = wintypes.HANDLE
k32.BeginUpdateResourceW.argtypes = [wintypes.LPCWSTR, wintypes.BOOL]
k32.UpdateResourceW.argtypes = [wintypes.HANDLE, ctypes.c_void_p, ctypes.c_void_p, wintypes.WORD, ctypes.c_void_p, wintypes.DWORD]
k32.EndUpdateResourceW.argtypes = [wintypes.HANDLE, wintypes.BOOL]


def _name(p):
    """A resource name: a number (< 0x10000) or a string."""
    return p if p < 0x10000 else ctypes.wstring_at(p)


def _ptr(name):
    return ctypes.c_void_p(name) if isinstance(name, int) else ctypes.c_wchar_p(name)


def existing(exe):
    """[(type, name, language)] of the icons and icon groups in the exe."""
    h = k32.LoadLibraryExW(exe, None, LOAD_LIBRARY_AS_DATAFILE)
    if not h:
        raise OSError(ctypes.get_last_error(), "can't open " + exe)
    found = []
    try:
        for rtype in (RT_GROUP_ICON, RT_ICON):
            names = []
            k32.EnumResourceNamesW(h, rtype, NAMEPROC(lambda m, t, n, l: names.append(_name(n)) or True), None)
            for n in names:
                k32.EnumResourceLanguagesW(h, rtype, _ptr(n), LANGPROC(lambda m, t, nn, lang, l: found.append((rtype, n, lang)) or True), None)
    finally:
        k32.FreeLibrary(h)
    return found


def set_icon(exe, ico):
    data = open(ico, "rb").read()
    reserved, kind, count = struct.unpack_from("<HHH", data, 0)
    assert reserved == 0 and kind == 1 and count > 0, "not an .ico file"
    old = existing(exe)
    groups = [(n, lang) for t, n, lang in old if t == RT_GROUP_ICON]
    group, lang = groups[0] if groups else (1, 1033)            # keep the main group's name, so Windows shows it
    h = k32.BeginUpdateResourceW(exe, False)
    if not h:
        raise OSError(ctypes.get_last_error(), "can't edit " + exe)
    ok = True
    for t, n, l in old:                                          # remove every old icon
        ok &= bool(k32.UpdateResourceW(h, t, _ptr(n), l, None, 0))
    grp = struct.pack("<HHH", 0, 1, count)
    for i in range(count):
        w, hgt, colors, res, planes, bits, size, offset = struct.unpack_from("<BBBBHHII", data, 6 + 16 * i)
        img = data[offset:offset + size]
        buf = ctypes.create_string_buffer(img, len(img))
        ok &= bool(k32.UpdateResourceW(h, RT_ICON, ctypes.c_void_p(i + 1), lang, buf, len(img)))
        grp += struct.pack("<BBBBHHIH", w, hgt, colors, res, planes, bits, size, i + 1)
    gbuf = ctypes.create_string_buffer(grp, len(grp))
    ok &= bool(k32.UpdateResourceW(h, RT_GROUP_ICON, _ptr(group), lang, gbuf, len(grp)))
    if not k32.EndUpdateResourceW(h, not ok) or not ok:
        raise OSError(ctypes.get_last_error(), "changing the icon failed")
    return count


if __name__ == "__main__":
    print(set_icon(sys.argv[1], sys.argv[2]), "icon sizes written")
