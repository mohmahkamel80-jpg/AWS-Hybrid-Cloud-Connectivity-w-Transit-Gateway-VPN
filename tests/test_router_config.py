"""Tests for the pure config builders in scripts/configure_onprem_router.py and the logic of test_connectivity.py."""
import base64
import os
import re
import subprocess
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))

import configure_onprem_router as cfg  # noqa: E402
import test_connectivity as conn  # noqa: E402

SAMPLE_XML = """<?xml version="1.0" encoding="UTF-8"?>
<vpn_connection id="vpn-0123456789abcdef0">
  <ipsec_tunnel>
    <customer_gateway>
      <tunnel_outside_address><ip_address>203.0.113.12</ip_address></tunnel_outside_address>
      <tunnel_inside_address><ip_address>169.254.10.2</ip_address><network_mask>255.255.255.252</network_mask><network_cidr>30</network_cidr></tunnel_inside_address>
      <bgp><asn>65000</asn><hold_time>30</hold_time></bgp>
    </customer_gateway>
    <vpn_gateway>
      <tunnel_outside_address><ip_address>198.51.100.1</ip_address></tunnel_outside_address>
      <tunnel_inside_address><ip_address>169.254.10.1</ip_address><network_mask>255.255.255.252</network_mask><network_cidr>30</network_cidr></tunnel_inside_address>
      <bgp><asn>64512</asn><hold_time>30</hold_time></bgp>
    </vpn_gateway>
    <ike><pre_shared_key>Key.One.12345</pre_shared_key></ike>
  </ipsec_tunnel>
  <ipsec_tunnel>
    <customer_gateway>
      <tunnel_outside_address><ip_address>203.0.113.12</ip_address></tunnel_outside_address>
      <tunnel_inside_address><ip_address>169.254.11.2</ip_address><network_mask>255.255.255.252</network_mask><network_cidr>30</network_cidr></tunnel_inside_address>
      <bgp><asn>65000</asn><hold_time>30</hold_time></bgp>
    </customer_gateway>
    <vpn_gateway>
      <tunnel_outside_address><ip_address>198.51.100.2</ip_address></tunnel_outside_address>
      <tunnel_inside_address><ip_address>169.254.11.1</ip_address><network_mask>255.255.255.252</network_mask><network_cidr>30</network_cidr></tunnel_inside_address>
      <bgp><asn>64512</asn><hold_time>30</hold_time></bgp>
    </vpn_gateway>
    <ike><pre_shared_key>Key.Two.67890</pre_shared_key></ike>
  </ipsec_tunnel>
</vpn_connection>
"""
PUBLIC, PRIVATE = "203.0.113.12", "192.168.1.10"


class ParseTests(unittest.TestCase):
    def test_parses_two_tunnels(self):
        tunnels = cfg.parse_vpn_config(SAMPLE_XML)
        self.assertEqual([t["index"] for t in tunnels], [1, 2])
        self.assertEqual(tunnels[0]["aws_outside"], "198.51.100.1")
        self.assertEqual(tunnels[1]["cgw_inside"], "169.254.11.2")
        self.assertEqual(tunnels[0]["psk"], "Key.One.12345")
        self.assertEqual((tunnels[0]["local_asn"], tunnels[0]["aws_asn"]), ("65000", "64512"))
        self.assertEqual([t["mark"] for t in tunnels], [100, 200])

    def test_rejects_empty_or_incomplete_config(self):
        with self.assertRaises(ValueError):
            cfg.parse_vpn_config("<vpn_connection/>")
        with self.assertRaises(ValueError):
            cfg.parse_vpn_config("<vpn_connection><ipsec_tunnel/></vpn_connection>")


class BuilderTests(unittest.TestCase):
    def setUp(self):
        self.tunnels = cfg.parse_vpn_config(SAMPLE_XML)

    def test_ipsec_conf(self):
        text = cfg.build_ipsec_conf(self.tunnels, PRIVATE, PUBLIC)
        self.assertIn("keyexchange=ikev2", text)
        self.assertIn("ike=aes256-sha256-modp2048!", text)
        self.assertIn(f"left={PRIVATE}", text)
        self.assertIn(f"leftid={PUBLIC}", text)
        self.assertIn("conn aws-tunnel-1", text)
        self.assertIn("right=198.51.100.2", text)
        self.assertIn("mark=100", text)
        self.assertIn("mark=200", text)

    def test_ipsec_secrets(self):
        text = cfg.build_ipsec_secrets(self.tunnels, PUBLIC)
        self.assertIn(f'{PUBLIC} 198.51.100.1 : PSK "Key.One.12345"', text)
        self.assertEqual(len(text.strip().splitlines()), 2)

    def test_vti_script_is_valid_bash_and_idempotent(self):
        text = cfg.build_vti_script(self.tunnels, PRIVATE)
        self.assertIn("ip link del vti1", text)
        self.assertIn(f"ip tunnel add vti1 local {PRIVATE} remote 198.51.100.1 mode vti key 100", text)
        self.assertIn("ip addr add 169.254.10.2/30 remote 169.254.10.1/30 dev vti1", text)
        self.assertIn("mtu 1419", text)
        result = subprocess.run(["bash", "-n"], input=text, text=True, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_frr_conf(self):
        text = cfg.build_frr_conf(self.tunnels)
        self.assertIn("router bgp 65000", text)
        self.assertIn("neighbor 169.254.10.1 remote-as 64512", text)
        self.assertIn("neighbor 169.254.11.1 remote-as 64512", text)
        self.assertIn("network 192.168.0.0/16", text)
        self.assertIn("ip route 192.168.0.0/16 Null0", text)
        self.assertIn("no bgp ebgp-requires-policy", text)
        self.assertIn("maximum-paths 2", text)

    def test_dnsmasq_conf(self):
        text = cfg.build_dnsmasq_conf(["10.0.1.11", "10.0.2.12"])
        self.assertIn("server=/aws.example.internal/10.0.1.11", text)
        self.assertIn("server=/aws.example.internal/10.0.2.12", text)
        self.assertIn("host-record=app.corp.example.com,192.168.1.20", text)
        self.assertIn("listen-address=192.168.1.10", text)
        self.assertIn("server=169.254.169.253", text)
        with self.assertRaises(ValueError):
            cfg.build_dnsmasq_conf([])

    def test_apply_script_round_trips_files(self):
        files, post = cfg.build_all(SAMPLE_XML, ["10.0.1.11"], PUBLIC)
        script = cfg.build_apply_script(files, post)
        result = subprocess.run(["bash", "-n"], input=script, text=True, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        payloads = re.findall(r"echo '([A-Za-z0-9+/=]+)' \| base64 -d > (\S+)", script)
        self.assertEqual(len(payloads), len(files))
        decoded = {path: base64.b64decode(blob).decode() for blob, path in payloads}
        for path, content, _mode in files:
            self.assertEqual(decoded[path], content)
        self.assertNotIn("Key.One.12345", script, "pre-shared keys must only appear base64 encoded")
        self.assertLess(len(script), 90000, "SSM command size limit is 100 KB")

    def test_secrets_file_is_private(self):
        files, _ = cfg.build_all(SAMPLE_XML, ["10.0.1.11"], PUBLIC)
        modes = {path: mode for path, _c, mode in files}
        self.assertEqual(modes["/etc/ipsec.secrets"], "600")

    def test_dry_run_offline_hides_secrets(self):
        import contextlib
        import io
        import tempfile
        with tempfile.NamedTemporaryFile("w", suffix=".xml", delete=False) as handle:
            handle.write(SAMPLE_XML)
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            code = cfg.main(["--xml", handle.name, "--inbound-ips", "10.0.1.11", "--public-ip", PUBLIC, "--dry-run"])
        os.unlink(handle.name)
        self.assertEqual(code, 0)
        self.assertIn("router bgp 65000", buffer.getvalue())
        self.assertNotIn("Key.One.12345", buffer.getvalue().replace("ipsec.secrets", ""))


class ConnectivityLogicTests(unittest.TestCase):
    def test_expected_matrix(self):
        for a in conn.SPOKES:
            for b in conn.SPOKES:
                self.assertEqual(conn.expected(a, b), a == b, (a, b))
            for hub in ("shared", "onprem"):
                self.assertTrue(conn.expected(a, hub))
                self.assertTrue(conn.expected(hub, a))
        self.assertTrue(conn.expected("shared", "onprem"))
        self.assertTrue(conn.expected("onprem", "shared"))

    def test_ping_script_and_parser(self):
        script = conn.build_ping_script({"dev": "10.10.1.5", "onprem": "192.168.1.20"})
        self.assertIn("ping -c 2 -W 2 10.10.1.5", script)
        self.assertEqual(subprocess.run(["bash", "-n"], input=script, text=True).returncode, 0)
        self.assertEqual(conn.parse_ping_output("dev OK\nonprem FAIL\nnoise here\n"), {"dev": True, "onprem": False})

    def test_compare_reports_only_mismatches(self):
        observed = {"staging": True, "shared": True, "onprem": True}
        self.assertEqual(conn.compare("dev", observed), [("staging", False, True)])
        self.assertEqual(conn.compare("dev", {"staging": False, "shared": True}), [])

    def test_dns_parser(self):
        text = "check.aws.example.internal 10.0.1.250\napp.corp.example.com \n"
        self.assertEqual(conn.parse_dns_output(text),
                         {"check.aws.example.internal": "10.0.1.250", "app.corp.example.com": ""})
        self.assertEqual(subprocess.run(["bash", "-n"], input=conn.build_dns_script(["a.b"]), text=True).returncode, 0)


if __name__ == "__main__":
    unittest.main()
