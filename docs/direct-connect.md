# VPN or Direct Connect?

This repository deploys only the Site-to-Site VPN. Direct Connect needs a physical circuit and a partner or colocation
facility, so it cannot be created from a template and tested in an afternoon. This page explains when to add it and how it
plugs into the same Transit Gateway.

## Comparison

| | Site-to-Site VPN | Direct Connect |
|---|---|---|
| Path | Encrypted IPsec tunnels over the public internet | Private circuit to an AWS Direct Connect location |
| Time to start | Minutes | Weeks (cross-connect or partner order) |
| Bandwidth | Up to 1.25 Gbps per tunnel (more with ECMP over a Transit Gateway) | Dedicated 1, 10 or 100 Gbps; hosted 50 Mbps to 25 Gbps through partners |
| Latency and jitter | Depends on the internet path | Consistent |
| Encryption | Always (IPsec) | Not by default. Use MACsec on dedicated 10/100 Gbps ports, or run a VPN over the Direct Connect public or transit virtual interface |
| Cost model | Hourly connection fee plus data transfer out | Port-hour fee plus lower data transfer out rates |
| Good for | Getting started, small or variable traffic, backup path | Steady high-volume transfers, latency-sensitive workloads, large data migrations |

Rule of thumb: start with the VPN. Add Direct Connect when throughput, latency consistency or data transfer cost justify it.
Keep the VPN as an encrypted backup path (see below).

## How it attaches here

The VPN attaches to the Transit Gateway. A Direct Connect connection attaches too, in this order:

1. Order the connection (dedicated or hosted) and accept it.
2. Create a **Direct Connect gateway** (its own ASN, different from the Transit Gateway ASN and the on-premises ASN).
3. Create a **transit virtual interface** on the connection, attached to the Direct Connect gateway.
4. Associate the Direct Connect gateway with the Transit Gateway, listing the prefix you allow it to advertise (the summary `10.0.0.0/8`,
   or the four VPC ranges). Direct Connect gateway associations to a Transit Gateway advertise only the allowed prefixes.
5. A Direct Connect gateway attachment appears on the Transit Gateway. Associate it with the **hub** route table and enable
   propagation into the **spokes** route table, the same way the custom resource does for the VPN.

In the diagram this is the dashed path: customer gateway, Direct Connect, DX gateway, transit VIF, Transit Gateway.

## VPN as backup for Direct Connect

When the same prefixes arrive over both Direct Connect and the VPN, the Transit Gateway prefers the Direct Connect route for BGP-learned routes
of equal length, so Direct Connect carries traffic and the VPN takes over automatically if the circuit fails. Test failover before relying on it.
Advertise the same on-premises prefixes on both paths.
