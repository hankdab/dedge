"""Build an isolated x64 Windows candidate. No install, upgrades or network sessions."""
import os
from pathlib import Path
import platform
import shutil
import struct
import subprocess
import sys
import tempfile


PROGRAMS={
    "DedgeAudio":("WindowsAudio.cpp",["-lole32","-luuid","-lksuser"]),
    "DedgeFiles":("WindowsFiles.cpp",["-lole32","-loleaut32","-lgdiplus","-lshell32",
                                     "-lgdi32","-luuid","-luser32"]),
}


def verify_x64(path):
    with path.open("rb") as exe:
        header=exe.read(64)
        if len(header)!=64 or header[:2]!=b"MZ":
            raise ValueError("Invalid PE header")
        exe.seek(struct.unpack_from("<I",header,60)[0])
        if exe.read(6)!=b"PE\0\0\x64\x86":
            raise ValueError("Expected AMD64 target")


def build_helpers(directory,compiler,env=None):
    source=Path(__file__).resolve().parent
    helpers=[]
    for name,(file,links) in PROGRAMS.items():
        dest=directory/(name+".exe")
        if dest.exists() or dest.is_symlink():
            raise FileExistsError(dest)
        subprocess.run([compiler,"-std=c++17","-O2","-static","-municode","-Wall","-Wextra","-Werror",
                        str(source/file),*links,"-o",str(dest)],env=env,check=True,timeout=120)
        verify_x64(dest)
        helpers.append(dest)
    return helpers


def main():
    if (sys.platform!="win32" or platform.machine().lower() not in ("amd64","x86_64")
            or struct.calcsize("P")!=8 or sys.version_info<(3,11)):
        raise SystemExit("Use 64-bit Python 3.11+ on x64 Windows for this build")
    compiler=shutil.which("g++")
    if not compiler:
        raise SystemExit("A local MinGW-w64 g++ toolchain is required")
    source=Path(__file__).resolve().parent
    dist=source.parent/"dist"
    dist.mkdir(exist_ok=True)
    work=Path(tempfile.mkdtemp(dir=dist,prefix="dedge-win-candidate-"))
    environment=dict(os.environ,TMP=str(work),TEMP=str(work),TMPDIR=str(work),PYTHONDONTWRITEBYTECODE="1",
                     PYINSTALLER_CONFIG_DIR=str(work/"cache"))
    def run(*args,isolated=False):
        env=dict(environment,LOCALAPPDATA=str(work/"fixture")) if isolated else environment
        subprocess.run(args,cwd=source,env=env,check=True,timeout=240)
    def check_ui(args,label):
        marker=work/(label+".txt")
        run(*args,"--ui-self-test",str(marker),isolated=True)
        if not marker.is_file() or "No network/input" not in marker.read_text(encoding="utf-8"):
            raise RuntimeError("Missing offline UI verification")
    check_ui([sys.executable,"-B","windows_gui.py"],"source-ui")
    helpers=build_helpers(work,compiler,environment)
    bundled=[]
    for program in helpers:
        run(str(program),"--self-test",isolated=True)
        bundled.extend(["--add-binary",f"{program}{os.pathsep}."])
    from windows_art import write_icon
    icon=work/"dedge.ico"
    write_icon(icon)
    app="dedge"
    run(sys.executable,"-B","-m","PyInstaller","--onedir","--windowed","--name",app,"--icon",str(icon),
        "--version-file",str(source/"windows_version.txt"),"--add-data",f"{icon}{os.pathsep}assets",
        "--distpath",str(work/"out"),"--workpath",str(work/"obj"),"--specpath",str(work),
        "--noupx",*bundled,str(source/"windows_gui.py"))
    folder=work/"out"/app
    executable=folder/(app+".exe")
    verify_x64(executable)
    for program in helpers:
        matches=[folder/"_internal"/program.name,folder/program.name]
        match=next((p for p in matches if p.is_file()),None)
        if not match or match.read_bytes()!=program.read_bytes():
            raise RuntimeError("Bundled helper does not match the verified build")
        run(str(match),"--self-test",isolated=True)
    if (folder/"_internal"/"assets"/"dedge.ico").read_bytes()!=icon.read_bytes():
        raise RuntimeError("Packaged window icon differs from executable icon")
    check_ui([str(executable)],"packaged-ui")
    shutil.copyfile(source.parent/"INSTALL.txt",folder/"INSTALL.txt")
    shutil.copyfile(source.parent/"LICENSE",folder/"LICENSE")
    print(f"Offline candidate available in {folder}. No deployment performed.")
    return folder


if __name__=="__main__":
    main()
