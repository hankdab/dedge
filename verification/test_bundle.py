"""Exercise isolated app resources and the offline Windows builder with fixtures only."""
import ast
import os
from pathlib import Path
import plistlib
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
SOURCE=ROOT/"source"
sys.path.insert(0,str(SOURCE))
import build_windows
from build_mac_runtime import verify_package
from check_mac_runtime import verify_application


class BundleInputs(unittest.TestCase):
    def setUp(self):
        folder=ROOT/"dist"
        folder.mkdir(exist_ok=True)
        fixture=tempfile.TemporaryDirectory(dir=folder,prefix="resources-")
        self.addCleanup(fixture.cleanup)
        self.work=Path(fixture.name)
        manifest=(SOURCE/"build_mac.sh").read_text(encoding="utf-8")
        copied=re.findall(r'^\s*cp (bridge\.py .+?) "\$app/Contents/Resources/"',manifest,re.M)
        self.assertEqual(len(copied),1)
        self.modules=copied[0].split()

    def isolated(self,folder):
        for main in ("mac_transport","mac_media"):
            script=folder/(main+".py")
            # Match the app's isolated interpreter and run module-level imports only.
            subprocess.run([sys.executable,"-I","-S","-B","-c",
                            "import runpy,sys;runpy.run_path(sys.argv[1],run_name='resource_check')",
                            str(script)],cwd=self.work,check=True,timeout=10)

    def test_mac_resources_and_isolated_imports(self):
        self.assertTrue({"mac_transport.py","mac_media.py","session_io.py","session.py",
                         "role_lease.py","share_streams.py","file_bridge.py"}.issubset(self.modules))
        folder=self.work/"sealed"
        folder.mkdir()
        for name in self.modules:
            self.assertRegex(name,r"^[a-z_]+\.py$")
            self.assertFalse(name.startswith(("windows","test_")))
            self.assertFalse((SOURCE/name).is_symlink())
            for node in ast.walk(ast.parse((SOURCE/name).read_text(encoding="utf-8"))):
                if isinstance(node,ast.ImportFrom):
                    imports=[node.module]
                elif isinstance(node,ast.Import):
                    imports=[alias.name for alias in node.names]
                else:
                    continue
                for module in imports:
                    if module=="windows_sink": # lazy, Windows server only
                        continue
                    local=str(module)+".py"
                    if (SOURCE/local).is_file():
                        self.assertIn(local,self.modules)
            shutil.copyfile(SOURCE/name,folder/name)
        self.isolated(folder)

    @unittest.skipUnless(os.environ.get("DEDGE_CHECK_BUNDLE"),"requires isolated Mac bundle check")
    def test_signed_offline_bundle_contents(self):
        app=Path(os.environ["DEDGE_CHECK_BUNDLE"])
        self.assertEqual(app.name,"dedge-bundle-check.app")
        self.assertTrue(app.resolve().is_relative_to((ROOT/"dist").resolve()))
        contents=app/"Contents"
        info=plistlib.loads((contents/"Info.plist").read_bytes())
        self.assertEqual(info["CFBundleIdentifier"],"local.dedge.bundlecheck")
        self.assertEqual(info["LSMinimumSystemVersion"],"13.0")
        self.assertNotIn("NSMicrophoneUsageDescription",info)
        self.assertIn("NSAudioCaptureUsageDescription",info)
        self.assertEqual([p.name for p in (contents/"MacOS").iterdir()],[info["CFBundleExecutable"]])
        resources=contents/"Resources"
        expected=set(self.modules)|{
            "LICENSE","dedge.icns","python314.zip","Runtime-Licenses.txt",
            "mac_runtime_check.py","embedded_session.py"}
        xcode=subprocess.run(["/usr/bin/xcodebuild","-version"],capture_output=True,text=True)
        version=re.match(r"Xcode (\d+)",xcode.stdout)
        if version and int(version.group(1))>=26:
            self.assertEqual(info["CFBundleIconName"],"Dedge")
            self.assertGreater((resources/"Assets.car").stat().st_size,1024)
            expected.add("Assets.car")
        else:
            self.assertNotIn("CFBundleIconName",info)
        self.assertEqual({p.name for p in resources.iterdir()},expected)
        self.assertEqual(info["CFBundleIconFile"],"dedge.icns")
        icon=(resources/info["CFBundleIconFile"]).read_bytes()
        self.assertEqual(icon,(ROOT/"assets/dedge.icns").read_bytes())
        self.assertGreater(len(icon),1024)
        self.assertEqual(icon[:4],b"icns")
        self.assertEqual(int.from_bytes(icon[4:8],"big"),len(icon))
        self.assertEqual(info["CFBundleShortVersionString"],"0.4.12")
        self.assertEqual(info["CFBundleVersion"],"52")
        self.assertFalse(any(p.is_symlink() for p in contents.rglob("*")))
        for name in self.modules:
            self.assertEqual((resources/name).read_bytes(),(SOURCE/name).read_bytes())
        self.assertEqual((resources/"LICENSE").read_bytes(),(ROOT/"LICENSE").read_bytes())
        for item in ("mac_runtime_check.py","embedded_session.py"):
            source=SOURCE if item.startswith("mac_") else ROOT/"verification"
            self.assertEqual((resources/item).read_bytes(),(source/item).read_bytes())
        subprocess.run(["/usr/bin/codesign","--verify","--deep","--strict","--all-architectures",
                        str(app)],check=True,timeout=30)

    def test_mac_rejects_unexpected_python_package(self):
        package=self.work/"unexpected.pkg"
        package.write_bytes(b"invalid")
        with self.assertRaisesRegex(SystemExit, "SHA-256"):
            verify_package(package)

    @unittest.skipUnless(os.environ.get("DEDGE_CHECK_BUNDLE"),"requires isolated Mac bundle check")
    def test_mac_isolated_runtime_after_relocation(self):
        verify_application(Path(os.environ["DEDGE_CHECK_BUNDLE"]), self.work)

    def test_windows_build_helpers_and_machine_validation(self):
        def fake_link(args,**kwargs):
            self.assertTrue(kwargs["check"])
            self.assertIn("-Werror",args)
            self.assertIn("-static",args)
            target=Path(args[-1])
            self.assertEqual(target.parent,self.work)
            target.write_bytes(b"MZ"+bytes(58)+struct.pack("<I",64)+b"PE\0\0\x64\x86")
        with patch.object(build_windows.subprocess,"run",side_effect=fake_link) as run:
            binaries=build_windows.build_helpers(self.work,"local-compiler")
            self.assertEqual(run.call_count,2)
            self.assertEqual({p.name for p in binaries},{"DedgeAudio.exe","DedgeFiles.exe"})
            for program in binaries:
                self.assertIn(program.name,(SOURCE/"windows_media.py").read_text(encoding="utf-8"))
            with self.assertRaises(FileExistsError):
                build_windows.build_helpers(self.work,"local-compiler")
            self.assertEqual(run.call_count,2)
            for raw in (b"",b"not a binary",b"MZ"+bytes(58)+struct.pack("<I",64)+b"PE\0\0\x4c\x01"):
                binaries[0].write_bytes(raw)
                with self.assertRaises(ValueError):
                    build_windows.verify_x64(binaries[0])
