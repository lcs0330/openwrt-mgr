"""WebSocket bridge for the browser-based SSH terminal."""
import asyncio
from typing import Dict, List

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from core import db
from core.crypto import decrypt
from core.ssh import SSHSession

router = APIRouter(tags=["terminal"])


@router.websocket("/ws/terminal/{device_id}")
async def terminal(websocket: WebSocket, device_id: int,
                   cols: int = 80, rows: int = 24) -> None:
    await websocket.accept()
    device = db.get_device(device_id)
    if not device:
        await websocket.send_bytes(b"\r\n[error] device not found\r\n")
        await websocket.close()
        return

    session = SSHSession(
        device["host"], device.get("ssh_port", 22),
        device["username"], decrypt(device.get("password_enc", "")),
    )
    try:
        await asyncio.to_thread(session.connect, cols, rows)
    except Exception as exc:
        await websocket.send_bytes(f"\r\n[error] SSH connect failed: {exc}\r\n".encode())
        await websocket.close()
        return

    async def reader() -> None:
        try:
            while True:
                data = await session.read()
                if not data:
                    break
                await websocket.send_bytes(data)
        except Exception:
            pass

    read_task = asyncio.create_task(reader())
    try:
        while True:
            message = await websocket.receive()
            if message.get("type") == "websocket.disconnect":
                break
            raw = message.get("bytes")
            if raw is None:
                text = message.get("text", "")
                # JSON control message for resize
                if text.startswith('{"resize"'):
                    import json
                    try:
                        ctrl = json.loads(text)
                        session.resize(int(ctrl.get("cols", 80)), int(ctrl.get("rows", 24)))
                    except Exception:
                        pass
                    continue
                raw = text.encode("utf-8")
            session.send(raw)
    except WebSocketDisconnect:
        pass
    finally:
        read_task.cancel()
        session.close()
        try:
            await websocket.close()
        except Exception:
            pass
