# Hybrid Cloud Connectivity with Transit Gateway and Site-to-Site VPN

Connect an on-premises data center to several AWS VPCs through one hub. An **AWS Transit Gateway** joins a Dev, a Staging, a Prod and a Shared services VPC. A **Site-to-Site VPN** (IKEv2, two tunnels, BGP) links the hub to the data center. **Route 53 Resolver** endpoints let each side resolve the other's private names. Two Transit Gateway route tables keep Dev, Staging and Prod isolated from each other while all of them can still reach shared services and on-premises.

Everything is one CloudFormation template. There is also an optional lab that fakes the data center inside AWS, so you can try the VPN without hardware.

![Solution architecture](architecture/architecture.png)

*Editable source: [`architecture/architecture.drawio`](architecture/architecture.drawio) (open it at [app.diagrams.net](https://app.diagrams.net)). Vector copy: [`architecture.svg`](architecture/architecture.svg). Regenerate both with `python3 architecture/generate_diagram.py`.*

## Table of contents

1. [How it works](#how-it-works)
2. [AWS services and why each one is used](#aws-services-and-why-each-one-is-used)
3. [Routing design](#routing-design)
4. [DNS design](#dns-design)
5. [Address plan](#address-plan)
6. [VPN or Direct Connect](#vpn-or-direct-connect)
7. [Repository structure](#repository-structure)
8. [Deploy](#deploy)
9. [Try it without hardware (lab)](#try-it-without-hardware-lab)
10. [Connect a real data center](#connect-a-real-data-center)
11. [Configuration](#configuration)
12. [Cost](#cost)
13. [Tests](#tests)
14. [Status of this project](#status-of-this-project)
15. [Clean up](#clean-up)
16. [Learning outcomes](#learning-outcomes)
17. [Limitations and next steps](#limitations-and-next-steps)

## How it works

The numbers match the badges in the diagram.

| # | Step |
|---|------|
| 1 | On-premises hosts send traffic for AWS to the **customer gateway** (the VPN device). |
| 2 | Two **IPsec tunnels (IKEv2)** cross the internet to the Site-to-Site VPN. **BGP** exchanges routes: the data center advertises `192.168.0.0/16`, AWS advertises the VPC ranges. |
| 3 | The VPN is attached to the **Transit Gateway**. |
| 4 | Two **Transit Gateway route tables** decide who can talk to whom (see [Routing design](#routing-design)). |
| 5 | Each VPC has one attachment. Each VPC route table sends `10.0.0.0/8` and `192.168.0.0/16` to the Transit Gateway. |
| A | On-premises DNS forwards `aws.example.internal` to the Resolver **inbound endpoint** in the Shared services VPC. |
| B | The Resolver **outbound endpoint** forwards `corp.example.com` to the on-premises DNS server. |

## AWS services and why each one is used

| Service | Role | Key configuration |
|---|---|---|
| **Amazon VPC (4)** | One isolated network per environment plus a Shared services VPC | Non-overlapping /16 ranges, two private /24 subnets in two AZs each |
| **AWS Transit Gateway** | Central hub, replaces a mesh of VPC peerings | Default route table association and propagation disabled, two custom route tables, ECMP on for the VPN |
| **TGW VPC attachments (4)** | Connect each VPC to the hub | One subnet per AZ |
| **Site-to-Site VPN** | Encrypted link to the data center | IKEv2, AES256, SHA2-256, DH group 14, two tunnels, BGP |
| **Customer gateway** | AWS-side description of the on-premises device | IP address and BGP ASN 65000 (parameters) |
| **Route 53 private hosted zone** | Private names for AWS resources | `aws.example.internal`, associated with all four VPCs |
| **Route 53 Resolver inbound endpoint** | Lets on-premises resolve AWS private names | Two IPs in the Shared services VPC |
| **Route 53 Resolver outbound endpoint and rule** | Lets AWS resolve on-premises names | FORWARD rule for `corp.example.com` to the on-premises DNS, associated with all four VPCs |
| **CloudWatch alarm and SNS topic** | Tell you when a tunnel is down | Metric `AWS/VPN TunnelState`, optional e-mail subscription |
| **Lambda (inline)** | Custom resource that wires the VPN attachment into the route tables | See the gotcha below |
| **Systems Manager and EC2 (optional)** | Test instances without public IPs or SSH keys | `DeployTestInstances=true` |

## Routing design

The Transit Gateway is created with automatic association and propagation **turned off**, and has two route tables.

| Route table | Associated attachments (traffic from them is looked up here) | Routes learned from (propagation) |
|---|---|---|
| **spokes** | Dev, Staging, Prod | Shared services, VPN |
| **hub** | Shared services, VPN | Dev, Staging, Prod, Shared services, VPN |

A packet from Dev to Staging is looked up in *spokes*, which has no route to Staging, so it is dropped. A packet from Dev to Shared services or to the data center finds a route. A packet from the data center is looked up in *hub*, which knows every VPC, so on-premises can reach all environments. Return traffic follows the same tables in reverse.

This is the standard "isolated spokes with shared services" pattern. To allow Dev and Staging to talk, propagate one into the other's table; no other change is needed.

**Gotcha:** CloudFormation has no resource for the Transit Gateway attachment that AWS creates for a VPN connection, so you cannot reference it in an association. The template includes a small inline Lambda custom resource (`VpnAttachmentSetup`) that waits for the attachment to become available, associates it with the hub table and enables propagation into the hub and spokes tables. It is idempotent and undoes its work on delete.

## DNS design

| Flow | Path |
|---|---|
| On-premises to AWS names (`*.aws.example.internal`) | On-premises DNS, conditional forwarder, VPN, Resolver inbound endpoint, private hosted zone |
| AWS to on-premises names (`*.corp.example.com`) | VPC resolver, forwarding rule, Resolver outbound endpoint, VPN, on-premises DNS |

The same name can mean different things on each side ("split-horizon"): each environment answers for its own domain and forwards the other. A record `check.aws.example.internal` always exists (it answers with `CheckRecordIp`), so you can test DNS without running instances. With test instances, `dev-app`, `staging-app`, `prod-app` and `shared-app` records are created too.

The endpoints live in the Shared services VPC, which is why that VPC exists. All VPCs use them through the rule association and the private zone association, so no DNS traffic has to cross the Transit Gateway between environments.

## Address plan

| Network | CIDR |
|---|---|
| On-premises | 192.168.0.0/16 |
| Shared services VPC | 10.0.0.0/16 |
| Dev VPC | 10.10.0.0/16 |
| Staging VPC | 10.20.0.0/16 |
| Prod VPC | 10.30.0.0/16 |
| Tunnel 1 / 2 inside addresses | 169.254.10.0/30, 169.254.11.0/30 |
| BGP ASNs | AWS (Transit Gateway) 64512, on-premises 65000 |

Overlapping ranges cannot be routed, so plan them first. Each VPC range must be a /16; the subnets are carved from it with `Fn::Cidr`. The summary `10.0.0.0/8` keeps VPC route tables short and is covered by the unit tests.

## VPN or Direct Connect

Use the VPN to start: it is ready in minutes, encrypted and cheap, with up to 1.25 Gbps per tunnel and internet-dependent latency. Add Direct Connect when you need steady high bandwidth, consistent latency or lower data transfer cost; it takes weeks to order and is not encrypted by default (use MACsec or a VPN over it). A Direct Connect gateway with a transit virtual interface attaches to the same Transit Gateway, and the VPN can stay as the encrypted backup. Details and the setup steps are in [`docs/direct-connect.md`](docs/direct-connect.md). Direct Connect is documented but not deployed here.

## Repository structure

```text
.
├── template.yaml                   Main CloudFormation template (VPCs, TGW, VPN, DNS, alarm)
├── lab/
│   └── onprem-simulation.yaml      Optional fake data center (strongSwan, FRR, dnsmasq)
├── scripts/
│   ├── deploy.sh                   Deploy the main stack
│   ├── deploy_lab.sh               Deploy the lab and print the next steps
│   ├── configure_onprem_router.py  Configure the lab router from the VPN connection
│   ├── test_connectivity.py        Reachability matrix and DNS checks through SSM
│   └── cleanup.sh                  Delete both stacks
├── tests/                          Static template tests and builder tests (no AWS needed)
├── docs/
│   ├── customer-gateway.md         Real device setup, redundancy, on-premises DNS
│   ├── direct-connect.md           When and how to add Direct Connect
│   └── troubleshooting.md          Symptoms and checks
├── architecture/                   Diagram (draw.io, SVG, PNG) and its generator
└── .github/workflows/ci.yml        Tests and cfn-lint
```

## Deploy

Prerequisites: an AWS account, the AWS CLI configured, Python 3.10+.

```bash
export AWS_REGION=us-east-1
./scripts/deploy.sh
```

This creates the whole AWS side. The VPN connection uses the placeholder gateway address `203.0.113.12`, so the tunnels stay down until you give it a real device address (next two sections). Pass parameters as `Name=value`:

```bash
./scripts/deploy.sh CustomerGatewayIp=198.51.100.7 DeployTestInstances=true AlarmEmail=you@example.com
```

Creation takes about 10 minutes, mostly the VPN connection and the Transit Gateway attachments.

## Try it without hardware (lab)

```bash
./scripts/deploy_lab.sh                                   # fake data center, prints the router's public IP
./scripts/deploy.sh CustomerGatewayIp=<that IP> DeployTestInstances=true
python3 scripts/configure_onprem_router.py                # strongSwan + FRR + dnsmasq over SSM
python3 scripts/test_connectivity.py
```

The lab is a VPC (`192.168.0.0/16`) with an Ubuntu router that terminates the tunnels with strongSwan, speaks BGP with FRR and runs dnsmasq as the on-premises DNS server, plus a test host. The router script reads the tunnel settings from the VPN connection, so it works with whatever AWS generated. `--dry-run` prints the files it would install. Tunnels usually come up one to two minutes after the router is configured.

Expected result of `test_connectivity.py`:

| from \ to | shared | dev | staging | prod | on-prem |
|---|---|---|---|---|---|
| shared | - | reach | reach | reach | reach |
| dev | reach | - | **blocked** | **blocked** | reach |
| staging | reach | **blocked** | - | **blocked** | reach |
| prod | reach | **blocked** | **blocked** | - | reach |
| on-prem | reach | reach | reach | reach | - |

It also checks that every instance resolves `check.aws.example.internal` and `app.corp.example.com`. The script exits non-zero if any cell differs.

## Connect a real data center

See [`docs/customer-gateway.md`](docs/customer-gateway.md): set `CustomerGatewayIp` and `CustomerGatewayAsn`, download the vendor configuration from the VPC console, apply it, add the DNS forwarder, and check tunnel and route state.

## Configuration

Main parameters (all have defaults, see the top of `template.yaml` for the rest):

| Parameter | Default | Meaning |
|---|---|---|
| `ProjectName` | `hybrid-net` | Name prefix |
| `CustomerGatewayIp` | `203.0.113.12` | Public IP of the VPN device (placeholder) |
| `CustomerGatewayAsn` / `TransitGatewayAsn` | 65000 / 64512 | BGP ASNs, must differ |
| `OnPremCidr`, `SharedVpcCidr`, `DevVpcCidr`, `StagingVpcCidr`, `ProdVpcCidr` | see address plan | Must not overlap; VPC ranges are /16 |
| `AwsSummaryCidr` | `10.0.0.0/8` | Route sent to the Transit Gateway by each VPC |
| `Tunnel1PresharedKey`, `Tunnel2PresharedKey` | empty | Optional; empty lets AWS generate keys. They are `NoEcho` |
| `PrivateZoneName`, `OnPremDomain`, `OnPremDnsIp` | `aws.example.internal`, `corp.example.com`, `192.168.1.10` | DNS design |
| `DeployTestInstances` | `false` | Adds instances and SSM endpoints for the test |
| `AlarmEmail` | empty | Subscribes an address to the alarm topic (confirm the e-mail) |

Pre-shared keys passed as parameters are not stored in this repository, but they are visible to people who can describe the VPN connection. Prefer letting AWS generate them, or keep them in a secret store.

## Cost

Costs run by the hour from creation, whether or not traffic flows. Approximate us-east-1 list prices (check the [pricing pages](https://aws.amazon.com/transit-gateway/pricing/) before you deploy):

| Item | Approx. per hour |
|---|---|
| Transit Gateway attachments (4 VPC + 1 VPN) | $0.25 |
| Site-to-Site VPN connection | $0.05 |
| Resolver endpoints (2 endpoints x 2 IPs) | $0.50 |
| **Base total** | **about $0.80 (roughly $19 per day)** |
| Optional test instances and 12 SSM endpoints | about $0.27 |
| Lab (t3.small router, t3.micro host, Elastic IP) | about $0.04 |

Plus data processing on the Transit Gateway and data transfer. This is a lab-priced project: **delete the stacks when you are done** (`./scripts/cleanup.sh`).

## Tests

```bash
pip install -r requirements-dev.txt
python3 -m pytest
```

The tests need no AWS account. They check that the template is internally consistent and, more importantly, that the design holds: the spokes route table never learns another spoke, every VPC routes both ranges to the Transit Gateway, the address plan does not overlap, the VPN uses two IKEv2 tunnels, the billable test resources are conditional, the inline Lambda fits CloudFormation's size limit, the router configuration builders produce valid output, and the expected reachability matrix is encoded correctly. CI also runs `cfn-lint`.

## Status of this project

Be aware of what has and has not been verified:

* The unit and static tests pass. The architecture diagram renders as shown above.
* The CloudFormation templates have **not been deployed** to a real account from this repository's authoring environment, and `cfn-lint` was not available there. CI runs it; fix anything it reports.
* The lab router configuration (`configure_onprem_router.py`) is **best effort**. The generated configuration is tested as text, but it has not been run against a live VPN.
* The `.drawio` file uses AWS icon shapes that were not opened in draw.io. The SVG and PNG are the verified renderings.

If a deployment fails, open an issue with the CloudFormation event that failed.

## Clean up

```bash
./scripts/cleanup.sh
```

It deletes the main stack and the lab stack. Deleting the main stack takes several minutes because the VPN and the attachments are removed in order. Check the console afterwards for leftover Elastic IPs or VPN connections.

## Learning outcomes

* Plan non-overlapping CIDR ranges for several VPCs and an on-premises network.
* Use a Transit Gateway as a hub, with VPC and VPN attachments and separate route tables for association and propagation.
* Build isolation between environments with route tables instead of security rules alone.
* Set up a Site-to-Site VPN with IKEv2 and BGP, including ASNs and inside tunnel addresses.
* Resolve names across the boundary with Route 53 Resolver inbound and outbound endpoints and a private hosted zone.
* Decide between VPN and Direct Connect, and how they combine.
* Monitor a tunnel and fill a gap in CloudFormation coverage with a custom resource.

## Limitations and next steps

* One region and one VPN connection; add a second customer gateway for device redundancy.
* No internet egress. Add a central egress or inspection VPC (NAT or firewall) behind the Transit Gateway.
* Security groups on test instances allow only ICMP; real workloads need their own.
* Add Transit Gateway flow logs and VPC flow logs for visibility.
* Share the Transit Gateway across accounts with AWS RAM for a multi-account landing zone.
* Add Direct Connect with a transit virtual interface as described in `docs/direct-connect.md`.

## License

MIT, see [LICENSE](LICENSE).
