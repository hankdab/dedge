"""Headless integrity probe for the shipped workers. No credentials, devices or sockets."""
from pathlib import Path
import sys

resources = Path(__file__).resolve().parent
contents = resources.parent
assert sys.version_info[:3] == (3, 14, 11)
assert sys.flags.isolated and sys.flags.safe_path and sys.flags.no_site
assert sys.flags.no_user_site and sys.dont_write_bytecode and sys.flags.utf8_mode
assert "site" not in sys.modules and "sitecustomize" not in sys.modules
assert Path(sys.executable).resolve() == contents / "Helpers" / "dedge-runtime"
assert list(map(Path, sys.path)) == [resources / "python314.zip", contents / "Frameworks"]
sys.path.insert(0, str(resources))

import mac_transport
import mac_media
import ssl
import _ssl
import _hashlib
import unicodedata
import zlib
import json
import fcntl
from session import Options

assert ssl.HAS_TLSv1_3 and ssl.OPENSSL_VERSION.startswith("OpenSSL 3.")
assert Path(ssl.__file__).parent == resources / "python314.zip"
assert all(Path(m.__file__).parent == contents / "Frameworks"
           for m in (_ssl, _hashlib, unicodedata, zlib, fcntl))
assert all(Path(p).resolve().is_relative_to(contents) for p in sys.path)
for module in list(sys.modules.values()):
    path = getattr(module, "__file__", None)
    if path:
        assert Path(path).resolve().is_relative_to(contents), module.__name__
for source in ("windows", "mac"):
    assert Options.parse([source, "dual", True, "mac", True]).source == source
assert json.loads(mac_transport.packet(["back", 6000])) == ["back", 6000]
assert mac_media.file_source and mac_media.sync_clipboard and mac_media.send_audio
print(f"dedge runtime OK · CPython {sys.version.split()[0]} · {ssl.OPENSSL_VERSION} · TLS 1.3")
