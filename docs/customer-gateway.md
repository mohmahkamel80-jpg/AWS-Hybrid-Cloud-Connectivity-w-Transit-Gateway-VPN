# Connecting a real customer gateway

The lab in `lab/` is only a stand-in. With a real firewall or router the steps are:

1. Deploy the main stack with the public IP of your device and its BGP ASN:

   ```bash
   ./scripts/deploy.sh CustomerGatewayIp=<public IP of your device> CustomerGatewayAsn=<your ASN>
   ```

   If your device is behind NAT, give the public address of the NAT device and make sure UDP 500 and 4500 are forwarded to it.
   Use a private ASN (64512-65534 or 4200000000-4294967294) if you do not own a public one. It must differ from `TransitGatewayAsn`.

2. Download the device configuration. In the VPC console open **Site-to-Site VPN connections**, select the connection,
   choose **Download configuration** and pick your vendor, platform and software version (IKE version: ikev2).
   For a device that is not listed use *Generic*. The file contains both tunnels with their pre-shared keys.
   Treat it as a secret. `.gitignore` already excludes `vpn-config*.xml`.

3. Apply it. The file contains the IKE and IPsec settings, the tunnel interfaces with their inside addresses and
   the BGP neighbors. Check these three values match the template (the file is generated from them):

   | Setting | Value in this project |
   |---|---|
   | IKE version | IKEv2 |
   | Phase 1 and 2 | AES256, SHA2-256, DH group 14 |
   | Tunnel inside CIDRs | 169.254.10.0/30 and 169.254.11.0/30 (you get `.2` on your side, AWS is `.1`) |
   | BGP | your ASN to the Transit Gateway ASN, neighbor = AWS inside address |

4. Advertise your on-premises range (`OnPremCidr`) over BGP and accept the AWS ranges. Nothing else is needed on the AWS side:
   the custom resource in the template already attached the VPN to the hub route table and enabled propagation.

5. Check that the tunnels are up:

   ```bash
   aws ec2 describe-vpn-connections --vpn-connection-ids <VpnConnectionId> \
     --query 'VpnConnections[0].VgwTelemetry[].[OutsideIpAddress,Status,StatusMessage,AcceptedRouteCount]' --output table
   ```

   `AcceptedRouteCount` is the number of prefixes learned from your device (expect 1 for `OnPremCidr`).

6. Check the routes in the Transit Gateway hub table:

   ```bash
   aws ec2 search-transit-gateway-routes --transit-gateway-route-table-id <HubRouteTableId> \
     --filters Name=type,Values=propagated Name=state,Values=active
   ```

## Redundancy

AWS gives two tunnels per connection, in different Availability Zones. Terminate them on the same device only if you accept that
device as a single point of failure. For a stronger design create a second customer gateway and a second VPN connection on
another device (and ideally another site), and let BGP prefer one with AS path prepending or MED. ECMP is enabled on the Transit Gateway
(`VpnEcmpSupport`), so equal-cost tunnels share load.

## On-premises DNS

Add a conditional forwarder on your DNS server: send queries for `aws.example.internal` (the value of `PrivateZoneName`) to the two
inbound endpoint IP addresses:

```bash
aws route53resolver list-resolver-endpoint-ip-addresses --resolver-endpoint-id <InboundEndpointId>
```

The other direction (AWS to on-premises) is already configured by the forwarding rule for `corp.example.com`, which points at `OnPremDnsIp`.
