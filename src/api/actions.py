"""Quick actions and batch operations."""
import asyncio
from typing import Any, Dict, List

from fastapi import APIRouter, HTTPException

from core import db
from core.crypto import decrypt
from core.luci import LuciRouter, LuciError
from core.models import BatchRequest
from core.ssh import run_command

router = APIRouter(prefix="/api/actions", tags=["actions"])


def _client(device: Dict[str, Any]) -> LuciRouter:
    return LuciRouter(
        device["host"], device["username"], decrypt(device.get("password_enc", "")),
        device["port"], bool(device["use_https"]),
    )


async def _execute(device: Dict[str, Any], action: str) -> Dict[str, Any]:
    client = _client(device)
    result: Dict[str, Any] = {
        "id": device["id"], "name": device["name"], "action": action, "ok": False
    }
    try:
        if action == "reboot":
            data = await client.reboot()
        elif action == "restart_network":
            data = await client.restart_network()
        elif action == "wifi_on":
            data = await client.set_wifi_enabled(True)
        elif action == "wifi_off":
            data = await client.set_wifi_enabled(False)
        else:
            data = None
            result["error"] = "未知操作"
            return result
        result["ok"] = True
        result["data"] = data
    except LuciError as exc:
        # Fallback: LuCI method unavailable -> try SSH command.
        password = decrypt(device.get("password_enc", ""))
        if password:
            cmd_map = {
                "reboot": "reboot",
                "restart_network": "/etc/init.d/network restart",
                "wifi_on": "wifi up",
                "wifi_off": "wifi down",
            }
            try:
                out = await asyncio.to_thread(
                    run_command, device["host"], device.get("ssh_port", 22),
                    device["username"], password, cmd_map[action]
                )
                result["ok"] = True
                result["data"] = out
                result["via"] = "ssh"
            except Exception as ssh_exc:
                result["error"] = f"LuCI: {exc}; SSH: {ssh_exc}"
        else:
            result["error"] = str(exc)
    return result


@router.post("/{device_id}")
async def act(device_id: int, payload: Dict[str, Any]) -> Dict[str, Any]:
    action = payload.get("action", "")
    if action not in ("reboot", "restart_network", "wifi_on", "wifi_off"):
        raise HTTPException(400, "不支持的操作")
    device = db.get_device(device_id)
    if not device:
        raise HTTPException(404, "设备不存在")
    return await _execute(device, action)


@router.post("/batch")
async def batch(payload: BatchRequest) -> List[Dict[str, Any]]:
    devices = []
    for device_id in payload.ids:
        device = db.get_device(device_id)
        if device:
            devices.append(device)
    if not devices:
        raise HTTPException(404, "没有有效设备")
    return await asyncio.gather(*(_execute(d, payload.action) for d in devices))
