"""Status monitoring endpoints: per-device and fleet overview."""
import asyncio
from typing import Any, Dict, List

from fastapi import APIRouter, HTTPException

from core import db
from core.crypto import decrypt
from core.luci import LuciRouter, LuciError

router = APIRouter(prefix="/api/monitor", tags=["monitor"])


def _client(device: Dict[str, Any]) -> LuciRouter:
    return LuciRouter(
        device["host"], device["username"], decrypt(device.get("password_enc", "")),
        device["port"], bool(device["use_https"]),
    )


@router.get("/{device_id}")
async def device_status(device_id: int) -> Dict[str, Any]:
    device = db.get_device(device_id)
    if not device:
        raise HTTPException(404, "设备不存在")
    client = _client(device)
    try:
        info = await client.sysinfo()
        devices = await client.net_devices()
        return {
            "ok": True,
            "id": device_id,
            "name": device["name"],
            "host": device["host"],
            "sysinfo": info,
            "net_devices": devices,
        }
    except LuciError as exc:
        return {"ok": False, "id": device_id, "error": str(exc)}


@router.get("")
async def fleet_status() -> List[Dict[str, Any]]:
    devices = db.list_devices()

    async def one(device: Dict[str, Any]) -> Dict[str, Any]:
        base = {"id": device["id"], "name": device["name"], "host": device["host"]}
        try:
            info = await _client(device).sysinfo()
            base.update({
                "status": "online",
                "hostname": info.get("hostname", ""),
                "model": info.get("model", ""),
                "version": info.get("version", ""),
                "uptime": info.get("uptime", 0),
                "loadavg": info.get("loadavg", []),
                "memory": info.get("memory", {}),
            })
        except Exception as exc:
            base.update({"status": "offline", "error": str(exc)})
        return base

    return await asyncio.gather(*(one(d) for d in devices))


@router.get("/{device_id}/traffic")
async def traffic(device_id: int) -> Dict[str, Any]:
    device = db.get_device(device_id)
    if not device:
        raise HTTPException(404, "设备不存在")
    client = _client(device)
    try:
        devices = await client.net_devices()
        rows = []
        for item in devices:
            if not isinstance(item, dict):
                continue
            rows.append({
                "name": item.get("name", ""),
                "rx_bytes": item.get("rx_bytes", 0),
                "tx_bytes": item.get("tx_bytes", 0),
                "up": bool(item.get("up", False)),
            })
        return {"ok": True, "interfaces": rows}
    except LuciError as exc:
        return {"ok": False, "error": str(exc)}


@router.get("/{device_id}/clients")
async def clients(device_id: int) -> Dict[str, Any]:
    """Lease clients from DHCP config plus conntrack count."""
    device = db.get_device(device_id)
    if not device:
        raise HTTPException(404, "设备不存在")
    client = _client(device)
    try:
        dhcp = await client.uci_get_all("dhcp")
        leases: List[Dict[str, Any]] = []
        for section, values in dhcp.items():
            if isinstance(values, dict) and values.get(".type") == "host":
                leases.append({
                    "name": values.get("name", ""),
                    "mac": values.get("mac", ""),
                    "ip": values.get("ip", ""),
                })
        conntrack = await client.net_conntrack()
        return {"ok": True, "leases": leases, "conntrack": conntrack}
    except LuciError as exc:
        return {"ok": False, "error": str(exc)}
