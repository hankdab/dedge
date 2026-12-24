"""Run repeatable offline checks. No install, general clipboard or LAN access."""
import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--mac", action="store_true", help="build AppKit previews and private probes")
    parser.add_argument("--web", action="store_true", help="check previews using local Playwright + Chrome")
    parser.add_argument("--large", action="store_true", help="generate a disposable 130 MiB stream")
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    env = os.environ.copy()
    if not (env.get("OFFICEBRIDGE_TEST_OPENSSL") or shutil.which("openssl")):
        raise SystemExit("Set OFFICEBRIDGE_TEST_OPENSSL to a local OpenSSL 3 binary")
    env.pop("DEDGE_MAC_PROBE", None)
    env.pop("SAVE_PREVIEW", None)
    env["DEDGE_LARGE_FIXTURE"] = "yes" if args.large else "no"
    out = root / "dist"
    out.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out, prefix="self-test-") as directory:
        work = Path(directory)
        env.update(TMPDIR=directory, TEMP=directory, TMP=directory, DEDGE_SCREENSHOTS=directory)

        def run(*command, cwd=root):
            subprocess.run(command, cwd=cwd, env=env, check=True, timeout=180)

        if args.mac:
            if sys.platform != "darwin":
                raise SystemExit("--mac needs a Mac with Xcode")
            env.update(OFFICEBRIDGE_OUT=directory, DEDGE_BUILD_KIND="preview")
            run("/bin/zsh", "source/build_mac.sh")
            run(work/"dedge-preview.app/Contents/MacOS/OfficeInputBridge", "--ui-render",
                work/"network.png", "quality", "--compact")
            for implementation, check in [("MacClipboard", "PrivateBoardChecks"),
                                          ("MacFileDrag", "DragChecks")]:
                run("/usr/bin/xcrun", "swiftc", "-swift-version", "5", "-framework", "AppKit",
                    f"source/{implementation}.swift", f"verification/{check}.swift", "-o", work/check)
            env["DEDGE_MAC_PROBE"] = str(work/"PrivateBoardChecks")
            run(work/"DragChecks")
        for folder in ("source", "verification"):
            run(sys.executable, "-B", "-m", "unittest", "discover", "-v", cwd=root/folder)
        if args.web:
            for script in ("web-check.cjs", "crossing-check.cjs"):
                run("node", root/"verification"/script)


if __name__ == "__main__":
    main()
