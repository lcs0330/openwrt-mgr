"""LAN discovery: sweep a subnet with TCP probes, then fingerprint LuCI.

Strategy: for each host, probe common OpenWrt ports (80/443/22). A host is a
router candidate if a web service answers and the LuCI login endpoint exists.
Uses asyncio with a bounded semaphore; no external scanner dependency.
"""
import asyncio
import ipaddress
import socket
from typing import Any, Dict, List

import httpx

from .config import SCAN_TIMEOUT, SCAN_WORKERS

COMMON_PORTS = (80, 443, 8080)


def _local_subnets() -> List[str]:
    """Best-effort detection of private LANs from local interfaces."""
    subnets = set()
    try:
        import netifaces  # type: ignore
        for iface in netifaces.interfaces():
            for addr in netifaces.ifaddresses(iface).get(netifaces.AF_INET, []):
                ip = addr.get("addr", "")
                mask = addr.get("netmask", "")
                if ip.startswith(("192.168.", "10.", "172.")) and mask:
                    net = ipaddress.IPv4Network(f"{ip}/{mask}", strict=False)
                    subnets.add(str(net))
    except ImportError:
        pass
    if not subnets:
        subnets.add("192.168.1.0/24")
    return sorted(subnets)


async def _probe_port(host: str, port: int, timeout: float) -> bool:
    try:
        _, writer = await asyncio.wait_for(
            asyncio.open_connection(host, port), timeout=timeout
        )
        writer.close()
        await writer.wait_closed()
        return True
    except (OSError, asyncio.TimeoutError):
        return False


async def _fingerprint(host: str, port: int, use_https: bool) -> Dict[str, Any]:
    """Fingerprint an OpenWrt host: prefer ubus gateway, fall back to legacy RPC."""
    scheme = "https" if use_https else "http"
    base = f"{scheme}://{host}:{port}"
    ubus_payload = {
        "jsonrpc": "2.0", "id": 1, "method": "call",
        "params": ["0" * 32, "session", "login",
                   {"username": "__probe__", "password": "__probe__"}],
    }
    probes = [
        (f"{base}/ubus", ubus_payload, "ubus"),
        (f"{base}/cgi-bin/luci/rpc/auth",
         {"method": "login", "params": ["__probe__", "__probe__"]}, "rpc"),
    ]
    try:
        async with httpx.AsyncClient(verify=False, timeout=3.0) as client:
            for url, payload, backend in probes:
                try:
                    resp = await client.post(url, json=payload)
                    # 200 with JSON body (even an auth error) means the endpoint
                    # exists and is a router management API.
                    if resp.status_code == 200:
                        return {"is_luci": True, "port": port,
                                "use_https": use_https, "backend": backend}
                except Exception:
                    continue
    except Exception:
        pass
    return {"is_luci": False, "port": port, "use_https": use_https}


async def scan_subnet(subnet: str,
                      on_progress=None) -> List[Dict[str, Any]]:
    """Scan a CIDR subnet; return hosts that expose a LuCI endpoint."""
    try:
        network = ipaddress.ip_network(subnet, strict=False)
    except ValueError as exc:
        raise ValueError(f"无效网段: {subnet}") from exc
    if network.num_addresses > 4096:
        raise ValueError("网段过大，请使用 /24 或更小的网段")

    hosts = [str(h) for h in network.hosts()]
    sem = asyncio.Semaphore(SCAN_WORKERS)
    found: List[Dict[str, Any]] = []
    done = 0

    async def check(host: str) -> None:
        nonlocal done
        async with sem:
            for port in COMMON_PORTS:
                use_https = port == 443
                if await _probe_port(host, port, SCAN_TIMEOUT):
                    fp = await _fingerprint(host, port, use_https)
                    if fp["is_luci"]:
                        found.append({
                            "host": host,
                            "port": port,
                            "use_https": use_https,
                            "name": host,
                        })
                    break
        done += 1
        if on_progress:
            on_progress(done, len(hosts))

    await asyncio.gather(*(check(h) for h in hosts))
    found.sort(key=lambda x: tuple(int(p) for p in x["host"].split(".")))
    return found


def suggest_subnet() -> str:
    subnets = _local_subnets()
    return subnets[0] if subnets else "192.168.1.0/24"
