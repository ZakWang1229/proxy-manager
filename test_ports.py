import unittest
from pathlib import Path
from unittest.mock import patch

from proxy_manager_app.convert import build
from proxy_manager_app import proxy_manager as pm


class ProbeTests(unittest.TestCase):
    @patch.object(pm.http.client, "HTTPSConnection")
    def test_latency(self, connection):
        conn = connection.return_value
        conn.getresponse.return_value.status = 204
        with patch.object(pm, "perf_counter", side_effect=[1, 1.125]):
            self.assertEqual(pm.probe(7899), (True, "125 ms  HTTP 204"))
        connection.assert_called_once_with("127.0.0.1", 7899, timeout=6)
        conn.set_tunnel.assert_called_once_with("www.google.com", 443)
        conn.close.assert_called_once()

    @patch.object(pm.http.client, "HTTPSConnection")
    def test_failures(self, connection):
        conn = connection.return_value
        conn.getresponse.return_value.status = 403
        self.assertFalse(pm.probe(7898)[0])
        conn.request.side_effect = TimeoutError()
        ok, message = pm.probe(7898)
        self.assertFalse(ok)
        self.assertIn("timeout", message)


class PortTests(unittest.TestCase):
    def config(self, nodes):
        ports = {7897: dict(name="auto", provider="p", auto=True),
                 7898: dict(name="manual", provider="p")}
        with patch("proxy_manager_app.convert.fetch", return_value=nodes) as fetch:
            cfg = build(ports, {"p": {}}, Path.cwd(), "test", {"manual": "two"})
            fetch.assert_called_once()
            return cfg

    def test_ports_only(self):
        cfg = self.config([dict(name=n, type="trojan", server="example.org",
                                port=443, password="test") for n in ("one", "two")])
        self.assertEqual([i["listen"] for i in cfg["inbounds"]], ["127.0.0.1"] * 2)
        self.assertEqual(cfg["route"]["rules"], [
            dict(inbound=[str(p)], action="route", outbound=g)
            for p, g in ((7897, "auto"), (7898, "manual"))])
        auto, manual, *_ = cfg["outbounds"]
        self.assertEqual(auto["type"], "urltest")
        self.assertEqual(manual["default"], "two")

    def test_empty_subscription(self):
        with self.assertRaisesRegex(ValueError, "No nodes"):
            self.config([dict(name="请充值")])

class ServiceTests(unittest.TestCase):
    def test_rollback(self):
        import tempfile
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "config.json"
            path.write_bytes(b'{"old":true}')
            with patch.object(pm, "CONFIG", path), patch.object(pm, "SECRETS", Path(folder)), \
                    patch.object(pm, "service_state", return_value="RUNNING"), \
                    patch.object(pm, "control", side_effect=[RuntimeError(), None]) as control:
                with self.assertRaisesRegex(RuntimeError, "restored"):
                    pm.apply_config(b'{"new":true}')
                self.assertEqual(path.read_bytes(), b'{"old":true}')
                self.assertEqual(control.call_count, 2)

    def test_restart(self):
        original = pm.control
        with patch.object(pm, "control") as action:
            action.side_effect = [None, None]
            original("restart")
            self.assertEqual([c.args for c in action.call_args_list], [("stop",), ("start",)])
