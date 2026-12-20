# Troubleshooting

Work from the outside in: tunnel, BGP, routes, security groups, DNS.

| Symptom | Likely cause | What to check |
|---|---|---|
| Both tunnels `DOWN` | Wrong customer gateway IP, UDP 500/4500 blocked, mismatched IKE/IPsec settings or pre-shared key | `VgwTelemetry` status message, device logs, that `CustomerGatewayIp` is the public address AWS sees. The default `203.0.113.12` is a placeholder and can never come up |
| Tunnel `UP`, BGP not established | Wrong neighbor or ASN, inside addresses swapped, BGP blocked on the tunnel interface | Inside CIDRs (you are `.2`, AWS `.1`), ASN pair, device BGP timers |
| BGP up, `AcceptedRouteCount` is 0 | Device does not advertise the on-premises prefix | Advertise `OnPremCidr` (a `network` statement needs a matching route in the table, which is why the lab adds a Null0 route) |
| On-premises cannot reach a VPC | VPC route table or security group | VPC route for `OnPremCidr` points at the Transit Gateway; instance security group allows the on-premises range; the attachment is propagated into the hub table |
| A VPC cannot reach on-premises | Missing return path | Spokes table has a propagated route for `OnPremCidr`; on-premises routes `10.0.0.0/8` into the tunnel |
| Dev can reach Staging | Isolation broken | A spoke attachment is propagated into the spokes table, or associated with the hub table. `tests/test_template.py` guards this in the template; look for manual console changes |
| Stack stuck creating `VpnAttachmentSetup` | The VPN attachment takes a few minutes to become available | The function waits up to 15 minutes. Look at its CloudWatch log. If it timed out, delete the stack and retry |
| Stack delete fails on a route table | Route table still has an association or propagation | Run `aws ec2 get-transit-gateway-route-table-associations` and `...-propagations` for the table, remove leftovers, retry |
| `aws.example.internal` does not resolve from on-premises | Forwarder missing, or the inbound endpoint security group blocks the query | On-premises DNS forwards to both inbound IPs; test `dig @<inbound ip> check.aws.example.internal` from on-premises |
| `corp.example.com` does not resolve from AWS | Outbound path | Rule is associated with the VPC; outbound endpoint can reach `OnPremDnsIp` through the tunnel; on-premises firewall allows DNS from the outbound endpoint IPs |
| Large transfers stall but ping works | MTU | Tunnels carry about 1399 bytes of payload. Clamp TCP MSS on the device (`--clamp-mss-to-pmtu` or the vendor equivalent) |
| `test_connectivity.py` says the instance is not registered | SSM agent has not registered yet | Wait a few minutes after deploy; the instances need the three SSM endpoints, created by the stack |

## Useful commands

```bash
# Tunnel state
aws ec2 describe-vpn-connections --vpn-connection-ids <id> --query 'VpnConnections[0].VgwTelemetry'

# What each Transit Gateway table knows
aws ec2 search-transit-gateway-routes --transit-gateway-route-table-id <id> --filters Name=state,Values=active

# Who is associated with / propagating into a table
aws ec2 get-transit-gateway-route-table-associations --transit-gateway-route-table-id <id>
aws ec2 get-transit-gateway-route-table-propagations --transit-gateway-route-table-id <id>

# On the lab router (through SSM Session Manager)
sudo ipsec statusall
sudo vtysh -c 'show ip bgp summary'
sudo vtysh -c 'show ip bgp'
```
