#!/usr/bin/env python3
"""Configure the lab "on-premises" router (strongSwan + FRR + dnsmasq) from the deployed VPN connection.

BEST EFFORT: written for the lab in lab/onprem-simulation.yaml (Ubuntu 22.04). It has not been run against a
live AWS account. For a real customer gateway, download the vendor configuration from the VPC console instead
(see docs/customer-gateway.md).

The build_* functions are pure (text in, text out) and are covered by tests/test_router_config.py.
"""
import argparse
import base64
import sys
import time
import xml.etree.ElementTree as ET

ROUTER_PRIVATE_IP = "192.168.1.10"
HOST_PRIVATE_IP = "192.168.1.20"
ONPREM_CIDR = "192.168.0.0/16"
PRIVATE_ZONE = "aws.example.internal"
ONPREM_DOMAIN = "corp.example.com"
VPC_RESOLVER = "169.254.169.253"
MARKS = {1: 100, 2: 200}


def parse_vpn_config(xml_text):
    """Return a list of tunnel dicts from the VPN's CustomerGatewayConfiguration XML."""
    root = ET.fromstring(xml_text)
    tunnels = []
    for index, node in enumerate(root.iter("ipsec_tunnel"), start=1):
        def text(path, default=None):
            found = node.find(path)
            return found.text.strip() if found is not None and found.text else default

        tunnel = {
            "index": index,
            "mark": MARKS.get(index, 100 * index),
            "cgw_inside": text("customer_gateway/tunnel_inside_address/ip_address"),
            "cgw_prefix": text("customer_gateway/tunnel_inside_address/network_cidr", "30"),
            "aws_inside": text("vpn_gateway/tunnel_inside_address/ip_address"),
            "aws_outside": text("vpn_gateway/tunnel_outside_address/ip_address"),
            "psk": text("ike/pre_shared_key"),
            "local_asn": text("customer_gateway/bgp/asn"),
            "aws_asn": text("vpn_gateway/bgp/asn"),
        }
        missing = [k for k in ("cgw_inside", "aws_inside", "aws_outside", "psk", "local_asn", "aws_asn") if not tunnel[k]]
        if missing:
            raise ValueError(f"tunnel {index}: missing {', '.join(missing)} in VPN configuration")
        tunnels.append(tunnel)
    if not tunnels:
        raise ValueError("no ipsec_tunnel elements found in VPN configuration")
    return tunnels


def build_ipsec_conf(tunnels, private_ip, public_ip):
    lines = [
        "config setup",
        "    uniqueids=no",
        "",
        "conn %default",
        "    keyexchange=ikev2",
        "    ike=aes256-sha256-modp2048!",
        "    esp=aes256-sha256-modp2048!",
        "    ikelifetime=28800s",
        "    lifetime=3600s",
        "    dpddelay=10s",
        "    dpdtimeout=30s",
        "    dpdaction=restart",
        "    authby=secret",
        "    type=tunnel",
        "    auto=start",
        "    leftsubnet=0.0.0.0/0",
        "    rightsubnet=0.0.0.0/0",
        f"    left={private_ip}",
        f"    leftid={public_ip}",
        "",
    ]
    for t in tunnels:
        lines += [
            f"conn aws-tunnel-{t['index']}",
            f"    right={t['aws_outside']}",
            f"    rightid={t['aws_outside']}",
            f"    mark={t['mark']}",
            "",
        ]
    return "\n".join(lines)


def build_ipsec_secrets(tunnels, public_ip):
    return "\n".join(f'{public_ip} {t["aws_outside"]} : PSK "{t["psk"]}"' for t in tunnels) + "\n"


def build_vti_script(tunnels, private_ip):
    lines = ["#!/bin/bash", "# Creates one VTI per tunnel. Safe to run repeatedly.", "set -e"]
    for t in tunnels:
        name = f"vti{t['index']}"
        lines += [
            f"ip link del {name} 2>/dev/null || true",
            f"ip tunnel add {name} local {private_ip} remote {t['aws_outside']} mode vti key {t['mark']}",
            f"ip addr add {t['cgw_inside']}/{t['cgw_prefix']} remote {t['aws_inside']}/{t['cgw_prefix']} dev {name}",
            f"ip link set {name} up mtu 1419",
            f"sysctl -qw net.ipv4.conf.{name}.disable_policy=1",
            f"sysctl -qw net.ipv4.conf.{name}.rp_filter=2",
        ]
    return "\n".join(lines) + "\n"


def build_vti_unit():
    return (
        "[Unit]\nDescription=VTI interfaces for AWS Site-to-Site VPN\nBefore=strongswan-starter.service\n"
        "After=network-online.target\n\n[Service]\nType=oneshot\nRemainAfterExit=yes\n"
        "ExecStart=/usr/local/sbin/vti-up.sh\n\n[Install]\nWantedBy=multi-user.target\n"
    )


def build_frr_conf(tunnels, router_ip=ROUTER_PRIVATE_IP, network=ONPREM_CIDR):
    local_asn = tunnels[0]["local_asn"]
    aws_asn = tunnels[0]["aws_asn"]
    lines = [
        "frr defaults traditional",
        "hostname onprem-router",
        "log syslog informational",
        "service integrated-vtysh-config",
        "!",
        f"ip route {network} Null0",
        "!",
        f"router bgp {local_asn}",
        f" bgp router-id {router_ip}",
        " no bgp ebgp-requires-policy",
    ]
    for t in tunnels:
        peer = t["aws_inside"]
        lines += [
            f" neighbor {peer} remote-as {aws_asn}",
            f" neighbor {peer} timers 10 30",
        ]
    lines += [" !", " address-family ipv4 unicast", f"  network {network}", "  maximum-paths 2"]
    for t in tunnels:
        lines.append(f"  neighbor {t['aws_inside']} soft-reconfiguration inbound")
    lines += [" exit-address-family", "!", ""]
    return "\n".join(lines)


def build_dnsmasq_conf(inbound_ips, listen_ip=ROUTER_PRIVATE_IP, host_ip=HOST_PRIVATE_IP):
    if not inbound_ips:
        raise ValueError("at least one inbound resolver endpoint IP is required")
    lines = [
        f"listen-address={listen_ip}",
        "bind-interfaces",
        "no-resolv",
        f"server={VPC_RESOLVER}",
        f"local=/{ONPREM_DOMAIN}/",
        f"host-record=app.{ONPREM_DOMAIN},{host_ip}",
    ]
    lines += [f"server=/{PRIVATE_ZONE}/{ip}" for ip in inbound_ips]
    return "\n".join(lines) + "\n"


def build_apply_script(files, post_commands):
    """Bash script that writes each (path, content, mode) file from base64 and then runs post_commands."""
    lines = ["set -e"]
    for path, content, mode in files:
        payload = base64.b64encode(content.encode()).decode()
        lines.append(f"mkdir -p $(dirname {path})")
        lines.append(f"echo '{payload}' | base64 -d > {path}")
        lines.append(f"chmod {mode} {path}")
    lines += post_commands
    return "\n".join(lines) + "\n"


def build_all(xml_text, inbound_ips, public_ip, private_ip=ROUTER_PRIVATE_IP):
    tunnels = parse_vpn_config(xml_text)
    files = [
        ("/etc/ipsec.conf", build_ipsec_conf(tunnels, private_ip, public_ip), "644"),
        ("/etc/ipsec.secrets", build_ipsec_secrets(tunnels, public_ip), "600"),
        ("/usr/local/sbin/vti-up.sh", build_vti_script(tunnels, private_ip), "755"),
        ("/etc/systemd/system/vti-tunnels.service", build_vti_unit(), "644"),
        ("/etc/frr/frr.conf", build_frr_conf(tunnels, private_ip), "640"),
        ("/etc/dnsmasq.d/aws.conf", build_dnsmasq_conf(inbound_ips, private_ip), "644"),
    ]
    post = [
        "chown frr:frr /etc/frr/frr.conf || true",
        "systemctl daemon-reload",
        "systemctl enable --now vti-tunnels.service",
        "systemctl restart vti-tunnels.service",
        "(systemctl restart strongswan-starter || systemctl restart strongswan)",
        "systemctl restart frr",
        "systemctl restart dnsmasq",
        "sleep 20",
        "ipsec statusall | head -30 || true",
        "vtysh -c 'show ip bgp summary' || true",
    ]
    return files, post


def stack_outputs(cfn, stack):
    result = cfn.describe_stacks(StackName=stack)["Stacks"][0]
    return {o["OutputKey"]: o["OutputValue"] for o in result.get("Outputs", [])}


def run_on_instance(ssm, instance_id, script, timeout=300):
    sent = ssm.send_command(InstanceIds=[instance_id], DocumentName="AWS-RunShellScript",
                            Parameters={"commands": [script]}, TimeoutSeconds=timeout)
    command_id = sent["Command"]["CommandId"]
    deadline = time.time() + timeout
    while time.time() < deadline:
        time.sleep(5)
        try:
            inv = ssm.get_command_invocation(CommandId=command_id, InstanceId=instance_id)
        except ssm.exceptions.InvocationDoesNotExist:
            continue
        if inv["Status"] in ("Success", "Failed", "Cancelled", "TimedOut"):
            return inv
    raise TimeoutError("SSM command did not finish in time")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--main-stack", default="hybrid-net")
    ap.add_argument("--lab-stack", default="hybrid-onprem-lab")
    ap.add_argument("--region", default=None)
    ap.add_argument("--xml", help="read the VPN configuration XML from this file instead of AWS")
    ap.add_argument("--inbound-ips", help="comma separated inbound endpoint IPs instead of looking them up")
    ap.add_argument("--public-ip", help="router public IP instead of the lab stack output")
    ap.add_argument("--dry-run", action="store_true", help="print the generated files and do not touch the router")
    args = ap.parse_args(argv)

    offline = args.xml and args.inbound_ips and args.public_ip
    if offline:
        xml_text = open(args.xml, encoding="utf-8").read()
        inbound = args.inbound_ips.split(",")
        public_ip, instance_id = args.public_ip, None
    else:
        import boto3
        session = boto3.Session(region_name=args.region)
        cfn, ec2 = session.client("cloudformation"), session.client("ec2")
        main_out = stack_outputs(cfn, args.main_stack)
        lab_out = stack_outputs(cfn, args.lab_stack)
        xml_text = open(args.xml, encoding="utf-8").read() if args.xml else ec2.describe_vpn_connections(
            VpnConnectionIds=[main_out["VpnConnectionId"]])["VpnConnections"][0]["CustomerGatewayConfiguration"]
        if args.inbound_ips:
            inbound = args.inbound_ips.split(",")
        else:
            r53 = session.client("route53resolver")
            found = r53.list_resolver_endpoint_ip_addresses(ResolverEndpointId=main_out["InboundEndpointId"])
            inbound = [a["Ip"] for a in found["IpAddresses"] if a.get("Ip")]
        public_ip = args.public_ip or lab_out["RouterPublicIp"]
        instance_id = lab_out["RouterInstanceId"]

    files, post = build_all(xml_text, inbound, public_ip)
    if args.dry_run:
        for path, content, mode in files:
            shown = content if "secrets" not in path else "(hidden: contains pre-shared keys)\n"
            print(f"===== {path} ({mode}) =====\n{shown}")
        return 0

    import boto3
    ssm = boto3.Session(region_name=args.region).client("ssm")
    inv = run_on_instance(ssm, instance_id, build_apply_script(files, post))
    print(inv.get("StandardOutputContent", ""))
    if inv["Status"] != "Success":
        print(inv.get("StandardErrorContent", ""), file=sys.stderr)
        print(f"SSM command ended with status {inv['Status']}", file=sys.stderr)
        return 1
    print("Router configured. Tunnels usually take 1-2 minutes to establish; check with scripts/test_connectivity.py.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
