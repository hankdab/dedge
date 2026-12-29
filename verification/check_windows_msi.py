"""Exercise the MSI on a disposable GitHub-hosted Windows runner only."""
import hashlib
import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import urllib.request


ROOT = Path(__file__).resolve().parents[1]
PRIOR = "dedge-0.4.6-Windows-x64.msi"
PRIOR_SHA = "f83fbdb63cb781ad8d7ffe89d3b18f38793b15aa9ad15ac810465a0c6cd8dc5f"


def verify_pe(exe, icon):
    """Require the *actual* PE resources, not just a nearby ICO filename."""
    import pefile
    pe = pefile.PE(str(exe), fast_load=True)
    try:
        pe.parse_data_directories(directories=[pefile.DIRECTORY_ENTRY["IMAGE_DIRECTORY_ENTRY_RESOURCE"]])
        entries = {item.id: item.directory.entries for item in pe.DIRECTORY_ENTRY_RESOURCE.entries}
        def content(item):
            data = item.directory.entries[0].data.struct
            return pe.get_data(data.OffsetToData, data.Size)
        frames = {item.id: content(item) for item in entries[3]}
        group = content(entries[14][0])
        assert group[:6] == icon[:6]
        count = struct.unpack_from("<H", icon, 4)[0]
        assert count == 14 == len(frames)
        for index in range(count):
            offset = 6 + index * 16
            target = 6 + index * 14
            assert group[target:target+12] == icon[offset:offset+12]
            length, start = struct.unpack_from("<II", icon, offset + 8)
            rid = struct.unpack_from("<H", group, target + 12)[0]
            assert frames[rid] == icon[start:start+length]
        print("All 14 embedded Windows icon frames match the master ICO.")
    finally:
        pe.close()


def setup(op, msi, work):
    log = work / (msi.stem + "-" + op + ".log")
    result = subprocess.run(["msiexec.exe", "/" + op, str(msi), "/qn", "/norestart",
                             "REBOOT=ReallySuppress", "/L*v", str(log)], timeout=240)
    if result.returncode:
        raw = log.read_bytes()
        text = raw.decode("utf-16" if raw.startswith(b"\xff\xfe") else "utf-8", "replace")
        messages = [line[:300] for line in text.splitlines()
                    if any(part in line for part in ("Error ", "Return value 3", "failed", "Note: 1: 2"))]
        raise RuntimeError(f"MSI {op} failed ({result.returncode}): {messages[-10:]}")


def test_install(package, work):
    previous = work / PRIOR
    url = "https://github.com/hankdab/dedge/releases/download/v0.4.6/" + PRIOR
    with urllib.request.urlopen(url, timeout=90) as response:
        payload = response.read()
    if hashlib.sha256(payload).hexdigest() != PRIOR_SHA:
        raise RuntimeError("Unexpected previous installer")
    previous.write_bytes(payload)
    local = Path(os.environ["LOCALAPPDATA"])
    installed = local / "Programs/dedge"
    settings = local / "OfficeInputBridge"
    if installed.exists() or settings.exists():
        raise RuntimeError("Requires a clean, disposable runner")
    setup("i", previous, work)
    assert (installed / "dedge.exe").is_file()
    settings.mkdir()
    layout = settings / "layout.json"
    fixture = b'{"side":"left","guide_seen":true,"fixture":"upgrade"}'
    layout.write_bytes(fixture)
    setup("i", package, work)
    exe = installed / "dedge.exe"
    ico = (ROOT / "assets/dedge.ico").read_bytes()
    assert layout.read_bytes() == fixture
    assert (installed / "_internal/assets/dedge.ico").read_bytes() == ico
    for name in ("LICENSE", "INSTALL.txt"):
        assert (installed / name).read_bytes() == (ROOT / name).read_bytes()
    verify_pe(exe, ico)
    cmd = r"""
$ErrorActionPreference = "Stop"
$shell = New-Object -ComObject WScript.Shell
foreach ($location in @("DesktopDirectory", "Programs")) {
    $link = Join-Path ([Environment]::GetFolderPath($location)) 'dedge.lnk'
    if (!(Test-Path -LiteralPath $link)) { throw "Missing shortcut $location" }
    $item = $shell.CreateShortcut($link)
    if ($item.TargetPath -ne $env:DEDGE_TEST_APP) { throw "Incorrect shortcut target" }
    $icon = [Environment]::ExpandEnvironmentVariables(($item.IconLocation -replace ',\s*0$', '').Trim('"'))
    if ((Get-FileHash -LiteralPath $icon).Hash -ne $env:DEDGE_TEST_HASH) { throw "Stale shortcut icon" }
    Write-Host "Verified $location shortcut and its cached icon."
}
$version = (Get-Item -LiteralPath $env:DEDGE_TEST_APP).VersionInfo.ProductVersion
if ($version -ne '0.4.13') { throw "Unexpected installed version $version" }
"""
    subprocess.run(["pwsh", "-NoProfile", "-NonInteractive", "-Command", cmd],
                   env=dict(os.environ, DEDGE_TEST_APP=str(exe), DEDGE_TEST_HASH=hashlib.sha256(ico).hexdigest()),
                   check=True, timeout=45)
    marker = work / "installed-ui.txt"
    subprocess.run([exe, "--ui-self-test", marker], cwd=work, timeout=60, check=True)
    assert "No network/input" in marker.read_text(encoding="utf-8")
    for name in ("DedgeFiles.exe", "DedgeAudio.exe"):
        subprocess.run([installed / "_internal" / name, "--self-test"], cwd=work, timeout=60, check=True)
    assert layout.read_bytes() == fixture
    setup("x", package, work)
    assert not exe.exists() and layout.read_bytes() == fixture
    print("Previous MSI installed, upgrade verified, installed workers passed, uninstall preserved fixture.")


if __name__ == "__main__":
    if (sys.platform != "win32" or os.environ.get("GITHUB_ACTIONS") != "true" or
            os.environ.get("RUNNER_ENVIRONMENT") != "github-hosted" or not __debug__):
        raise SystemExit("Only run inside the disposable Windows packaging workflow")
    candidates = list((ROOT / "dist/windows-package").glob("*.msi"))
    if len(candidates) != 1:
        raise SystemExit("Expected a single candidate")
    with tempfile.TemporaryDirectory(dir=ROOT / "dist", prefix="windows-test-") as scratch:
        test_install(candidates[0], Path(scratch))
