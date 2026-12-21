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


def _mask_to_prefix(mask_hex: str) -> int:
    """Convert /proc/net/route netmask (little-endian hex) to prefix length."""
    try:
        mask = int(mask_hex, 16)
        # Kernel stores the netmask in host byte order; byteswap to network order.
        mask = socket.ntohl(mask & 0xFFFFFFFF)
        return int(mask).bit_count()
    except (ValueError, TypeError):
        return 24


def _local_subnets() -> List[str]:
    """Best-effort detection of private LANs, pure stdlib (no netifaces/gcc)."""
    subnets = set()

    # Preferred: parse the kernel routing table (always present in a container).
    try:
        with open("/proc/net/route", "r", encoding="utf-8") as f:
            next(f, None)  # header
            for line in f:
                parts = line.split()
                if len(parts) < 4 or parts[1] == "00000000":
                    continue  # skip default routes
                # /proc/net/route stores address little-endian in hex.
                addr = socket.inet_ntoa(bytes.fromhex(parts[1])[::-1])
                prefix = _mask_to_prefix(parts[7])
                if addr.startswith(("192.168.", "10.", "172.")):
                    subnets.add(str(ipaddress.IPv4Network(
                        f"{addr}/{prefix}", strict=False)))
    except (OSError, ValueError):
        pass

    # Fallback: derive local IP via a UDP socket (no packets actually sent).
    if not subnets:
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.connect(("192.168.1.1", 80))
            local_ip = s.getsockname()[0]
            s.close()
            if local_ip.startswith(("192.168.", "10.", "172.")):
                subnets.add(str(ipaddress.IPv4Network(
                    f"{local_ip}/24", strict=False)))
        except OSError:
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
