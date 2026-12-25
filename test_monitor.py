import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch, Mock

import common
import monitor


class Tests(unittest.TestCase):
    def setUp(self):
        quiet = patch("builtins.print")
        quiet.start()
        self.addCleanup(quiet.stop)
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.lib = Path(temp.name)
        for p in [patch.object(monitor, "LIB", self.lib), patch.object(monitor, "DRY", False),
                  patch.object(common, "DRY", False), patch.dict(os.environ, {"_KEY": "-k dummy"})]:
            p.start()
            self.addCleanup(p.stop)

    @patch("common.time.sleep")
    @patch("common.subprocess.run")
    def test_throttle(self, call, sleep):
        call.side_effect = [Mock(stderr=b"429", returncode=22),
                            Mock(stderr=b"200", returncode=0, stdout=b"ok")]
        self.assertEqual(common.get("https://example.org"), b"ok")
        sleep.assert_called_once()

    @patch("common.subprocess.run")
    def test_bark(self, call):
        cfg = dict(group="group", sound="in", level="active", is_archive=1)
        self.assertEqual(common.devices("-k one --key two"), ["one", "two"])
        call.return_value = Mock(returncode=0, stdout=b'{"code":200}')
        common.notify(cfg, "title", "body")
        payload = json.loads(call.call_args.kwargs["input"])
        self.assertEqual((payload["group"], payload["device_key"]), ("group", "dummy"))
        call.return_value.stdout = b'{"code":400}'
        with self.assertRaises(common.DeliveryError):
            common.notify(cfg, "title", "body")

    def test_invalid_index(self):
        with self.assertRaises(common.Unavailable):
            monitor.parse(b"<?xml version='1.0'?>", "all")

    @patch("monitor.send")
    @patch("monitor.index")
    def test_migration_and_delivery(self, index, send):
        cfg = {"url": "https://m4fn3.github.io/repo/", "filter_architecture": "all",
               "use_name": 0, "bark": {"body": {"up": "Updates"}}}
        index.return_value = {"a": ("A", "1", "all")}
        monitor.check(cfg)
        index.assert_called_with("https://mafu.dev", "all")
        old = next(self.lib.rglob("fec348*.csv"))
        index.return_value = {"a": ("A", "2", "all")}
        send.side_effect = common.DeliveryError
        with self.assertRaises(common.DeliveryError):
            monitor.check(cfg)
        self.assertIn(",1,", old.read_text())
        send.side_effect = None
        monitor.check(cfg)
        self.assertIn("a 1 -> 2", send.call_args.args[2])
        self.assertIn(",2,", old.read_text())

    def test_parse(self):
        data = b"Package: x\nName: X\nVersion: 1\nArchitecture: all\n\n"
        self.assertEqual(monitor.parse(data, "all"), {"x": ("X", "1", "all")})
