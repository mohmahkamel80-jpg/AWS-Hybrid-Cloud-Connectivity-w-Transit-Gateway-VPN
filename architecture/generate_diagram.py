#!/usr/bin/env python3
"""Generate the hybrid connectivity diagram from one spec.

Outputs (next to this script): architecture.drawio (editable, uses draw.io's AWS icon library),
architecture.svg and architecture.png (self-drawn AWS-style icons; PNG needs `rsvg-convert`).
"""
import html
import os
import shutil
import subprocess

OUT = os.path.dirname(os.path.abspath(__file__))
W, H = 1780, 1190
CARD_H = 58

NET, COMPUTE, GENERIC = "#8C4FFF", "#ED7100", "#232F3E"

# id: (cx, cy, name, subtitle (str or list), colour, icon, draw.io icon, width)
NODES = {
    "hosts":   (200, 215, "On-prem hosts", "192.168.10.0/24", GENERIC, "server", "mxgraph.aws4.traditional_server", 156),
    "dns":     (200, 385, "DNS server", "192.168.1.10", GENERIC, "server", "mxgraph.aws4.traditional_server", 156),
    "cgw":     (200, 555, "Customer gateway", "ASN 65000, 203.0.113.12", GENERIC, "cgw", "mxgraph.aws4.customer_gateway", 190),
    "dxloc":   (445, 810, "Direct Connect", "location (optional)", NET, "dx", "mxgraph.aws4.direct_connect", 156),
    "dxgw":    (650, 810, "DX gateway", "transit VIF", NET, "dx", "mxgraph.aws4.direct_connect", 156),
    "vpn":     (650, 555, "Site-to-Site VPN", "2 tunnels, IKEv2", NET, "vpn", "mxgraph.aws4.site_to_site_vpn", 190),
    "tgw":     (910, 320, "Transit Gateway", "ASN 64512", NET, "tgw", "mxgraph.aws4.transit_gateway", 190),
    "rt1":     (910, 450, "RT: spokes", ["associated: Dev, Staging, Prod", "routes from: Shared, VPN"], NET, "rt", "mxgraph.aws4.route_table", 250),
    "rt2":     (910, 580, "RT: hub", ["associated: Shared, VPN", "routes from: all attachments"], NET, "rt", "mxgraph.aws4.route_table", 250),
    "dev1":    (1290, 214, "EC2", "Dev, AZ a", COMPUTE, "ec2", "mxgraph.aws4.ec2", 156),
    "dev2":    (1490, 214, "EC2", "Dev, AZ b", COMPUTE, "ec2", "mxgraph.aws4.ec2", 156),
    "stg1":    (1290, 374, "EC2", "Staging, AZ a", COMPUTE, "ec2", "mxgraph.aws4.ec2", 156),
    "stg2":    (1490, 374, "EC2", "Staging, AZ b", COMPUTE, "ec2", "mxgraph.aws4.ec2", 156),
    "prd1":    (1290, 534, "EC2", "Prod, AZ a", COMPUTE, "ec2", "mxgraph.aws4.ec2", 156),
    "prd2":    (1490, 534, "EC2", "Prod, AZ b", COMPUTE, "ec2", "mxgraph.aws4.ec2", 156),
    "r_in":    (1285, 725, "R53 Resolver", "inbound endpoint", NET, "rin", "mxgraph.aws4.route_53", 170),
    "r_out":   (1480, 725, "R53 Resolver", "outbound endpoint", NET, "rout", "mxgraph.aws4.route_53", 170),
    "phz":     (1655, 725, "Route 53", "private zone", NET, "zone", "mxgraph.aws4.hosted_zone", 156),
}
INTERNET = (445, 555)

GROUPS = [  # id, label, x, y, w, h, kind
    ("onprem", "Corporate data center (on premises)", 20, 100, 330, 810, "onprem"),
    ("cloud", "AWS Cloud", 540, 100, 1230, 810, "cloud"),
    ("tgwg", "Transit Gateway", 760, 250, 300, 440, "zone"),
    ("vpc_dev", "Dev VPC  10.10.0.0/16", 1180, 130, 580, 130, "vpc"),
    ("sn_dev", "Private subnets 10.10.1.0/24, 10.10.2.0/24", 1195, 162, 550, 88, "subnet"),
    ("vpc_stg", "Staging VPC  10.20.0.0/16", 1180, 290, 580, 130, "vpc"),
    ("sn_stg", "Private subnets 10.20.1.0/24, 10.20.2.0/24", 1195, 322, 550, 88, "subnet"),
    ("vpc_prd", "Prod VPC  10.30.0.0/16", 1180, 450, 580, 130, "vpc"),
    ("sn_prd", "Private subnets 10.30.1.0/24, 10.30.2.0/24", 1195, 482, 550, 88, "subnet"),
    ("vpc_shr", "Shared services VPC  10.0.0.0/16", 1180, 610, 580, 280, "vpc"),
    ("sn_shr", "Private subnets 10.0.1.0/24, 10.0.2.0/24", 1195, 642, 550, 150, "subnet"),
]

TUN = "tunnel"
# kind: main / lan / alt / plain(no arrow);  arrows: "end", "both", "none"
EDGES = [
    dict(pts=[(122, 215), (60, 215), (60, 555), (105, 555)], kind="lan", arrow="end", src=("hosts", "l"), dst=("cgw", "l")),
    dict(pts=[(200, 414), (200, 526)], kind="lan", arrow="end", src=("dns", "b"), dst=("cgw", "t")),
    dict(pts=[(295, 545), (555, 545)], kind=TUN, arrow="both"),
    dict(pts=[(295, 565), (555, 565)], kind=TUN, arrow="both"),
    dict(pts=[(650, 526), (650, 320), (815, 320)], kind="main", arrow="both", src=("vpn", "t"), dst=("tgw", "l")),
    dict(pts=[(1005, 320), (1120, 320)], kind="main", arrow="none", src=("tgw", "r"), dst=None),
    dict(pts=[(1120, 195), (1120, 750)], kind="main", arrow="none"),
    dict(pts=[(1120, 195), (1180, 195)], kind="main", arrow="end"),
    dict(pts=[(1120, 355), (1180, 355)], kind="main", arrow="end"),
    dict(pts=[(1120, 515), (1180, 515)], kind="main", arrow="end"),
    dict(pts=[(1120, 750), (1180, 750)], kind="main", arrow="end"),
    dict(pts=[(200, 584), (200, 810), (367, 810)], kind="alt", arrow="end", src=("cgw", "b"), dst=("dxloc", "l")),
    dict(pts=[(523, 810), (572, 810)], kind="alt", arrow="both", src=("dxloc", "r"), dst=("dxgw", "l")),
    dict(pts=[(728, 810), (910, 810), (910, 690)], kind="alt", arrow="both", src=("dxgw", "r"), dst=None),
]

EDGE_TEXTS = [  # text, x, y, anchor
    ("IPsec tunnel 1", 345, 538, "middle"),
    ("IPsec tunnel 2", 345, 586, "middle"),
    ("IKEv2 + BGP (65000 to 64512)", 445, 622, "middle"),
    ("VPN attachment", 735, 312, "middle"),
    ("route tables", 925, 385, "start"),
    ("VPC attachments", 1062, 304, "middle"),
    ("Optional: Direct Connect", 208, 800, "start"),
    ("transit VIF", 818, 802, "middle"),
    ("LAN", 68, 300, "start"),
]

# badges: (label, x, y, colour)
BADGES = [
    ("1", 60, 385, GENERIC),
    ("2", 520, 555, GENERIC),
    ("3", 650, 430, GENERIC),
    ("4", 910, 381, GENERIC),
    ("5", 1062, 320, GENERIC),
    ("A", 1360, 692, NET),
    ("B", 1555, 692, NET),
    ("A", 106, 358, NET),
    ("B", 134, 358, NET),
]

NOTES = [  # text, x, y
    ("Private hosted zone aws.example.internal is associated with all four VPCs.", 1195, 822),
    ("Forwarding rule corp.example.com to 192.168.1.10 is associated with all four VPCs.", 1195, 844),
    ("Dev, Staging and Prod cannot reach", 772, 656),
    ("each other (their routes live in RT: spokes).", 772, 672),
]

LEGEND = [
    ("1", "On-prem hosts reach the customer gateway"),
    ("2", "Two IPsec tunnels (IKEv2) over the internet, BGP"),
    ("3", "VPN attachment on the Transit Gateway"),
    ("4", "Route tables: spokes isolated, hub reaches all"),
    ("5", "One attachment per VPC; VPC route tables point"),
    ("", "    10.0.0.0/8 and 192.168.0.0/16 at the Transit Gateway"),
    ("A", "On-prem DNS forwards aws.example.internal to"),
    ("", "    the inbound endpoint (over the VPN)"),
    ("B", "Outbound endpoint forwards corp.example.com to"),
    ("", "    the on-prem DNS server (over the VPN)"),
]
CIDR_ROWS = [
    ("On premises", "192.168.0.0/16"),
    ("Shared services VPC", "10.0.0.0/16"),
    ("Dev VPC", "10.10.0.0/16"),
    ("Staging VPC", "10.20.0.0/16"),
    ("Prod VPC", "10.30.0.0/16"),
    ("Tunnel inside CIDRs", "169.254.10.0/30, 169.254.11.0/30"),
    ("BGP ASNs", "AWS (TGW) 64512, on-prem 65000"),
]
VS = {
    "Site-to-Site VPN": ["Ready in minutes, runs over the internet", "Encrypted (IPsec), 1.25 Gbps per tunnel", "Latency varies with the internet path", "Hourly fee plus data transfer out"],
    "Direct Connect": ["Weeks to provision a dedicated link", "1, 10 or 100 Gbps, consistent latency", "Not encrypted by default (MACsec or VPN)", "Port fee, lower data transfer rates"],
}
BOX_Y, BOX_H = 935, 235
BOXES = {"legend": (20, 560), "cidr": (600, 520), "vs": (1140, 620)}


def esc(t):
    return html.escape(t, quote=True)


def lines_of(sub):
    return sub if isinstance(sub, list) else [sub]


def box(nid):
    cx, cy, _n, sub, *_r, w = NODES[nid]
    h = CARD_H if len(lines_of(sub)) == 1 else 74
    return cx - w / 2, cy - h / 2, w, h


# ----------------------------------------------------------------------------- icon pictograms (40x40, white line art)
def glyph(kind):
    cloud = '<path d="M11 27h18a6 6 0 0 0 .8-11.9A8 8 0 0 0 14.4 14 6.5 6.5 0 0 0 11 27z"/>'
    return {
        "vpc": cloud + '<rect x="16.5" y="20" width="9" height="6.5" rx="1" fill="#fff" stroke="none"/><path d="M18.5 20v-2a2.5 2.5 0 0 1 5 0v2"/>',
        "tgw": '<circle cx="20" cy="20" r="3.5"/><path d="M22.5 17.5L30 10M17.5 17.5L10 10M22.5 22.5L30 30M17.5 22.5L10 30"/>'
               '<circle cx="31" cy="9" r="2.6"/><circle cx="9" cy="9" r="2.6"/><circle cx="31" cy="31" r="2.6"/><circle cx="9" cy="31" r="2.6"/>',
        "vpn": '<rect x="11" y="19" width="18" height="13" rx="2.5"/><path d="M15 19v-4.5a5 5 0 0 1 10 0V19"/><circle cx="20" cy="25.5" r="1.8" fill="#fff" stroke="none"/><path d="M20 27v2.5"/>',
        "cgw": '<rect x="6" y="16" width="28" height="12" rx="2.5"/><path d="M12 22h.01M17 22h.01M22 22h.01"/><path d="M12 16V9M28 16V9"/><circle cx="12" cy="8" r="1.6"/><circle cx="28" cy="8" r="1.6"/><path d="M12 28v4M28 28v4"/>',
        "server": '<rect x="8" y="8" width="24" height="10" rx="2"/><rect x="8" y="22" width="24" height="10" rx="2"/><path d="M13 13h.01M13 27h.01M19 13h8M19 27h8"/>',
        "ec2": '<rect x="12" y="12" width="16" height="16" rx="2"/><rect x="16.5" y="16.5" width="7" height="7" rx="1"/><path d="M16 12V7M20 12V7M24 12V7M16 33v-5M20 33v-5M24 33v-5M12 16H7M12 20H7M12 24H7M33 16h-5M33 20h-5M33 24h-5"/>',
        "rt": '<rect x="7" y="9" width="26" height="22" rx="2"/><path d="M7 16.5h26M7 24h26M20 16.5V31"/>',
        "dx": '<circle cx="9" cy="20" r="3.5"/><circle cx="31" cy="20" r="3.5"/><path d="M12.5 20h15M16 14l-3 6 3 6M24 14l3 6-3 6"/>',
        "rin": '<circle cx="21" cy="20" r="11"/><path d="M3 20h12M11.5 16.5L15 20l-3.5 3.5"/><circle cx="23" cy="20" r="2.2" fill="#fff" stroke="none"/>',
        "rout": '<circle cx="19" cy="20" r="11"/><path d="M25 20h12M33.5 16.5L37 20l-3.5 3.5"/><circle cx="17" cy="20" r="2.2" fill="#fff" stroke="none"/>',
        "zone": '<circle cx="20" cy="20" r="12"/><path d="M8 20h24M20 8c-5 4-5 20 0 24M20 8c5 4 5 20 0 24"/>',
        "dc": '<rect x="10" y="7" width="20" height="26" rx="1.5"/><path d="M15 12h2M23 12h2M15 18h2M23 18h2M15 24h2M23 24h2M18 33v-5h4v5"/>',
        "internet": cloud,
    }[kind]


def icon_svg(kind, x, y, size, colour, rounded=True):
    scale = size / 40
    return (
        f'<g transform="translate({x},{y}) scale({scale})">'
        f'<rect width="40" height="40" rx="5" fill="{colour}"/>'
        f'<g fill="none" stroke="#fff" stroke-width="2.1" stroke-linecap="round" stroke-linejoin="round">{glyph(kind)}</g></g>'
    )


def route53_label(kind):  # draws "53" on the plain Route 53 style icons
    return ""


# ----------------------------------------------------------------------------- SVG
def style_for(kind):
    return {
        "main": ('#232F3E', 2.5, ""),
        "lan": ('#6B7785', 1.8, ""),
        TUN: ('#ED7100', 2.6, ""),
        "alt": ('#8A94A0', 2.0, ' stroke-dasharray="8 5"'),
    }[kind]


def path_d(pts):
    return " ".join(f"{'M' if i == 0 else 'L'}{x},{y}" for i, (x, y) in enumerate(pts))


def svg():
    o = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" font-family="Liberation Sans, Arial, Helvetica, sans-serif">',
        '<defs>',
    ]
    for name, colour in (("a-main", "#232F3E"), ("a-lan", "#6B7785"), ("a-tun", "#ED7100"), ("a-alt", "#8A94A0")):
        o.append(f'<marker id="{name}" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" fill="{colour}"/></marker>')
    o += ['</defs>', f'<rect width="{W}" height="{H}" fill="#ffffff"/>',
          '<text x="20" y="34" font-size="22" font-weight="bold" fill="#232F3E">Hybrid Cloud Connectivity: Transit Gateway and Site-to-Site VPN</text>',
          '<text x="20" y="56" font-size="13" fill="#687078">On-premises data center + Transit Gateway hub + Dev, Staging, Prod and Shared services VPCs + Route 53 Resolver split-horizon DNS</text>']

    for gid, label, x, y, w, h, kind in GROUPS:
        if kind == "cloud":
            o.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="6" fill="none" stroke="#232F3E" stroke-width="2"/>')
            o.append(f'<text x="{x + 12}" y="{y + 22}" font-size="15" font-weight="bold" fill="#232F3E">{esc(label)}</text>')
        elif kind == "onprem":
            o.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="6" fill="#F7F9FA" stroke="#5A6C86" stroke-width="2" stroke-dasharray="9 5"/>')
            o.append(icon_svg("dc", x + 8, y + 6, 26, "#5A6C86"))
            o.append(f'<text x="{x + 42}" y="{y + 24}" font-size="14" font-weight="bold" fill="#232F3E">{esc(label)}</text>')
        elif kind == "vpc":
            o.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="6" fill="#ffffff" stroke="{NET}" stroke-width="2"/>')
            o.append(icon_svg("vpc", x + 8, y + 5, 24, NET))
            o.append(f'<text x="{x + 40}" y="{y + 22}" font-size="13.5" font-weight="bold" fill="#232F3E">{esc(label)}</text>')
        elif kind == "subnet":
            o.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="4" fill="#E9F3FA" stroke="#147EBA" stroke-width="1.3"/>')
            o.append(f'<text x="{x + 10}" y="{y + 17}" font-size="11.5" fill="#147EBA">{esc(label)}</text>')
        else:
            o.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="8" fill="#F7F9FA" stroke="#8C98A4" stroke-width="1.3" stroke-dasharray="7 5"/>')
            o.append(f'<text x="{x + 12}" y="{y + 22}" font-size="13" font-weight="bold" fill="#545B64">{esc(label)}</text>')

    for e in EDGES:
        colour, width, dash = style_for(e["kind"])
        marker = {"main": "a-main", "lan": "a-lan", TUN: "a-tun", "alt": "a-alt"}[e["kind"]]
        ends = ""
        if e["arrow"] in ("end", "both"):
            ends += f' marker-end="url(#{marker})"'
        if e["arrow"] == "both":
            ends += f' marker-start="url(#{marker})"'
        o.append(f'<path d="{path_d(e["pts"])}" fill="none" stroke="{colour}" stroke-width="{width}"{dash}{ends} stroke-linejoin="round"/>')

    # internet cloud sits on top of the tunnel lines
    ix, iy = INTERNET
    o.append(f'<rect x="{ix - 36}" y="{iy - 36}" width="72" height="72" fill="#ffffff"/>')
    o.append(icon_svg("internet", ix - 22, iy - 22, 44, "#5A6C86"))
    o.append(f'<text x="{ix}" y="{iy + 44}" font-size="11.5" font-weight="bold" fill="#232F3E" text-anchor="middle">Internet</text>')

    for text, x, y, a in EDGE_TEXTS:
        w = len(text) * 5.7 + 8
        left = {"middle": x - w / 2, "start": x - 3, "end": x - w + 3}[a]
        o.append(f'<rect x="{left}" y="{y - 12}" width="{w}" height="16" fill="#ffffff" fill-opacity="0.92"/>')
        o.append(f'<text x="{x}" y="{y}" font-size="11" fill="#545B64" text-anchor="{a}">{esc(text)}</text>')
    for text, x, y in NOTES:
        o.append(f'<text x="{x}" y="{y}" font-size="11" font-style="italic" fill="#687078">{esc(text)}</text>')

    for nid, (cx, cy, name, sub, colour, ic, _d, w) in NODES.items():
        x, y, _w, h = box(nid)
        o.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="7" fill="#ffffff" stroke="#9AA5B1" stroke-width="1.5"/>')
        o.append(icon_svg(ic, x + 8, cy - 17, 34, colour))
        subs = lines_of(sub)
        top = cy - (3 if len(subs) == 1 else 15)
        o.append(f'<text x="{x + 49}" y="{top}" font-size="12.5" font-weight="bold" fill="#232F3E">{esc(name)}</text>')
        for i, s in enumerate(subs):
            o.append(f'<text x="{x + 49}" y="{top + 16 + i * 13}" font-size="10.5" fill="#687078">{esc(s)}</text>')

    for label, bx, by, colour in BADGES:
        o.append(f'<circle cx="{bx}" cy="{by}" r="11" fill="{colour}" stroke="#ffffff" stroke-width="2"/>')
        o.append(f'<text x="{bx}" y="{by + 4}" font-size="11" font-weight="bold" fill="#ffffff" text-anchor="middle">{label}</text>')

    # bottom boxes
    lx, lw = BOXES["legend"]
    o.append(f'<rect x="{lx}" y="{BOX_Y}" width="{lw}" height="{BOX_H}" rx="8" fill="#ffffff" stroke="#9AA5B1"/>')
    o.append(f'<text x="{lx + 12}" y="{BOX_Y + 22}" font-size="13" font-weight="bold" fill="#232F3E">Traffic flow</text>')
    for i, (badge, line) in enumerate(LEGEND, 1):
        y = BOX_Y + 22 + i * 17
        if badge:
            colour = NET if badge in "AB" else GENERIC
            o.append(f'<circle cx="{lx + 20}" cy="{y - 4}" r="8" fill="{colour}"/>')
            o.append(f'<text x="{lx + 20}" y="{y}" font-size="9.5" font-weight="bold" fill="#ffffff" text-anchor="middle">{badge}</text>')
        o.append(f'<text x="{lx + 36}" y="{y}" font-size="11" fill="#232F3E">{esc(line)}</text>')
    yk = BOX_Y + BOX_H - 14
    o.append(f'<line x1="{lx + 12}" y1="{yk - 4}" x2="{lx + 44}" y2="{yk - 4}" stroke="#ED7100" stroke-width="2.6"/>')
    o.append(f'<text x="{lx + 52}" y="{yk}" font-size="11" fill="#545B64">VPN tunnels</text>')
    o.append(f'<line x1="{lx + 150}" y1="{yk - 4}" x2="{lx + 182}" y2="{yk - 4}" stroke="#8A94A0" stroke-width="2" stroke-dasharray="8 5"/>')
    o.append(f'<text x="{lx + 190}" y="{yk}" font-size="11" fill="#545B64">optional Direct Connect</text>')

    cx0, cw = BOXES["cidr"]
    o.append(f'<rect x="{cx0}" y="{BOX_Y}" width="{cw}" height="{BOX_H}" rx="8" fill="#ffffff" stroke="#9AA5B1"/>')
    o.append(f'<text x="{cx0 + 12}" y="{BOX_Y + 22}" font-size="13" font-weight="bold" fill="#232F3E">Address plan (no overlaps) and routing</text>')
    for i, (a, b) in enumerate(CIDR_ROWS, 1):
        y = BOX_Y + 24 + i * 24
        if i % 2 == 0:
            o.append(f'<rect x="{cx0 + 8}" y="{y - 16}" width="{cw - 16}" height="22" fill="#F3F5F7"/>')
        o.append(f'<text x="{cx0 + 16}" y="{y}" font-size="12" fill="#545B64">{esc(a)}</text>')
        o.append(f'<text x="{cx0 + 190}" y="{y}" font-size="12" font-weight="bold" fill="#232F3E">{esc(b)}</text>')

    vx, vw = BOXES["vs"]
    o.append(f'<rect x="{vx}" y="{BOX_Y}" width="{vw}" height="{BOX_H}" rx="8" fill="#ffffff" stroke="#9AA5B1"/>')
    o.append(f'<text x="{vx + 12}" y="{BOX_Y + 22}" font-size="13" font-weight="bold" fill="#232F3E">VPN or Direct Connect?</text>')
    for col, (title, items) in enumerate(VS.items()):
        x = vx + 14 + col * 300
        o.append(f'<text x="{x}" y="{BOX_Y + 50}" font-size="12.5" font-weight="bold" fill="{NET}">{esc(title)}</text>')
        for i, item in enumerate(items):
            o.append(f'<circle cx="{x + 4}" cy="{BOX_Y + 66 + i * 21}" r="2.3" fill="#545B64"/>')
            o.append(f'<text x="{x + 14}" y="{BOX_Y + 70 + i * 21}" font-size="11" fill="#232F3E">{esc(item)}</text>')
    o.append(f'<text x="{vx + 14}" y="{BOX_Y + 176}" font-size="11" font-style="italic" fill="#545B64">Start with the VPN. Add Direct Connect for steady high-volume or latency-sensitive</text>')
    o.append(f'<text x="{vx + 14}" y="{BOX_Y + 192}" font-size="11" font-style="italic" fill="#545B64">traffic, and keep the VPN as an encrypted backup path.</text>')
    o.append("</svg>")
    return "\n".join(o)


# ----------------------------------------------------------------------------- draw.io
def drawio():
    c = []
    geo = lambda x, y, w, h: f'<mxGeometry x="{x}" y="{y}" width="{w}" height="{h}" as="geometry"/>'
    base = "points=[[0,0],[0.25,0],[0.5,0],[0.75,0],[1,0],[1,0.25],[1,0.5],[1,0.75],[1,1],[0.75,1],[0.5,1],[0.25,1],[0,1],[0,0.75],[0,0.5],[0,0.25]];outlineConnect=0;gradientColor=none;html=1;whiteSpace=wrap;fontSize=12;fontStyle=0;container=0;pointerEvents=0;collapsible=0;recursiveResize=0;shape=mxgraph.aws4.group;verticalAlign=top;align=left;spacingLeft=30;"
    styles = {
        "cloud": base + "grIcon=mxgraph.aws4.group_aws_cloud_alt;strokeColor=#232F3E;fillColor=none;fontColor=#232F3E;fontStyle=1;fontSize=14;",
        "onprem": base + "grIcon=mxgraph.aws4.group_corporate_data_center;strokeColor=#5A6C86;fillColor=#F7F9FA;fontColor=#232F3E;dashed=1;fontStyle=1;fontSize=13;",
        "vpc": base + "grIcon=mxgraph.aws4.group_vpc2;strokeColor=#8C4FFF;fillColor=none;fontColor=#232F3E;fontStyle=1;",
        "subnet": base + "grIcon=mxgraph.aws4.group_security_group;grStroke=0;strokeColor=#147EBA;fillColor=#E9F3FA;fontColor=#147EBA;fontSize=11;spacingLeft=10;",
        "zone": "rounded=1;arcSize=2;whiteSpace=wrap;html=1;fillColor=#F7F9FA;strokeColor=#8C98A4;dashed=1;dashPattern=7 5;verticalAlign=top;align=left;spacingLeft=12;spacingTop=2;fontStyle=1;fontSize=13;fontColor=#545B64;",
    }
    for gid, label, x, y, w, h, kind in GROUPS:
        c.append(f'<mxCell id="{gid}" value="{esc(label)}" style="{styles[kind]}" vertex="1" parent="1">{geo(x, y, w, h)}</mxCell>')
    ix, iy = INTERNET
    c.append(f'<mxCell id="internet" value="Internet" style="sketch=0;outlineConnect=0;fontColor=#232F3E;fillColor=#5A6C86;strokeColor=#ffffff;dashed=0;verticalLabelPosition=bottom;verticalAlign=top;align=center;html=1;fontSize=12;fontStyle=1;aspect=fixed;shape=mxgraph.aws4.resourceIcon;resIcon=mxgraph.aws4.internet;" vertex="1" parent="1">{geo(ix - 22, iy - 22, 44, 44)}</mxCell>')
    for nid, (cx, cy, name, sub, colour, _g, icon, w) in NODES.items():
        x, y, _w, h = box(nid)
        subs = "&lt;br&gt;".join(esc(s) for s in lines_of(sub))
        v = f'&lt;b&gt;{esc(name)}&lt;/b&gt;&lt;br&gt;&lt;font style=&quot;font-size:10px&quot; color=&quot;#687078&quot;&gt;{subs}&lt;/font&gt;'
        c.append(f'<mxCell id="{nid}" value="{v}" style="rounded=1;arcSize=12;whiteSpace=wrap;html=1;align=left;verticalAlign=middle;spacingLeft=46;fillColor=#FFFFFF;strokeColor=#9AA5B1;strokeWidth=1.5;fontSize=12;fontColor=#232F3E;" vertex="1" parent="1">{geo(x, y, w, h)}</mxCell>')
        c.append(f'<mxCell id="{nid}_icon" value="" style="sketch=0;outlineConnect=0;fontColor=#232F3E;fillColor={colour};strokeColor=#ffffff;dashed=0;html=1;aspect=fixed;shape=mxgraph.aws4.resourceIcon;resIcon={icon};" vertex="1" parent="{nid}">{geo(8, h / 2 - 17, 34, 34)}</mxCell>')
    sides = {"l": (0, .5), "r": (1, .5), "t": (.5, 0), "b": (.5, 1)}
    looks = {
        "main": "strokeColor=#232F3E;strokeWidth=2.5;",
        "lan": "strokeColor=#6B7785;strokeWidth=1.8;",
        TUN: "strokeColor=#ED7100;strokeWidth=2.6;",
        "alt": "strokeColor=#8A94A0;strokeWidth=2;dashed=1;dashPattern=8 5;",
    }
    for i, e in enumerate(EDGES, 1):
        arrows = {"end": "endArrow=block;endFill=1;startArrow=none;", "both": "endArrow=block;endFill=1;startArrow=block;startFill=1;", "none": "endArrow=none;startArrow=none;"}[e["arrow"]]
        pts = e["pts"]
        attrs = ""
        extra = ""
        if e.get("src"):
            attrs += f' source="{e["src"][0]}"'
            ex, ey = sides[e["src"][1]]
            extra += f"exitX={ex};exitY={ey};exitDx=0;exitDy=0;"
        if e.get("dst"):
            attrs += f' target="{e["dst"][0]}"'
            nx, ny = sides[e["dst"][1]]
            extra += f"entryX={nx};entryY={ny};entryDx=0;entryDy=0;"
        waypoints = "".join(f'<mxPoint x="{x}" y="{y}"/>' for x, y in pts[1:-1])
        geom = (f'<mxGeometry relative="1" as="geometry"><mxPoint x="{pts[0][0]}" y="{pts[0][1]}" as="sourcePoint"/>'
                f'<mxPoint x="{pts[-1][0]}" y="{pts[-1][1]}" as="targetPoint"/>'
                + (f'<Array as="points">{waypoints}</Array>' if waypoints else "") + '</mxGeometry>')
        c.append(f'<mxCell id="edge{i}" value="" style="html=1;rounded=0;{arrows}{looks[e["kind"]]}{extra}" edge="1" parent="1"{attrs}>{geom}</mxCell>')
    for i, (text, x, y, a) in enumerate(EDGE_TEXTS, 1):
        w = int(len(text) * 6 + 10)
        left = {"middle": x - w / 2, "start": x - 3, "end": x - w + 3}[a]
        c.append(f'<mxCell id="label{i}" value="{esc(text)}" style="text;html=1;align=center;verticalAlign=middle;fontSize=11;fontColor=#545B64;" vertex="1" parent="1">{geo(left, y - 14, w, 18)}</mxCell>')
    for i, (text, x, y) in enumerate(NOTES, 1):
        c.append(f'<mxCell id="note{i}" value="{esc(text)}" style="text;html=1;align=left;verticalAlign=middle;fontSize=11;fontStyle=2;fontColor=#687078;" vertex="1" parent="1">{geo(x - 3, y - 14, 560, 18)}</mxCell>')
    for i, (label, bx, by, colour) in enumerate(BADGES, 1):
        c.append(f'<mxCell id="badge{i}" value="{label}" style="ellipse;whiteSpace=wrap;html=1;aspect=fixed;fillColor={colour};strokeColor=#ffffff;strokeWidth=2;fontColor=#ffffff;fontStyle=1;fontSize=11;" vertex="1" parent="1">{geo(bx - 11, by - 11, 22, 22)}</mxCell>')

    panel = "rounded=1;arcSize=3;whiteSpace=wrap;html=1;align=left;verticalAlign=top;spacingLeft=12;spacingTop=6;fillColor=#FFFFFF;strokeColor=#9AA5B1;fontSize=11;fontColor=#232F3E;"
    lx, lw = BOXES["legend"]
    legend = "&lt;b&gt;Traffic flow&lt;/b&gt;&lt;br&gt;" + "&lt;br&gt;".join((f"{b}. " if b else "&amp;nbsp;&amp;nbsp;&amp;nbsp;&amp;nbsp;") + esc(t.strip()) for b, t in LEGEND)
    legend += "&lt;br&gt;&lt;br&gt;&lt;i&gt;Orange: VPN tunnels. Dashed grey: optional Direct Connect.&lt;/i&gt;"
    c.append(f'<mxCell id="legend" value="{legend}" style="{panel}" vertex="1" parent="1">{geo(lx, BOX_Y, lw, BOX_H)}</mxCell>')
    cx0, cw = BOXES["cidr"]
    cidr = "&lt;b&gt;Address plan (no overlaps) and routing&lt;/b&gt;&lt;br&gt;&lt;br&gt;" + "&lt;br&gt;".join(f"{esc(a)}: &lt;b&gt;{esc(b)}&lt;/b&gt;" for a, b in CIDR_ROWS)
    c.append(f'<mxCell id="cidr" value="{cidr}" style="{panel}" vertex="1" parent="1">{geo(cx0, BOX_Y, cw, BOX_H)}</mxCell>')
    vx, vw = BOXES["vs"]
    vs = "&lt;b&gt;VPN or Direct Connect?&lt;/b&gt;&lt;br&gt;&lt;br&gt;"
    for title, items in VS.items():
        vs += f"&lt;b&gt;{esc(title)}&lt;/b&gt;&lt;br&gt;" + "&lt;br&gt;".join("- " + esc(i) for i in items) + "&lt;br&gt;&lt;br&gt;"
    vs += "&lt;i&gt;Start with the VPN. Add Direct Connect for steady high-volume or latency-sensitive traffic, and keep the VPN as an encrypted backup.&lt;/i&gt;"
    c.append(f'<mxCell id="vs" value="{vs}" style="{panel}" vertex="1" parent="1">{geo(vx, BOX_Y, vw, BOX_H)}</mxCell>')
    c.append('<mxCell id="title" value="&lt;b&gt;&lt;font style=&quot;font-size:22px&quot;&gt;Hybrid Cloud Connectivity: Transit Gateway and Site-to-Site VPN&lt;/font&gt;&lt;/b&gt;&lt;br&gt;&lt;font color=&quot;#687078&quot; style=&quot;font-size:13px&quot;&gt;On-premises data center + Transit Gateway hub + Dev, Staging, Prod and Shared services VPCs + Route 53 Resolver split-horizon DNS&lt;/font&gt;" style="text;html=1;align=left;verticalAlign=top;" vertex="1" parent="1">' + geo(20, 12, 1100, 52) + '</mxCell>')
    body = "\n        ".join(c)
    return ('<mxfile host="app.diagrams.net" agent="generate_diagram.py" version="24.0.0">\n  <diagram id="architecture" name="Architecture">\n'
            f'    <mxGraphModel dx="{W}" dy="{H}" grid="1" gridSize="10" guides="1" tooltips="1" connect="1" arrows="1" fold="1" page="1" pageScale="1" pageWidth="{W}" pageHeight="{H}" math="0" shadow="0">\n'
            f'      <root>\n        <mxCell id="0"/>\n        <mxCell id="1" parent="0"/>\n        {body}\n      </root>\n    </mxGraphModel>\n  </diagram>\n</mxfile>\n')


def main():
    open(os.path.join(OUT, "architecture.svg"), "w", encoding="utf-8").write(svg())
    open(os.path.join(OUT, "architecture.drawio"), "w", encoding="utf-8").write(drawio())
    conv = shutil.which("rsvg-convert")
    if conv:
        subprocess.run([conv, "-z", "2", "-o", os.path.join(OUT, "architecture.png"), os.path.join(OUT, "architecture.svg")], check=True)
    print("done")


if __name__ == "__main__":
    main()
