"""Build the Chinese per-user MSI on Windows x64 with the CPython 3.12 MSI tools."""
import ctypes as C
import hashlib
import json
from pathlib import Path
import re
import sys
import tempfile
import uuid

ROOT = Path(__file__).resolve().parents[1]
VERSION = "0.4.13"
ICON = ROOT / "assets" / "dedge.ico"
# Version the cached icon name without changing the upgrade family or shortcut names.
ICON_ID = "dedge" + VERSION.replace(".", "") + ".ico"


def status(code):
    if code:
        raise C.WinError(code)


def create_database(msi, path, work):
    """Set the Chinese code page before writing any strings. All MSI APIs use UTF-16."""
    handle = C.c_uint()
    summary = C.c_uint()
    table = work / "_ForceCodepage.idt"
    table.write_bytes(b"\r\n\r\n936\t_ForceCodepage\r\n")
    status(msi.MsiOpenDatabaseW(str(path), C.c_void_p(3), C.byref(handle)))
    try:
        status(msi.MsiDatabaseImportW(handle, str(work), table.name))
        status(msi.MsiGetSummaryInformationW(handle, None, 1, C.byref(summary)))
        try:
            # PID_CODEPAGE needs VT_I2. msilib's generic integer setter uses VT_I4.
            status(msi.MsiSummaryInfoSetPropertyW(summary, 1, 2, 936, None, None))
            status(msi.MsiSummaryInfoPersist(summary))
        finally:
            msi.MsiCloseHandle(summary)
        status(msi.MsiDatabaseCommit(handle))
    finally:
        msi.MsiCloseHandle(handle)


def identifier(value):
    return hashlib.sha256(value.casefold().encode("utf-8")).hexdigest()[:22]


def long_name(path):
    name = path.name
    if re.fullmatch(r"[A-Za-z0-9_]{1,8}(?:[.][A-Za-z0-9_]{1,3})?", name):
        return name
    return "D" + identifier(path.as_posix())[:7].upper() + "|" + name


def file_info(msi, file):
    if file.suffix.lower() in {".exe", ".dll", ".pyd"}:
        version = C.create_unicode_buffer(128)
        length = C.c_uint(len(version))
        language = C.create_unicode_buffer(128)
        chars = C.c_uint(len(language))
        if not msi.MsiGetFileVersionW(str(file), version, C.byref(length),
                                      language, C.byref(chars)) and version.value:
            return version.value, None
    data = (C.c_int32 * 5)(20)
    status(msi.MsiGetFileHashW(str(file), 0, C.byref(data)))
    return None, tuple(data[1:])


def populate(db, msi, folder, work):
    from msilib import Binary, FCICreate, add_data, add_stream, gen_uuid, schema
    import msilib as m

    for table in schema.tables:
        table.create(db)
    add_data(db, "_Validation", schema._Validation_records)
    summary = db.GetSummaryInformation(20)
    for key, value in (
        (m.PID_TITLE, "Installation Database"), (m.PID_SUBJECT, f"dedge {VERSION} (x64)"),
        (m.PID_AUTHOR, "hankdab"), (m.PID_TEMPLATE, "x64;2052"), (m.PID_REVNUMBER, gen_uuid()),
        (m.PID_WORDCOUNT, 10), (m.PID_PAGECOUNT, 500), (m.PID_APPNAME, "Windows Installer"),
        (m.PID_COMMENTS, "dedge for Windows x64, per-user installation. https://github.com/hankdab/dedge")
    ):
        summary.SetProperty(key, value)
    summary.Persist()
    del summary
    layout = (ROOT / "source/windows_installer.json").read_text(encoding="utf-8")
    tables = json.loads(layout.replace("@VERSION@", VERSION))
    product = dict(tables["Property"])
    family = uuid.UUID(product["UpgradeCode"])

    def guid(name):
        return "{" + str(uuid.uuid5(family, name.casefold())).upper() + "}"

    tables["Property"] += [("ProductCode", guid("product:" + VERSION)), ("ARPPRODUCTICON", ICON_ID)]
    for name, rows in tables.items():
        add_data(db, name, rows)
    add_data(db, "Icon", [(ICON_ID, Binary(str(ICON)))])
    add_data(db, "Binary", [("DedgeImage", Binary(str(ICON)))])
    directories = [("TARGETDIR", None, "SourceDir"), ("LocalAppDataFolder", "TARGETDIR", "."),
                   ("DEPROGS", "LocalAppDataFolder", "Programs"), ("INSTALLFOLDER", "DEPROGS", "dedge"),
                   ("DesktopFolder", "TARGETDIR", "."), ("ProgramMenuFolder", "TARGETDIR", ".")]
    components, links, registry, cleanup = [], [], [], []

    def component(directory, key, remove=False):
        code = identifier(key)
        cid, reg = "C_" + code, "R_" + code
        # 64-bit component, per-user HKCU key path. Never remove preferences or pairing files.
        components.append((cid, guid("component:" + key), directory, 260, None, reg))
        links.append(("Dedge", cid))
        registry.append((reg, 1, r"Software\hankdab\dedge\Installer", cid, VERSION, cid))
        if remove:
            cleanup.append(("E_" + code, cid, None, directory, 2))
        return cid

    paths = sorted(folder.rglob("*"), key=lambda p: p.relative_to(folder).as_posix().casefold())
    ids = {Path("."): "INSTALLFOLDER"}
    owners = {Path("."): component("INSTALLFOLDER", "folder:.", True)}
    hashes, files, cabinet = [], [], []
    for path in paths:
        if path.is_symlink() or not path.resolve().is_relative_to(folder.resolve()):
            raise ValueError(f"Unsafe payload path {path}")
        rel = path.relative_to(folder)
        key = identifier(rel.as_posix())
        if path.is_dir():
            ids[rel] = "D_" + key
            directories.append((ids[rel], ids[rel.parent], long_name(rel)))
            owners[rel] = component(ids[rel], "folder:" + rel.as_posix(), True)
        else:
            fid = "F_" + key
            version, digest = file_info(msi, path)
            if digest:
                hashes.append((fid, 0, *digest))
            cabinet.append((str(path), fid))
            files.append((fid, owners[rel.parent], long_name(rel), path.stat().st_size,
                          version, None, 512, len(cabinet)))
    shortcuts = []
    for ident, target, directory in (("DeskApp", "dedge.exe", "DesktopFolder"),
                                     ("StartApp", "dedge.exe", "ProgramMenuFolder"),
                                     ("StartHelp", "INSTALL.txt", "ProgramMenuFolder")):
        if not (folder / target).is_file():
            raise FileNotFoundError(target)
        help_link = ident == "StartHelp"
        shortcuts.append((ident, directory, "HELPDDG|dedge 安装与配对" if help_link else "dedge",
                          component(directory, "shortcut:" + ident), "[#F_" + identifier(target) + "]", None,
                          "dedge 安装与配对说明" if help_link else "dedge · 消除边界", None,
                          None if help_link else ICON_ID, None if help_link else 0, 1, "INSTALLFOLDER"))
    for name, rows in (("Directory", directories), ("Component", components), ("FeatureComponents", links),
                       ("Registry", registry), ("RemoveFile", cleanup), ("Shortcut", shortcuts),
                       ("File", files), ("MsiFileHash", hashes)):
        add_data(db, name, rows)
    cab = work / "dedge.cab"
    FCICreate(str(cab), cabinet)
    add_data(db, "Media", [(1, len(cabinet), None, "#" + cab.name, None, None)])
    add_stream(db, cab.name, str(cab))
    db.Commit()
    print(f"Built a per-user MSI with {len(cabinet)} files, original upgrade family and shared icons.")


def main():
    if sys.platform != "win32" or sys.version_info[:2] != (3, 12) or C.sizeof(C.c_void_p) != 8:
        raise SystemExit("Use CPython 3.12 x64 on Windows to build this MSI")
    import msilib
    import build_windows
    destination = ROOT / "dist" / "windows-package"
    destination.mkdir(parents=True, exist_ok=False)
    folder = build_windows.main()
    msi = C.WinDLL("msi")
    with tempfile.TemporaryDirectory(dir=destination, prefix="pack-") as temp:
        work = Path(temp)
        target = work / f"dedge-{VERSION}-Windows-x64.msi"
        create_database(msi, target, work)
        db = msilib.OpenDatabase(str(target), msilib.MSIDBOPEN_TRANSACT)
        try:
            populate(db, msi, folder, work)
        finally:
            db.Close()
        output = destination / target.name
        target.rename(output)
    print(output.name, hashlib.sha256(output.read_bytes()).hexdigest())


if __name__ == "__main__":
    main()
