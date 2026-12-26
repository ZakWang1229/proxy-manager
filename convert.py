"""Convert the subscription formats used on this machine to sing-box outbounds."""
import re

from urllib.request import Request, build_opener, ProxyHandler
import yaml


def fetch(source, root):
    if "file" in source:
        path = (root / source["file"]).resolve()
        if not path.is_relative_to(root.resolve()):
            raise ValueError("Invalid subscription path")
        data = path.read_bytes()
    else:
        req = Request(source["url"], headers={"User-Agent": "clash.meta/1.19.33"})
        with build_opener(ProxyHandler({})).open(req, timeout=15) as response:
            data = response.read(8_000_001)
    if len(data) > 8_000_000:
        raise ValueError("Subscription too large")
    doc = yaml.safe_load(data)
    return doc["proxies"] if isinstance(doc, dict) else doc


def convert(n, tag):
    kind = n["type"]
    out = dict(type=kind, tag=tag, server=n["server"], server_port=int(n["port"]))
    if kind in ("trojan", "anytls", "hysteria2"):
        out["password"] = str(n["password"])
    elif kind == "vmess":
        out.update(uuid=n["uuid"], security=n.get("cipher", "auto"), alter_id=n.get("alterId", 0))
    elif kind == "vless":
        out.update(uuid=n["uuid"], flow=n.get("flow", ""))
    else:
        raise ValueError("Unsupported protocol")
    if n.get("network") == "ws":
        ws = n.get("ws-opts", {})
        out["transport"] = dict(type="ws", path=ws.get("path", "/"), headers=ws.get("headers", {}))
    elif n.get("network", "tcp") != "tcp":
        raise ValueError("Unsupported transport")
    if n.get("tls") or kind in ("anytls", "trojan", "hysteria2"):
        tls = dict(enabled=True, server_name=n.get("sni") or n.get("servername") or n["server"],
                   insecure=bool(n.get("skip-cert-verify", False)))
        if n.get("client-fingerprint") and kind != "hysteria2":
            tls["utls"] = dict(enabled=True, fingerprint=n["client-fingerprint"])
        if n.get("alpn"):
            tls["alpn"] = n["alpn"]
        if "reality-opts" in n:
            r = n["reality-opts"]
            tls["reality"] = dict(enabled=True, public_key=r["public-key"], short_id=str(r.get("short-id", "")))
        out["tls"] = tls
    return out


def build(ports, providers, root, token, defaults):
    nodes, pools, incoming, groups, routes = {}, {}, [], [], []
    for port, spec in ports.items():
        group = spec["name"]
        if spec.get("direct"):
            incoming.append(dict(type="mixed", tag=str(port), listen="127.0.0.1", listen_port=int(port)))
            groups.append(dict(type="direct", tag=group))
            routes.append(dict(inbound=[str(port)], action="route", outbound=group))
            continue
        provider = spec["provider"]
        if provider not in pools:
            pools[provider] = []
            for n in fetch(providers[provider], root):
                name = n["name"]
                if re.search(r"剩余流量|套餐到期|过滤掉.*条线路|官网：|永久流量|^请充值$", name):
                    continue
                tag = name if name not in nodes else provider + "/" + name
                if tag in nodes:
                    raise ValueError("Duplicate node")
                nodes[tag] = convert(n, tag)
                pools[provider].append(tag)
        tags = pools[provider]
        if not tags:
            raise ValueError("No nodes")
        incoming.append(dict(type="mixed", tag=str(port), listen="127.0.0.1", listen_port=int(port)))
        if spec.get("auto"):
            first = defaults.get(group) or next((x for x in tags if x in defaults.values()), tags[0])
            ordered = [first] + [x for x in tags if x != first] if first in tags else tags
            groups.append(dict(type="urltest", tag=group, outbounds=ordered, interval="5m",
                               url="https://www.gstatic.com/generate_204"))
        else:
            default = defaults.get(group)
            groups.append(dict(type="selector", tag=group, outbounds=tags,
                               default=default if default in tags else tags[0]))
        routes.append(dict(inbound=[str(port)], action="route", outbound=group))
    return dict(log={"level":"warn"}, inbounds=incoming, outbounds=groups+list(nodes.values()),
                route=dict(rules=routes, final=groups[0]["tag"]),
                experimental=dict(cache_file=dict(enabled=True),
                                  clash_api=dict(external_controller="127.0.0.1:19091", secret=token)))

