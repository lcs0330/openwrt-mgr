"""Configuration backup and restore via LuCI fs.readfile/fs.writefile."""
import json
from typing import Any, Dict, List

from fastapi import APIRouter, HTTPException

from core import db
from core.crypto import decrypt
from core.luci import LuciRouter, LuciError

router = APIRouter(prefix="/api/backup", tags=["backup"])

CONFIG_FILES = ["network", "wireless", "dhcp", "system", "firewall", "dropbear"]

# Only restore sections that are safe to change; excludes credentials admin.
RESTORE_FILES = ["network", "wireless", "dhcp", "system", "firewall"]


def _client(device: Dict[str, Any]) -> LuciRouter:
    return LuciRouter(
        device["host"], device["username"], decrypt(device.get("password_enc", "")),
        device["port"], bool(device["use_https"]),
    )


@router.get("/{device_id}/export")
async def export_config(device_id: int) -> Dict[str, Any]:
    device = db.get_device(device_id)
    if not device:
        raise HTTPException(404, "设备不存在")
    client = _client(device)
    bundle: Dict[str, str] = {}
    errors: Dict[str, str] = {}
    for config in CONFIG_FILES:
        try:
            content = await client.read_file(f"/etc/config/{config}")
            if content:
                bundle[config] = content
        except LuciError as exc:
            errors[config] = str(exc)
    return {
        "ok": bool(bundle),
        "device": device["name"],
        "format": "uci-json",
        "files": bundle,
        "errors": errors,
    }


@router.post("/{device_id}/import")
async def import_config(device_id: int, payload: Dict[str, Any]) -> Dict[str, Any]:
    device = db.get_device(device_id)
    if not device:
        raise HTTPException(404, "设备不存在")
    files = payload.get("files")
    if not isinstance(files, dict):
        raise HTTPException(400, "files 必须是配置文件名到内容的映射")
    client = _client(device)
    applied: List[str] = []
    errors: Dict[str, str] = {}
    for name, content in files.items():
        if name not in RESTORE_FILES or not isinstance(content, str):
            errors[name] = "不支持或内容无效"
            continue
        try:
            await client.write_file(f"/etc/config/{name}", content)
            applied.append(name)
        except LuciError as exc:
            errors[name] = str(exc)
    return {"ok": bool(applied), "applied": applied, "errors": errors,
            "note": "恢复配置后建议重启路由器使配置生效"}
