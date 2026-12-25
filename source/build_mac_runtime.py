"""Build the relocatable Mac worker from a pinned PSF package, without installing it."""
import argparse
import hashlib
from html.parser import HTMLParser
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import zipfile

SOURCE = Path(__file__).resolve().parent
PACKAGE = "python-3.14.11-macos11.pkg"
URL = "https://www.python.org/ftp/python/3.14.11/" + PACKAGE
SHA256 = "ce89b7aaf6567e80fb08ff2e99626c5779ebf40cba81bcae477060a4b7eefbf9"
BASE = "/Library/Frameworks/Python.framework/Versions/3.14/"
LIBS = {"Python": "libpython3.14.dylib", "lib/libssl.3.dylib": "libssl.3.dylib",
        "lib/libcrypto.3.dylib": "libcrypto.3.dylib"}
# Keep the native surface narrow. No pip, Tk, ctypes, test modules or generic CLI.
EXTENSIONS = """
_bisect _blake2 _decimal _hashlib _heapq _hmac _json
_md5 _pickle _queue _random _sha1 _sha2 _sha3 _socket _ssl _statistics _struct
_uuid array binascii fcntl math select unicodedata zlib
""".split()
PACKAGES = {"collections", "encodings", "importlib", "json", "pathlib", "re", "urllib",
            "compression", "zipfile"}
MODULES = set("""
__future__ _ast_unparse _collections_abc _colorize _compat_pickle _opcode_metadata
_py_abc _py_warnings _pydatetime _pydecimal _pyio _pylong _strptime _threading_local
_weakrefset abc annotationlib argparse ast base64 bisect calendar codecs contextlib
contextvars copy copyreg dataclasses datetime decimal difflib dis enum fnmatch fractions
functools genericpath gettext glob gzip hashlib heapq hmac inspect io ipaddress keyword
linecache locale ntpath numbers opcode operator os pickle pickletools platform posixpath
pprint queue random reprlib runpy secrets selectors shutil signal socket ssl stat
statistics string stringprep struct tempfile textwrap threading token tokenize traceback
types typing uuid warnings weakref zipimport
""".split())


def run(*args):
    subprocess.run(args, check=True)


def verify_package(path):
    if not path.is_file():
        raise SystemExit(f"Set DEDGE_PYTHON_PKG to the downloaded file from {URL} (do not install it).")
    digest = hashlib.sha256()
    with path.open("rb") as fp:
        for block in iter(lambda: fp.read(1024 * 1024), b""):
            digest.update(block)
    if digest.hexdigest() != SHA256:
        raise SystemExit("Unexpected CPython installer SHA-256. Refusing to extract it.")


def make_archive(stdlib, target):
    # Stored .py works with any supported build-host Python, including older bytecode formats.
    with zipfile.ZipFile(target, "x", compression=zipfile.ZIP_STORED) as archive:
        for file in sorted(stdlib.rglob("*.py")):
            item = file.relative_to(stdlib)
            if len(item.parts) == 1:
                if item.stem not in MODULES:
                    continue
            elif item.parts[0] not in PACKAGES or "zstd" in item.parts:
                continue
            if file.is_symlink():
                raise ValueError(f"Unexpected symbolic link in the standard library: {item}")
            archive.writestr(zipfile.ZipInfo(item.as_posix()), file.read_bytes())


class Notices(HTMLParser):
    def __init__(self):
        super().__init__()
        self.text = []

    def handle_data(self, data):
        self.text.append(data)

    def handle_starttag(self, tag, attrs):
        if tag in ("p", "pre", "h2", "h3"):
            self.text.append("\n")

    def handle_endtag(self, tag):
        if tag in ("p", "pre", "h2", "h3"):
            self.text.append("\n")


def notices(expanded, stdlib, target):
    # Preserve the PSF license and the complete PSF-supplied third-party notices.
    html = (expanded / "Python_Documentation.pkg/Payload/license.html").read_text(encoding="utf8")
    section = html.index('<section id="licenses-and-acknowledgements-for-incorporated-software">')
    parser = Notices()
    parser.feed(html[section:html.index("</section>\n</section>", section) + len("</section>")])
    extra = "".join(parser.text).replace("¶", "")
    for marker in ("Apache License", "libmpdec", "Unicode License", "OpenSSL"):
        if marker not in extra:
            raise ValueError("Incomplete CPython acknowledgements")
    text = ("CPython 3.14.11 (Python Software Foundation), OpenSSL 3.5.10 (OpenSSL Project)\n"
            + URL + "\nSHA-256 " + SHA256 + "\n"
            "dedge includes a subset of the standard library. Native components are relocated "
            "using bundle-relative Mach-O install names and re-signed. Third-party components "
            "retain their own licenses. The upstream acknowledgements include optional parts "
            "not present in this distribution.\n\n")
    target.write_text(text + (stdlib / "LICENSE.txt").read_text(encoding="utf8") + extra, encoding="utf8")


def sign(target, identity):
    # Ad-hoc signatures have no Team ID to match across dylibs. Limit this exception
    # to the ad-hoc helper, keep code integrity and restrict dyld environment overrides.
    options = "hard,kill,restrict" if identity == "-" and target.name == "dedge-runtime" else "runtime"
    run("/usr/bin/codesign", "--force", "--sign", identity, "--options", options,
        "--timestamp=none", target)


def audit_binaries(binaries):
    for arch in ("arm64", "x86_64"):
        deps = subprocess.check_output(["/usr/bin/otool", "-arch", arch, "-L", *binaries], text=True)
        current = None
        inspected = set()
        for line in deps.splitlines():
            if line.endswith(":"):
                current = Path(line.split(" (architecture ", 1)[0].removesuffix(":"))
                inspected.add(current)
                continue
            item = line.strip().split(" (compatibility version", 1)[0]
            if item.startswith(("/usr/lib/", "/System/Library/")):
                continue
            if current and item.startswith("@loader_path/"):
                path = (current.parent / item.removeprefix("@loader_path/")).resolve()
                if path in binaries:
                    continue
            raise ValueError(f"Unexpected {arch} dependency in {current}: {item}")
        if inspected != set(binaries):
            raise ValueError(f"Incomplete {arch} dependency check")


def build(pkg, app, identity, fixture):
    contents = app.resolve() / "Contents"
    resources = contents / "Resources"
    frameworks = contents / "Frameworks"
    helper = contents / "Helpers/dedge-runtime"
    if not resources.is_dir() or (fixture and app.name != "dedge-bundle-check.app"):
        raise SystemExit("Invalid build destination")
    with tempfile.TemporaryDirectory(prefix="psf-", dir=app.parent) as work:
        work = Path(work)
        local = work / PACKAGE
        shutil.copyfile(pkg, local)
        # Verify the exact bytes passed to pkgutil. No installer scripts are executed.
        verify_package(local)
        expanded = work / "expanded"
        run("/usr/sbin/pkgutil", "--expand-full", local, expanded)
        root = expanded / "Python_Framework.pkg/Payload/Versions/3.14"
        stdlib = root / "lib/python3.14"
        make_archive(stdlib, resources / "python314.zip")
        notices(expanded, stdlib, resources / "Runtime-Licenses.txt")
        frameworks.mkdir()
        helper.parent.mkdir()
        binaries = []
        for source, name in LIBS.items():
            lib = frameworks / name
            shutil.copyfile(root / source, lib)
            binaries.append(lib)
        for name in EXTENSIONS:
            source = stdlib / "lib-dynload" / (name + ".cpython-314-darwin.so")
            lib = frameworks / source.name
            shutil.copyfile(source, lib)
            binaries.append(lib)
        for lib in binaries:
            args = []
            if lib.suffix == ".dylib":
                args += ["-id", "@loader_path/" + lib.name]
            if lib.name.startswith(("_ssl.", "_hashlib.", "libssl.")):
                for name in ("libssl.3.dylib", "libcrypto.3.dylib"):
                    if lib.name != name:
                        args += ["-change", BASE + "lib/" + name, "@loader_path/" + name]
            if args:
                run("/usr/bin/install_name_tool", *args, lib)
            sign(lib, identity)
        flags = ["-DDEDGE_BUNDLE_CHECK"] if fixture else []
        run("/usr/bin/xcrun", "clang", "-O2", "-Wall", "-Wextra", "-Werror", "-arch", "arm64",
            "-arch", "x86_64", "-mmacosx-version-min=13.0", "-Wl,-headerpad_max_install_names",
            "-I", root / "include/python3.14", *flags, SOURCE / "mac_runtime.c",
            frameworks / LIBS["Python"], "-o", helper)
        run("/usr/bin/install_name_tool", "-change", "@loader_path/" + LIBS["Python"],
            "@loader_path/../Frameworks/" + LIBS["Python"], helper)
        sign(helper, identity)
        audit_binaries(binaries + [helper])
    print("Verified both architectures and bundle-local dependencies for", len(binaries) + 1, "native files.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("app", type=Path)
    parser.add_argument("--identity", required=True)
    parser.add_argument("--fixture", action="store_true")
    args = parser.parse_args()
    pkg = Path(os.environ.get("DEDGE_PYTHON_PKG", SOURCE.parent / "dist" / PACKAGE))
    if not pkg.is_file():
        raise SystemExit(f"Download {URL} and set DEDGE_PYTHON_PKG to its absolute path.")
    build(pkg, args.app, args.identity, args.fixture)
