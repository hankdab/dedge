"""All certificates disappear with the temporary directory; bind loopback only."""
from contextlib import closing
from pathlib import Path
import os
import shutil
import socket
import ssl
import subprocess
import tempfile
import unittest
from threading import Thread
from bridge import tls_context, verify_peer

OPENSSL=os.environ.get("OFFICEBRIDGE_TEST_OPENSSL") or shutil.which("openssl")

@unittest.skipUnless(OPENSSL, "Set OFFICEBRIDGE_TEST_OPENSSL for ephemeral TLS tests")
class LoopbackFixture(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(prefix="offbridge-loopback-")
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        self.s=self.cert("loopback-server","serverAuth")
        self.c=self.cert("paired-client","clientAuth")
        self.other=self.cert("unpaired-client","clientAuth")
    def cert(self, name, usage):
        p=self.root/(name+".crt");k=self.root/(name+".key")
        subprocess.run([OPENSSL,"req","-x509","-nodes","-newkey","ec","-pkeyopt","ec_paramgen_curve:P-256",
                        "-subj","/CN="+name,"-addext","subjectAltName=IP:127.0.0.1",
                        "-addext","extendedKeyUsage="+usage,"-days","1","-keyout",str(k),"-out",str(p)],
                       check=True,capture_output=True)
        return str(p),str(k)


class TwoWayTLS(LoopbackFixture):
    def exchange(self, client, hostname="127.0.0.1", exact=None):
        result=[]
        sc=tls_context(True,self.c[0],*self.s)
        cc=tls_context(False,self.s[0],*client)
        with socket.socket() as a:
            a.bind(("127.0.0.1",0));a.listen(1);a.settimeout(2)
            def server():
                try:
                    s,_=a.accept()
                    with s:
                        s.settimeout(2)
                        with sc.wrap_socket(s,server_side=True) as ss:
                            verify_peer(ss,exact or self.c[0])
                            result.append(ss.version())
                            self.assertEqual(ss.recv(2),b"OK")
                            ss.sendall(b"OK")
                except (OSError,AssertionError) as ex:result.append(type(ex))
            thread=Thread(target=server);thread.start()
            received=None
            try:
                with socket.create_connection(a.getsockname(),timeout=2) as c:
                    with cc.wrap_socket(c,server_hostname=hostname) as cs:
                        verify_peer(cs,self.s[0])
                        cs.sendall(b"OK")
                        received=cs.recv(2)
            except OSError:pass
            finally:thread.join(3)
        self.assertFalse(thread.is_alive())
        return received,result
    def test_both_pins_accepted(self):
        self.assertEqual(self.exchange(self.c),(b"OK",["TLSv1.3"]))
    def test_unpaired_client_denied(self):
        data, result=self.exchange(self.other)
        self.assertNotEqual(data,b"OK")
        self.assertTrue(result and issubclass(result[0],ssl.SSLError))
    def test_wrong_server_hostname_denied(self):
        data, result=self.exchange(self.c,"127.0.0.2")
        self.assertNotEqual(data,b"OK")
        self.assertTrue(result and issubclass(result[0],ssl.SSLError))
    def test_wrong_exact_pin_denied_even_when_verified(self):
        data, result=self.exchange(self.c,exact=self.other[0])
        self.assertNotEqual(data,b"OK")
        self.assertTrue(result and issubclass(result[0],ssl.SSLError))
