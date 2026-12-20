"""Static checks on template.yaml and the lab template.

They protect the design rather than the syntax: the isolation between Dev/Staging/Prod only exists because of
a few specific route table associations and propagations, and a typo there would silently break it.
"""
import ipaddress
import re
import unittest

from cfn_loader import load, walk

TEMPLATE = load("template.yaml")
LAB = load("lab/onprem-simulation.yaml")
RES = TEMPLATE["Resources"]
PARAMS = TEMPLATE["Parameters"]
PSEUDO = {"AWS::AccountId", "AWS::Region", "AWS::Partition", "AWS::StackName", "AWS::URLSuffix", "AWS::NoValue"}
VPCS = ["Shared", "Dev", "Staging", "Prod"]
SPOKES = ["Dev", "Staging", "Prod"]


def of_type(kind, resources=RES):
    return {n: r for n, r in resources.items() if r["Type"] == kind}


def refs_in(node):
    for item in walk(node):
        if isinstance(item, dict):
            if "Ref" in item:
                yield item["Ref"]
            if "Fn::GetAtt" in item:
                target = item["Fn::GetAtt"]
                yield (target if isinstance(target, str) else target[0]).split(".")[0]
            if "Fn::Sub" in item:
                text = item["Fn::Sub"]
                text = text if isinstance(text, str) else text[0]
                for name in re.findall(r"\$\{([^}!]+)\}", text):
                    yield name.split(".")[0]


def associations(rt):
    return {r["Properties"]["TransitGatewayAttachmentId"]["Ref"]
            for r in of_type("AWS::EC2::TransitGatewayRouteTableAssociation").values()
            if r["Properties"]["TransitGatewayRouteTableId"]["Ref"] == rt}


def propagations(rt):
    return {r["Properties"]["TransitGatewayAttachmentId"]["Ref"]
            for r in of_type("AWS::EC2::TransitGatewayRouteTablePropagation").values()
            if r["Properties"]["TransitGatewayRouteTableId"]["Ref"] == rt}


def default(name):
    return PARAMS[name]["Default"]


class StructureTests(unittest.TestCase):
    def test_references_resolve(self):
        known = set(RES) | set(PARAMS) | PSEUDO
        for template in (TEMPLATE, LAB):
            known = set(template["Resources"]) | set(template["Parameters"]) | PSEUDO
            for name in refs_in(template["Resources"]):
                self.assertIn(name, known, f"unknown reference {name}")
            for name in refs_in(template.get("Outputs", {})):
                self.assertIn(name, known, f"unknown reference {name} in Outputs")

    def test_depends_on_resolve(self):
        for template in (TEMPLATE, LAB):
            for name, res in template["Resources"].items():
                deps = res.get("DependsOn", [])
                for dep in [deps] if isinstance(deps, str) else deps:
                    self.assertIn(dep, template["Resources"], f"{name} depends on unknown {dep}")

    def test_conditions_exist(self):
        for name, res in RES.items():
            if "Condition" in res:
                self.assertIn(res["Condition"], TEMPLATE["Conditions"], name)

    def test_template_fits_direct_upload_limit(self):
        with open("template.yaml", "rb") as handle:
            self.assertLess(len(handle.read()), 51200)

    def test_inline_lambda_fits_and_compiles(self):
        code = RES["VpnAttachmentFunction"]["Properties"]["Code"]["ZipFile"]
        self.assertLess(len(code), 4096, "inline Lambda code limit")
        compile(code, "inline", "exec")


class RoutingDesignTests(unittest.TestCase):
    def test_default_tgw_route_table_behaviour_is_off(self):
        props = RES["TransitGateway"]["Properties"]
        self.assertEqual(props["DefaultRouteTableAssociation"], "disable")
        self.assertEqual(props["DefaultRouteTablePropagation"], "disable")

    def test_spokes_are_associated_with_spokes_route_table(self):
        self.assertEqual(associations("SpokesRouteTable"), {f"{n}TgwAttachment" for n in SPOKES})

    def test_shared_is_associated_with_hub_route_table(self):
        self.assertEqual(associations("HubRouteTable"), {"SharedTgwAttachment"})

    def test_spokes_route_table_never_learns_other_spokes(self):
        """The isolation rule: Dev/Staging/Prod must not propagate into the spokes route table."""
        learned = propagations("SpokesRouteTable")
        self.assertEqual(learned, {"SharedTgwAttachment"})
        for spoke in SPOKES:
            self.assertNotIn(f"{spoke}TgwAttachment", learned)

    def test_hub_route_table_learns_every_vpc(self):
        self.assertEqual(propagations("HubRouteTable"), {f"{n}TgwAttachment" for n in VPCS})

    def test_vpn_attachment_is_wired_by_custom_resource_into_both_tables(self):
        props = RES["VpnAttachmentSetup"]["Properties"]
        self.assertEqual(props["HubRouteTableId"], {"Ref": "HubRouteTable"})
        self.assertEqual(props["SpokesRouteTableId"], {"Ref": "SpokesRouteTable"})
        self.assertEqual(props["VpnId"], {"Ref": "VpnConnection"})
        code = RES["VpnAttachmentFunction"]["Properties"]["Code"]["ZipFile"]
        for call in ("associate_transit_gateway_route_table", "enable_transit_gateway_route_table_propagation",
                     "disassociate_transit_gateway_route_table"):
            self.assertIn(call, code)

    def test_every_vpc_routes_aws_and_onprem_ranges_to_the_tgw(self):
        routes = of_type("AWS::EC2::Route")
        for vpc in VPCS:
            for kind, param in (("AwsRoute", "AwsSummaryCidr"), ("OnPremRoute", "OnPremCidr")):
                props = routes[f"{vpc}{kind}"]["Properties"]
                self.assertEqual(props["DestinationCidrBlock"], {"Ref": param})
                self.assertEqual(props["TransitGatewayId"], {"Ref": "TransitGateway"})
                self.assertEqual(props["RouteTableId"], {"Ref": f"{vpc}RouteTable"})
                self.assertEqual(routes[f"{vpc}{kind}"]["DependsOn"], f"{vpc}TgwAttachment")

    def test_each_attachment_uses_two_subnets_in_its_own_vpc(self):
        for vpc in VPCS:
            props = RES[f"{vpc}TgwAttachment"]["Properties"]
            self.assertEqual(props["VpcId"], {"Ref": f"{vpc}Vpc"})
            self.assertEqual(sorted(s["Ref"] for s in props["SubnetIds"]), [f"{vpc}SubnetA", f"{vpc}SubnetB"])


class AddressPlanTests(unittest.TestCase):
    def test_no_overlaps(self):
        nets = {n: ipaddress.ip_network(default(f"{n}VpcCidr")) for n in VPCS}
        nets["OnPrem"] = ipaddress.ip_network(default("OnPremCidr"))
        names = list(nets)
        for i, a in enumerate(names):
            for b in names[i + 1:]:
                self.assertFalse(nets[a].overlaps(nets[b]), f"{a} overlaps {b}")

    def test_summary_covers_all_vpcs_but_not_onprem(self):
        summary = ipaddress.ip_network(default("AwsSummaryCidr"))
        for n in VPCS:
            self.assertTrue(ipaddress.ip_network(default(f"{n}VpcCidr")).subnet_of(summary), n)
        self.assertFalse(ipaddress.ip_network(default("OnPremCidr")).overlaps(summary))

    def test_vpc_cidrs_are_slash_16_so_the_subnet_math_works(self):
        for n in VPCS:
            self.assertTrue(default(f"{n}VpcCidr").endswith("/16"))

    def test_tunnel_inside_cidrs(self):
        one = ipaddress.ip_network(default("Tunnel1InsideCidr"))
        two = ipaddress.ip_network(default("Tunnel2InsideCidr"))
        self.assertFalse(one.overlaps(two))
        for net in (one, two):
            self.assertEqual(net.prefixlen, 30)
            self.assertTrue(net.subnet_of(ipaddress.ip_network("169.254.0.0/16")))

    def test_check_record_is_inside_shared_vpc(self):
        self.assertIn(ipaddress.ip_address(default("CheckRecordIp")), ipaddress.ip_network(default("SharedVpcCidr")))

    def test_asns_differ_and_tgw_asn_is_private(self):
        self.assertNotEqual(default("CustomerGatewayAsn"), default("TransitGatewayAsn"))
        self.assertTrue(64512 <= default("TransitGatewayAsn") <= 65534)


class VpnTests(unittest.TestCase):
    def setUp(self):
        self.vpn = RES["VpnConnection"]["Properties"]

    def test_bgp_over_transit_gateway(self):
        self.assertIs(self.vpn["StaticRoutesOnly"], False)
        self.assertEqual(self.vpn["TransitGatewayId"], {"Ref": "TransitGateway"})
        self.assertNotIn("VpnGatewayId", self.vpn)

    def test_two_ikev2_tunnels_with_strong_crypto(self):
        tunnels = self.vpn["VpnTunnelOptionsSpecifications"]
        self.assertEqual(len(tunnels), 2)
        for t in tunnels:
            self.assertEqual(t["IKEVersions"], [{"Value": "ikev2"}])
            self.assertEqual(t["Phase1EncryptionAlgorithms"], [{"Value": "AES256"}])
            self.assertEqual(t["Phase2IntegrityAlgorithms"], [{"Value": "SHA2-256"}])
            self.assertEqual(t["Phase1DHGroupNumbers"], [{"Value": 14}])
        self.assertNotEqual(tunnels[0]["TunnelInsideCidr"], tunnels[1]["TunnelInsideCidr"])

    def test_preshared_keys_are_noecho_and_optional(self):
        for name in ("Tunnel1PresharedKey", "Tunnel2PresharedKey"):
            self.assertTrue(PARAMS[name]["NoEcho"])
            self.assertEqual(PARAMS[name]["Default"], "")
            self.assertTrue(re.match(PARAMS[name]["AllowedPattern"], ""))
            self.assertTrue(re.match(PARAMS[name]["AllowedPattern"], "Abcdef12_.x"))
            self.assertFalse(re.match(PARAMS[name]["AllowedPattern"], "0badstart1"))
            self.assertFalse(re.match(PARAMS[name]["AllowedPattern"], "short"))

    def test_alarm_watches_the_vpn(self):
        alarm = RES["VpnTunnelAlarm"]["Properties"]
        self.assertEqual(alarm["Namespace"], "AWS/VPN")
        self.assertEqual(alarm["MetricName"], "TunnelState")
        self.assertEqual(alarm["Dimensions"], [{"Name": "VpnId", "Value": {"Ref": "VpnConnection"}}])


class DnsTests(unittest.TestCase):
    def test_private_zone_is_associated_with_every_vpc(self):
        vpcs = RES["PrivateZone"]["Properties"]["VPCs"]
        self.assertEqual(sorted(v["VPCId"]["Ref"] for v in vpcs), sorted(f"{n}Vpc" for n in VPCS))

    def test_forward_rule_targets_onprem_dns_and_is_associated_everywhere(self):
        rule = RES["OnPremForwardRule"]["Properties"]
        self.assertEqual(rule["RuleType"], "FORWARD")
        self.assertEqual(rule["ResolverEndpointId"], {"Ref": "OutboundEndpoint"})
        self.assertEqual(rule["TargetIps"][0]["Ip"], {"Ref": "OnPremDnsIp"})
        assoc = of_type("AWS::Route53Resolver::ResolverRuleAssociation")
        self.assertEqual(sorted(a["Properties"]["VPCId"]["Ref"] for a in assoc.values()),
                         sorted(f"{n}Vpc" for n in VPCS))

    def test_endpoints_have_two_subnets_in_the_shared_vpc(self):
        for name, direction in (("InboundEndpoint", "INBOUND"), ("OutboundEndpoint", "OUTBOUND")):
            props = RES[name]["Properties"]
            self.assertEqual(props["Direction"], direction)
            self.assertEqual([i["SubnetId"]["Ref"] for i in props["IpAddresses"]], ["SharedSubnetA", "SharedSubnetB"])

    def test_resolver_security_group_allows_dns_from_onprem(self):
        rules = RES["ResolverSecurityGroup"]["Properties"]["SecurityGroupIngress"]
        onprem = {r["IpProtocol"] for r in rules if r["CidrIp"] == {"Ref": "OnPremCidr"}}
        self.assertEqual(onprem, {"tcp", "udp"})
        for r in rules:
            self.assertEqual((r["FromPort"], r["ToPort"]), (53, 53))

    def test_check_record_lives_in_the_private_zone(self):
        self.assertEqual(RES["CheckRecord"]["Properties"]["HostedZoneId"], {"Ref": "PrivateZone"})
        self.assertNotIn("Condition", RES["CheckRecord"])


class OptionalPartsTests(unittest.TestCase):
    def test_everything_billable_for_testing_is_behind_the_condition(self):
        for kind in ("AWS::EC2::Instance", "AWS::EC2::VPCEndpoint", "AWS::IAM::InstanceProfile"):
            resources = of_type(kind)
            self.assertTrue(resources, kind)
            for name, res in resources.items():
                self.assertEqual(res.get("Condition"), "CreateTestInstances", name)

    def test_twelve_ssm_endpoints(self):
        self.assertEqual(len(of_type("AWS::EC2::VPCEndpoint")), 12)

    def test_instance_outputs_are_conditional(self):
        for vpc in VPCS:
            self.assertEqual(TEMPLATE["Outputs"][f"{vpc}InstanceId"]["Condition"], "CreateTestInstances")

    def test_test_instances_have_no_public_ip_and_use_ssm(self):
        for name, res in of_type("AWS::EC2::Instance").items():
            self.assertNotIn("AssociatePublicIpAddress", res["Properties"], name)
            self.assertIn("IamInstanceProfile", res["Properties"], name)


class LabTests(unittest.TestCase):
    def lab_default(self, name):
        return LAB["Parameters"][name]["Default"]

    def test_lab_matches_main_stack_defaults(self):
        self.assertEqual(self.lab_default("OnPremCidr"), default("OnPremCidr"))
        self.assertEqual(self.lab_default("RouterPrivateIp"), default("OnPremDnsIp"))
        self.assertEqual(self.lab_default("AwsSummaryCidr"), default("AwsSummaryCidr"))

    def test_router_ip_is_inside_the_lan_subnet(self):
        lan = ipaddress.ip_network(self.lab_default("OnPremCidr")).subnets(new_prefix=24)
        lan = list(lan)[1]  # Select [1, Cidr [.., 4, 8]]
        for name in ("RouterPrivateIp", "HostPrivateIp"):
            self.assertIn(ipaddress.ip_address(self.lab_default(name)), lan, name)

    def test_router_can_forward_traffic(self):
        router = LAB["Resources"]["Router"]["Properties"]
        self.assertIs(router["SourceDestCheck"], False)
        self.assertIn("ip_forward=1", router["UserData"]["Fn::Base64"])

    def test_aws_range_is_routed_through_the_router(self):
        route = LAB["Resources"]["AwsRoute"]["Properties"]
        self.assertEqual(route["InstanceId"], {"Ref": "Router"})

    def test_router_allows_ipsec(self):
        rules = LAB["Resources"]["RouterSecurityGroup"]["Properties"]["SecurityGroupIngress"]
        udp = {r["FromPort"] for r in rules if r["IpProtocol"] == "udp"}
        self.assertEqual(udp, {500, 4500})
        self.assertIn("50", {r["IpProtocol"] for r in rules})


if __name__ == "__main__":
    unittest.main()
