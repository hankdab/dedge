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
    parser.add_argument("--windows-cross",action="store_true",help="cross-compile Windows helpers only")
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    env = os.environ.copy()
    if not (env.get("OFFICEBRIDGE_TEST_OPENSSL") or shutil.which("openssl")):
        raise SystemExit("Set OFFICEBRIDGE_TEST_OPENSSL to a local OpenSSL 3 binary")
    env.pop("DEDGE_MAC_PROBE", None)
    env.pop("SAVE_PREVIEW", None)
    env.pop("DEDGE_CHECK_BUNDLE",None)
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
            env.update(DEDGE_BUILD_KIND="bundle-check")
            run("/bin/zsh","source/build_mac.sh")
            env["DEDGE_CHECK_BUNDLE"]=str(work/"dedge-bundle-check.app")
            for implementation, check in [("MacClipboard", "PrivateBoardChecks"),
                                          ("MacFileDrag", "DragChecks"),
                                          ("MacReturnCursor", "ReturnCursorChecks")]:
                run("/usr/bin/xcrun", "swiftc", "-O", "-swift-version", "5", "-framework", "AppKit",
                    f"source/{implementation}.swift", *(["source/MacMedia.swift"] if implementation=="MacClipboard" else []),
                    f"verification/{check}.swift", "-o", work/check)
            env["DEDGE_MAC_PROBE"] = str(work/"PrivateBoardChecks")
            run(work/"DragChecks")
            run(work/"ReturnCursorChecks")
            run("/usr/bin/xcrun", "swiftc", "-swift-version", "5", "-warnings-as-errors",
                "source/MacClipboard.swift","source/MacMedia.swift","source/MacAudio.swift",
                "verification/AudioCheck.swift", "-o", work/"AudioCheck")
            run(work/"AudioCheck")
            run("/usr/bin/xcrun","swiftc","-swift-version","5","-D","DEDGE_PREVIEW","-warnings-as-errors",
                "source/MacPlan.swift","source/MacClipboard.swift","source/MacMedia.swift","source/MacFileDrag.swift",
                "source/MacFileFeedback.swift","source/MacFileSession.swift","verification/HaloCheck.swift","-o",work/"HaloCheck")
            run(work/"HaloCheck",work/"halo.png")
            run("/usr/bin/xcrun","swiftc","-O","-swift-version","5","-D","DEDGE_PREVIEW","-warnings-as-errors",
                "source/MacPlan.swift","source/MacFileDrag.swift","source/MacFileFeedback.swift",
                "source/MacFileSession.swift","verification/FileSessionCheck.swift","-o",work/"FileSessionCheck")
            run(work/"FileSessionCheck")
            run("/usr/bin/xcrun","clang++","-std=c++17","-Wall","-Wextra","-Werror","source/WindowsAudio.cpp","-o",work/"PCMCheck")
            run(work/"PCMCheck")
        if args.windows_cross:
            sys.path.insert(0,str(root/"source"))
            from build_windows import build_helpers
            build_helpers(work,"x86_64-w64-mingw32-g++",env)
            print("Cross-compiled two Windows x64 helpers. No Windows programs executed.",flush=True)
        for folder in ("source", "verification"):
            run(sys.executable, "-B", "-m", "unittest", "discover", "-v", cwd=root/folder)
        if args.web:
            for script in ("web-check.cjs", "crossing-check.cjs"):
                run("node", root/"verification"/script)


if __name__ == "__main__":
    main()
