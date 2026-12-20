#!/usr/bin/env python3
"""Check the reachability matrix and the split-horizon DNS of a deployed stack.

Needs the main stack deployed with DeployTestInstances=true. The on-premises row/column is included when the
lab stack (lab/onprem-simulation.yaml) exists and its router has been configured.

Expected behaviour (this is the whole point of the two Transit Gateway route tables):
  * Dev, Staging and Prod cannot reach each other.
  * Dev, Staging and Prod can reach the Shared VPC and on-premises.
  * The Shared VPC and on-premises can reach everything.

Pings are sent from the instances through SSM Run Command, so no inbound access or keys are needed.
"""
import argparse
import sys
import time

SPOKES = ("dev", "staging", "prod")
ALL = ("shared", "dev", "staging", "prod", "onprem")
ZONE = "aws.example.internal"
ONPREM_DOMAIN = "corp.example.com"


def expected(src, dst):
    """True when src should be able to reach dst."""
    if src == dst:
        return True
    return not (src in SPOKES and dst in SPOKES)


def build_ping_script(targets):
    """targets: {name: ip}. Prints 'name OK' or 'name FAIL' per target."""
    lines = []
    for name, ip in targets.items():
        lines.append(f"if ping -c 2 -W 2 {ip} >/dev/null 2>&1; then echo '{name} OK'; else echo '{name} FAIL'; fi")
    return "\n".join(lines)


def parse_ping_output(text):
    result = {}
    for line in text.splitlines():
        parts = line.split()
        if len(parts) == 2 and parts[1] in ("OK", "FAIL"):
            result[parts[0]] = parts[1] == "OK"
    return result


def compare(src, observed):
    """Return a list of (dst, expected, got) for every mismatch."""
    return [(dst, expected(src, dst), got) for dst, got in observed.items() if expected(src, dst) != got]


def build_dns_script(checks):
    """checks: list of hostnames. Prints 'host IP' or 'host NONE'."""
    return "\n".join(f"echo \"{h} $(getent hosts {h} | awk '{{print $1}}' | head -1 || true)\"" for h in checks)


def parse_dns_output(text):
    result = {}
    for line in text.splitlines():
        parts = line.split()
        if parts:
            result[parts[0]] = parts[1] if len(parts) > 1 else ""
    return result


def run(ssm, instance_id, script, timeout=120):
    sent = ssm.send_command(InstanceIds=[instance_id], DocumentName="AWS-RunShellScript",
                            Parameters={"commands": [script]})
    command_id = sent["Command"]["CommandId"]
    deadline = time.time() + timeout
    while time.time() < deadline:
        time.sleep(3)
        try:
            inv = ssm.get_command_invocation(CommandId=command_id, InstanceId=instance_id)
        except ssm.exceptions.InvocationDoesNotExist:
            continue
        if inv["Status"] in ("Success", "Failed", "Cancelled", "TimedOut"):
            return inv.get("StandardOutputContent", "")
    raise TimeoutError(f"{instance_id}: SSM command timed out (is the instance registered with SSM?)")


def outputs(cfn, stack):
    stacks = cfn.describe_stacks(StackName=stack)["Stacks"][0]
    return {o["OutputKey"]: o["OutputValue"] for o in stacks.get("Outputs", [])}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--main-stack", default="hybrid-net")
    ap.add_argument("--lab-stack", default="hybrid-onprem-lab")
    ap.add_argument("--region", default=None)
    ap.add_argument("--no-onprem", action="store_true", help="skip the on-premises host")
    args = ap.parse_args(argv)

    import boto3
    from botocore.exceptions import ClientError
    session = boto3.Session(region_name=args.region)
    cfn, ec2, ssm = (session.client(n) for n in ("cloudformation", "ec2", "ssm"))

    main_out = outputs(cfn, args.main_stack)
    ids = {env: main_out.get(f"{env.capitalize()}InstanceId") for env in ("shared", "dev", "staging", "prod")}
    if not all(ids.values()):
        print("Test instances not found. Deploy the main stack with DeployTestInstances=true.", file=sys.stderr)
        return 2
    if not args.no_onprem:
        try:
            ids["onprem"] = outputs(cfn, args.lab_stack)["HostInstanceId"]
        except (ClientError, KeyError):
            print("Lab stack not found, skipping the on-premises host.")

    described = ec2.describe_instances(InstanceIds=list(ids.values()))
    by_id = {i["InstanceId"]: i["PrivateIpAddress"] for r in described["Reservations"] for i in r["Instances"]}
    ips = {name: by_id[iid] for name, iid in ids.items()}

    failures = 0
    print("Reachability (rows = source, columns = destination; ok = matches the design, BAD = does not)")
    names = list(ips)
    print(" " * 9 + "".join(f"{n:>9}" for n in names))
    for src in names:
        targets = {d: ips[d] for d in names if d != src}
        observed = parse_ping_output(run(ssm, ids[src], build_ping_script(targets)))
        mismatches = compare(src, observed)
        failures += len(mismatches) + len(set(targets) - set(observed))
        cells = []
        for dst in names:
            if dst == src:
                cells.append("-")
            elif dst not in observed:
                cells.append("?")
            else:
                cells.append("ok" if observed[dst] == expected(src, dst) else "BAD")
        print(f"{src:<9}" + "".join(f"{c:>9}" for c in cells))
        for dst, want, got in mismatches:
            print(f"   MISMATCH {src} -> {dst}: expected {'reachable' if want else 'blocked'}, got {'reachable' if got else 'blocked'}")

    print("\nDNS")
    for env in names:
        if env in ids:
            hosts = [f"check.{ZONE}"] + ([f"app.{ONPREM_DOMAIN}"] if "onprem" in ids else [])
            observed = parse_dns_output(run(ssm, ids[env], build_dns_script(hosts)))
            for h in hosts:
                got = observed.get(h, "")
                ok = bool(got)
                if not ok:
                    failures += 1
                print(f"  {env:<8} {h:<28} {got or 'NO ANSWER'}  {'ok' if ok else 'BAD'}")

    print("\nPASS" if failures == 0 else f"\nFAIL ({failures} problems)")
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
