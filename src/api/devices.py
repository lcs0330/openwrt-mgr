"""Device CRUD, connection test and LAN discovery endpoints."""
from typing import Any, Dict, List

from fastapi import APIRouter, HTTPException

from core import db
from core.crypto import decrypt, encrypt
from core.discovery import scan_subnet, suggest_subnet
from core.luci import LuciRouter, LuciError
from core.models import DeviceCreate, DeviceOut, DeviceUpdate

router = APIRouter(prefix="/api/devices", tags=["devices"])


def _public(device: Dict[str, Any]) -> Dict[str, Any]:
    """Never return the ciphertext to the client."""
    return {
        "id": device["id"],
        "name": device["name"],
        "host": device["host"],
        "port": device["port"],
        "username": device["username"],
        "ssh_port": device["ssh_port"],
        "use_https": device["use_https"],
        "has_password": bool(device.get("password_enc")),
        "created_at": device.get("created_at"),
    }


def _password_of(device: Dict[str, Any]) -> str:
    return decrypt(device.get("password_enc", ""))


@router.get("")
def list_devices() -> List[Dict[str, Any]]:
    return [_public(d) for d in db.list_devices()]


@router.post("", status_code=201)
def create_device(payload: DeviceCreate) -> Dict[str, Any]:
    data = payload.model_dump()
    data["password_enc"] = encrypt(data.pop("password", ""))
    try:
        device_id = db.create_device(data)
    except Exception as exc:
        raise HTTPException(400, f"设备已存在或数据无效: {exc}") from exc
    return _public(db.get_device(device_id))


@router.get("/{device_id}")
def get_device(device_id: int) -> Dict[str, Any]:
    device = db.get_device(device_id)
    if not device:
        raise HTTPException(404, "设备不存在")
    return _public(device)


@router.put("/{device_id}")
def update_device(device_id: int, payload: DeviceUpdate) -> Dict[str, Any]:
    device = db.get_device(device_id)
    if not device:
        raise HTTPException(404, "设备不存在")
    data = payload.model_dump(exclude_unset=True)
    if "password" in data:
        data["password_enc"] = encrypt(data.pop("password") or "")
    db.update_device(device_id, data)
    return _public(db.get_device(device_id))


@router.delete("/{device_id}", status_code=204)
def delete_device(device_id: int) -> None:
    if not db.delete_device(device_id):
        raise HTTPException(404, "设备不存在")


@router.post("/{device_id}/test")
async def test_device(device_id: int) -> Dict[str, Any]:
    device = db.get_device(device_id)
    if not device:
        raise HTTPException(404, "设备不存在")
    client = LuciRouter(
        device["host"], device["username"], _password_of(device),
        device["port"], bool(device["use_https"]),
    )
    try:
        info = await client.test_connection()
        return {"ok": True, "info": info}
    except LuciError as exc:
        return {"ok": False, "error": str(exc)}


@router.get("/discover/suggest")
def suggest() -> Dict[str, Any]:
    return {"subnet": suggest_subnet()}


@router.post("/discover")
async def discover(payload: Dict[str, Any]) -> Dict[str, Any]:
    subnet = payload.get("subnet") or suggest_subnet()
    try:
        found = await scan_subnet(subnet)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    return {"subnet": subnet, "found": found}
