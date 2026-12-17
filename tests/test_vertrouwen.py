"""Offline tests for HTTPS with a root Windows has yet to fetch (code/vertrouwen.py).

    python -m unittest discover -s tests
"""

import http.server
import os
import shutil
import ssl
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "code"))

import vertrouwen  # noqa: E402
from rtr_client import RtrClient  # noqa: E402

URL = "https://voorbeeld.nl/x"


def certificaatfout(code=19):
    """The URLError of a chain that ends at a root this machine lacks (19, 20) or of another fault."""
    reden = ssl.SSLCertVerificationError(1, "certificate verify failed")
    reden.verify_code = code
    return urllib.error.URLError(reden)


class EigenContext(unittest.TestCase):
    """Each test gets its own shared context and opener, and Windows has been asked nothing."""

    def setUp(self):
        for naam, waarde in (("_context", None), ("_opener", None), ("_gevraagd", set())):
            p = mock.patch.object(vertrouwen, naam, waarde)
            p.start()
            self.addCleanup(p.stop)


class OpenUrl(EigenContext):

    def test_opnieuw_met_de_roots_opnieuw_gelezen(self):
        gelezen = []

        def openen(verzoek, timeout):
            if not gelezen:
                raise certificaatfout()
            return "antwoord"

        with mock.patch.object(vertrouwen, "laat_windows_controleren", return_value=True), \
                mock.patch.object(vertrouwen.context(), "load_default_certs",
                                  side_effect=lambda: gelezen.append(True)):
            self.assertEqual(vertrouwen.open_url(openen, "verzoek", URL, 5), "antwoord")
        self.assertEqual(gelezen, [True])

    def test_windows_vertrouwt_het_ook_niet(self):
        openen = mock.Mock(side_effect=certificaatfout(20))
        with mock.patch.object(vertrouwen, "laat_windows_controleren", return_value=False), \
                mock.patch.object(vertrouwen.context(), "load_default_certs") as lees, \
                self.assertRaises(urllib.error.URLError):
            vertrouwen.open_url(openen, "verzoek", URL, 5)
        self.assertEqual(openen.call_count, 1)
        lees.assert_not_called()

    def test_andere_fout_niet_aan_windows_gevraagd(self):
        for fout in (certificaatfout(10), urllib.error.URLError(ConnectionRefusedError())):
            with self.subTest(fout=fout), \
                    mock.patch.object(vertrouwen, "laat_windows_controleren") as windows, \
                    self.assertRaises(urllib.error.URLError):
                vertrouwen.open_url(mock.Mock(side_effect=fout), "verzoek", URL, 5)
            windows.assert_not_called()

    def test_oorzaak(self):
        def gevolg(fout, expliciet):
            try:
                try:
                    raise fout
                except urllib.error.URLError as oorzaak:
                    if expliciet:
                        raise RuntimeError("niet opgehaald") from oorzaak
                    raise RuntimeError("niet opgehaald")
            except RuntimeError as uit:
                return uit

        self.assertTrue(vertrouwen.oorzaak_onbekende_root(gevolg(certificaatfout(), True)))
        self.assertTrue(vertrouwen.oorzaak_onbekende_root(gevolg(certificaatfout(20), False)))
        self.assertFalse(vertrouwen.oorzaak_onbekende_root(gevolg(certificaatfout(10), True)))
        self.assertFalse(vertrouwen.oorzaak_onbekende_root(RuntimeError("iets anders")))

    def test_een_gedeelde_opener(self):
        https = [h for h in vertrouwen.opener().handlers if isinstance(h, urllib.request.HTTPSHandler)]
        self.assertEqual([h._context for h in https], [vertrouwen.context()])
        self.assertIs(RtrClient()._opener, vertrouwen.opener())


class Stil(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Length", "2")
        self.end_headers()
        self.wfile.write(b"ok")

    def log_message(self, *_):
        pass


@unittest.skipUnless(shutil.which("openssl"), "openssl is nodig om een proefroot te maken")
class LokaleServer(EigenContext):
    """A real TLS server that sends its root along, a root nobody here trusts yet."""

    @classmethod
    def setUpClass(cls):
        cls.map = tempfile.TemporaryDirectory()
        d = cls.map.name
        with open(os.path.join(d, "root.cnf"), "w") as f:
            f.write("[req]\ndistinguished_name = dn\nx509_extensions = ext\nprompt = no\n"
                    "[dn]\nCN = Proefroot\n"
                    "[ext]\nbasicConstraints = critical,CA:TRUE\n"
                    "keyUsage = critical,keyCertSign,cRLSign\nsubjectKeyIdentifier = hash\n")
        with open(os.path.join(d, "server.ext"), "w") as f:
            f.write("basicConstraints = CA:FALSE\nkeyUsage = critical,digitalSignature,keyEncipherment\n"
                    "extendedKeyUsage = serverAuth\nsubjectAltName = DNS:localhost\n"
                    "subjectKeyIdentifier = hash\nauthorityKeyIdentifier = keyid\n")
        for opdracht in (
                "req -x509 -newkey rsa:2048 -nodes -keyout root.key -out root.pem -days 2 -config root.cnf",
                "req -newkey rsa:2048 -nodes -keyout server.key -out server.csr -subj /CN=localhost",
                "x509 -req -in server.csr -CA root.pem -CAkey root.key -CAcreateserial -out server.pem"
                " -days 2 -extfile server.ext"):
            subprocess.run(["openssl", *opdracht.split()], cwd=d, check=True, capture_output=True)
        with open(os.path.join(d, "keten.pem"), "wb") as keten:
            for naam in ("server.pem", "root.pem"):
                with open(os.path.join(d, naam), "rb") as f:
                    keten.write(f.read())
        cls.root = os.path.join(d, "root.pem")
        tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        tls.load_cert_chain(os.path.join(d, "keten.pem"), os.path.join(d, "server.key"))
        cls.server = http.server.HTTPServer(("localhost", 0), Stil)
        cls.server.socket = tls.wrap_socket(cls.server.socket, server_side=True)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.url = f"https://localhost:{cls.server.server_port}/"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.map.cleanup()

    def test_dezelfde_run_komt_erdoor(self):
        context = vertrouwen.context()
        eerder = urllib.request.build_opener()  # as urlopen's: a context of its own, made before

        def windows(url):  # Windows fetched the root ...
            return True

        def lees_opnieuw():  # ... and the context finds it where Windows put it
            context.load_verify_locations(cafile=self.root)

        with mock.patch.object(vertrouwen, "laat_windows_controleren", side_effect=windows) as gevraagd, \
                mock.patch.object(context, "load_default_certs", side_effect=lees_opnieuw):
            with vertrouwen.open_url(vertrouwen.opener().open, self.url, self.url, 5) as r:
                self.assertEqual(r.read(), b"ok")
            with vertrouwen.open_url(vertrouwen.opener().open, self.url, self.url, 5) as r:
                self.assertEqual(r.read(), b"ok")
            self.assertEqual(gevraagd.call_count, 1)
            with self.assertRaises(urllib.error.URLError) as fout:
                eerder.open(self.url, timeout=5)
            self.assertTrue(vertrouwen.onbekende_root(fout.exception))


if __name__ == "__main__":
    unittest.main()
