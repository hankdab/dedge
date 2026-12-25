"""Exercise a copied app without using any installed Python as a worker."""
import argparse
import hashlib
from pathlib import Path
import plistlib
import shutil
import subprocess
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]


def verify_application(app, work):
    app = app.resolve()
    if any(path.is_symlink() for path in app.rglob("*")):
        raise ValueError("Unexpected symlink in the app")
    moved = work / "移动后 · test folder" / "dedge.app"
    shutil.copytree(app, moved)
    contents = moved / "Contents"
    info = plistlib.loads((contents / "Info.plist").read_bytes())
    fixture = info["CFBundleIdentifier"] == "local.dedge.bundlecheck"
    if not fixture and info["CFBundleIdentifier"] != "local.officeinputbridge.mac":
        raise ValueError("Unexpected app identity")
    exe = contents / "MacOS/OfficeInputBridge"
    helper = contents / "Helpers/dedge-runtime"
    resources = contents / "Resources"
    archive = resources / "python314.zip"
    if (resources / "embedded_session.py").exists() != fixture:
        raise ValueError("Wrong test fixture policy")
    with zipfile.ZipFile(archive) as lib:
        names = set(lib.namelist())
        if not {"encodings/__init__.py", "socket.py", "ssl.py", "pathlib/__init__.py"} <= names:
            raise ValueError("Missing standard library files")
        if not all(name.endswith(".py") and not name.startswith(("/", "../", "test/", "site-packages/",
                   "ensurepip/", "pip/", "tkinter/", "idlelib/")) for name in names):
            raise ValueError("Unexpected standard library files")
    notices = (resources / "Runtime-Licenses.txt").read_text(encoding="utf8")
    for name in ("PYTHON SOFTWARE FOUNDATION LICENSE", "Apache License", "OpenSSL", "Unicode License"):
        if name not in notices:
            raise ValueError(f"Missing {name} notice")
    binaries = [helper, *sorted((contents / "Frameworks").iterdir())]
    if not fixture:
        binaries.append(exe)
    for binary in binaries:
        arches = subprocess.check_output(["/usr/bin/lipo", "-archs", binary], text=True, timeout=20)
        if set(arches.split()) != {"arm64", "x86_64"}:
            raise ValueError(f"Unexpected architectures for {binary.name}: {arches}")
    subprocess.run(["/usr/bin/codesign", "--verify", "--deep", "--strict", "--all-architectures",
                    moved], check=True, timeout=30)

    def manifest():
        return {p.relative_to(moved): hashlib.sha256(p.read_bytes()).digest()
                for p in moved.rglob("*") if p.is_file()}

    before = manifest()
    home = work / "disposable home"
    home.mkdir()
    for name in ("sitecustomize", "ssl", "mac_transport", "mac_media"):
        (home / (name + ".py")).write_text('raise RuntimeError("unexpected import")\n')
    env = {"HOME": str(home), "TMPDIR": str(home), "PATH": "", "LANG": "en_US.UTF-8",
           "PYTHONPATH": str(home), "PYTHONHOME": str(home), "PYTHONOPTIMIZE": "2",
           "PYTHONEXECUTABLE": "/missing/python3", "__PYVENV_LAUNCHER__": "/missing/venv",
           "OPENSSL_CONF": "/missing/openssl.cnf"}

    def run(program, *args, expected=0):
        result = subprocess.run([program, *args], cwd=home, env=env, stdin=subprocess.DEVNULL,
                                capture_output=True, timeout=20)
        if result.returncode != expected:
            raise RuntimeError((program.name, args[0], result.returncode, result.stderr[:512]))
        return result.stdout

    for program, arg in ((exe, "--runtime-self-test"), (helper, "check")):
        output = run(program, arg)
        if b"dedge runtime OK" not in output or b"TLS 1.3" not in output:
            raise ValueError("Runtime check did not run")
    # Invalid addresses are rejected before any connection or credential access.
    args = ["127.0.0.1", "127.0.0.1", "missing.crt", "missing.key", "peer.crt"]
    run(helper, "transport", *args, '["windows","dual",false,"off",false]', expected=2)
    run(helper, "media", *args, "clipboard", expected=2)
    run(helper, "-c", "pass", expected=64)
    run(helper, "check", "extra", expected=64)
    if not fixture:
        run(helper, "loopback", *args, expected=64)
    if before != manifest():
        raise ValueError("Worker modified its own bundle")
    # Damage only the temporary copy. Both entry points must fail closed.
    archive.rename(work / "missing.zip")
    run(exe, "--runtime-self-test", expected=66)
    run(helper, "check", expected=66)
    print("Relocation, empty PATH, isolated imports, worker arguments and missing runtime passed.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("app", type=Path)
    args = parser.parse_args()
    out = ROOT / "dist"
    out.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out, prefix="runtime-verification-") as tmp:
        verify_application(args.app, Path(tmp))
