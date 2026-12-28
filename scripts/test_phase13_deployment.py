"""Offline contract tests; do not claim real Docker or cloud deployment."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import os

import phase13_env as env
import phase13_stack as stack

ROOT = Path(__file__).resolve().parents[1]


class EnvironmentTests(unittest.TestCase):
    def test_stage_routing(self):
        route = env.routing("stage", "http://localhost:8080")
        self.assertEqual(route["HTTP_PUBLISH"], "127.0.0.1:8080:80")

    def test_production_routing(self):
        route = env.routing("production", "https://demo.example.org")
        self.assertEqual(route["HTTPS_PUBLISH"], "443:443")

    def test_proxy_address_outside_dynamic_range(self):
        from ipaddress import ip_address, ip_network

        for mode, origin in (
            ("stage", "http://localhost:8080"),
            ("production", "https://demo.example.org"),
        ):
            with self.subTest(mode=mode):
                route = env.routing(mode, origin)
                subnet = ip_network(route["EDGE_SUBNET"])
                pool = ip_network(route["EDGE_DYNAMIC_RANGE"])
                proxy = ip_address(route["PROXY_IP"])
                self.assertTrue(pool.subnet_of(subnet))
                self.assertIn(proxy, subnet)
                self.assertNotIn(proxy, pool)

    def test_reject_tampered_dynamic_range(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "env"
            values = env.initialize(path, "stage", "http://localhost:8080", "rc1")
            values["EDGE_DYNAMIC_RANGE"] = values["EDGE_SUBNET"]
            with self.assertRaises(ValueError):
                env.validate(values)

    def test_reject_bad_origin(self):
        for origin in ("http://demo.example.org", "https://127.0.0.1", "https://demo.example.org:8443",
                       "https://demo.example.org/", "https://user@demo.example.org", "https://demo.example.org?a=1",
                       "https://localhost", "https://demo.example.org#fragment"):
            with self.subTest(origin=origin), self.assertRaises(ValueError):
                env.routing("production", origin)

    def test_stage_no_public_binding(self):
        with self.assertRaises(ValueError):
            env.routing("stage", "http://0.0.0.0:8080")

    def test_private_roundtrip(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "env"
            values = env.initialize(path, "stage", "http://localhost:8080", "stage-rc1")
            self.assertEqual(env.read_env(path), values)
            self.assertEqual(values["LLM_PROVIDER"], "disabled")
            self.assertEqual(len(set(values[key] for key in env.SECRET_KEYS)), len(env.SECRET_KEYS))
            with self.assertRaises(FileExistsError):
                env.initialize(path, "stage", "http://localhost:8080", "stage-rc2")

    def test_reject_repo_secret(self):
        with self.assertRaises(ValueError):
            env.private_path(ROOT / ".env.production")

    def test_cloud_explicit(self):
        with tempfile.TemporaryDirectory() as directory:
            values = env.initialize(Path(directory) / "env", "production",
                                    "https://demo.example.org", "rc1", "gsk_" + "a" * 32)
            self.assertEqual(values["LLM_ALLOW_CLOUD"], "true")
            values["LLM_ALLOW_CLOUD"] = "false"
            with self.assertRaises(ValueError):
                env.validate(values)

    def test_reject_secrets_reused(self):
        with tempfile.TemporaryDirectory() as directory:
            values = env.initialize(Path(directory) / "env", "stage", "http://localhost:8080", "rc1")
            values["REDIS_PASSWORD"] = values["POSTGRES_PASSWORD"]
            with self.assertRaises(ValueError):
                env.validate(values)

    def test_reject_tampered_port(self):
        with tempfile.TemporaryDirectory() as directory:
            values = env.initialize(Path(directory) / "env", "stage", "http://localhost:8080", "rc1")
            values["HTTP_PUBLISH"] = "8080:80"
            with self.assertRaises(ValueError):
                env.validate(values)

    def test_env_collision(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "env"
            env.initialize(path, "stage", "http://localhost:8080", "rc1")
            with patch.dict(os.environ, {"POSTGRES_PASSWORD": "unexpected"}):
                with self.assertRaises(ValueError):
                    stack.compose_command(path)

    def test_separate_project(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "env"
            env.initialize(path, "stage", "http://localhost:8080", "rc1")
            with patch.dict(os.environ, {}, clear=True):
                command, _ = stack.compose_command(path)
                self.assertEqual(command[-2:], ["-p", "worksphere-stage"])

    def test_no_shell_injection(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "env"
            env.initialize(path, "stage", "http://localhost:8080", "rc1")
            with path.open("a") as stream:
                stream.write("UNKNOWN=\x24{EXPAND}\n")
            with self.assertRaises(ValueError):
                env.read_env(path)


if __name__ == "__main__":
    unittest.main(verbosity=2)
