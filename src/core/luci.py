"""Router communication layer: ubus-first with legacy LuCI RPC fallback.

Modern OpenWrt (22.03+, incl. 25.12) exposes an HTTP JSON-RPC 2.0 gateway at
``/ubus`` backed by rpcd. The old ``/cgi-bin/luci/rpc/*`` JSON-RPC 1.0 API is
deprecated, undocumented and requires the optional ``luci-mod-rpc`` package.

This module implements both and exposes :class:`LuciRouter`, a facade that
probes once per device, caches the working backend, and transparently falls
back. All callers should use the facade, not the backend classes directly.

ubus call format:
  POST /ubus
  {"jsonrpc":"2.0","id":1,"method":"call",
   "params":[SID, OBJECT, METHOD, { ... }]}
  -> {"jsonrpc":"2.0","id":1,"result":[STATUS, DATA]}
     STATUS 0 = success, nonzero = ubus error code.
"""
import asyncio
import base64
import time
from typing import Any, Dict, List, Optional

import httpx

from .config import TOKEN_TTL

# ---------- shared caches ----------
_UBUS_SESSION: Dict[str, tuple] = {}      # key -> (sid, expires_at)
_BACKEND_CACHE: Dict[str, str] = {}       # key -> "ubus" | "rpc"
_NULL_SID = "0" * 32                       # unauthenticated session, login only


class LuciError(Exception):
    """Router RPC returned an error or was unreachable."""


class _Backend:
    """Common interface implemented by both backends."""

    name = "base"

    async def test_connection(self) -> Dict[str, Any]: ...
    async def sysinfo(self) -> Dict[str, Any]: ...
    async def uptime(self) -> int: ...
    async def net_devices(self) -> List[Dict[str, Any]]: ...
    async def net_conntrack(self) -> Dict[str, Any]: ...
    async def uci_get_all(self, config: str) -> Dict[str, Any]: ...
    async def uci_set(self, config: str, section: str, option: str, value: str) -> Any: ...
    async def uci_commit(self, config: str) -> Any: ...
    async def read_file(self, path: str) -> str: ...
    async def write_file(self, path: str, content: str) -> Any: ...
    async def reboot(self) -> Any: ...
    async def restart_network(self) -> Any: ...
    async def set_wifi_enabled(self, enabled: bool) -> Any: ...


# ---------------------------------------------------------------------------
# ubus backend (modern)
# ---------------------------------------------------------------------------
class UbusClient(_Backend):
    name = "ubus"

    def __init__(self, host: str, username: str, password: str,
                 port: int = 80, use_https: bool = False):
        self.host = host
        self.username = username
        self.password = password
        self.port = port
        self.scheme = "https" if use_https else "http"
        self.base = f"{self.scheme}://{host}:{port}"
        self.endpoints = [f"{self.base}/ubus",
                          f"{self.base}/cgi-bin/luci/admin/ubus"]
        self._endpoint = self.endpoints[0]
        self._key = f"{self.base}|{username}"

    async def _call(self, obj: str, method: str, params: Optional[Dict[str, Any]] = None,
                    sid: Optional[str] = None, _retry: bool = True) -> Any:
        """Low-level ubus call with transparent session refresh."""
        if sid is None:
            sid = await self._session()
        payload = {
            "jsonrpc": "2.0", "id": 1, "method": "call",
            "params": [sid, obj, method, params or {}],
        }
        last_error: Optional[Exception] = None
        for endpoint in ([self._endpoint] +
                         [e for e in self.endpoints if e != self._endpoint]):
            try:
                async with httpx.AsyncClient(verify=False) as client:
                    resp = await client.post(endpoint, json=payload, timeout=8.0)
                if resp.status_code != 200:
                    last_error = LuciError(f"ubus HTTP {resp.status_code}")
                    continue
                data = resp.json()
                if "error" in data:
                    last_error = LuciError(f"ubus {obj}.{method}: {data['error']}")
                    continue
                result = data.get("result")
                if not isinstance(result, list) or len(result) < 2:
                    last_error = LuciError("ubus 响应格式无效")
                    continue
                status, body = result[0], result[1]
                if status == 6:  # permission denied -> session may be stale
                    if _retry:
                        sid = await self._session(force=True)
                        return await self._call(obj, method, params, sid, False)
                    last_error = LuciError("ubus 权限不足 (status 6)")
                    continue
                if status != 0:
                    last_error = LuciError(f"ubus {obj}.{method} 状态 {status}")
                    continue
                self._endpoint = endpoint
                return body
            except (httpx.HTTPError, ValueError) as exc:
                last_error = exc
        raise LuciError(f"ubus 调用失败: {last_error}")

    async def _session(self, force: bool = False) -> str:
        cached = _UBUS_SESSION.get(self._key)
        if not force and cached and cached[1] > time.time():
            return cached[0]
        payload = {
            "jsonrpc": "2.0", "id": 1, "method": "call",
            "params": [_NULL_SID, "session", "login",
                       {"username": self.username, "password": self.password}],
        }
        last_error: Optional[Exception] = None
        for endpoint in self.endpoints:
            try:
                async with httpx.AsyncClient(verify=False) as client:
                    resp = await client.post(endpoint, json=payload, timeout=8.0)
                if resp.status_code != 200:
                    continue
                data = resp.json()
                result = data.get("result")
                if isinstance(result, list) and len(result) >= 2 and result[0] == 0:
                    sid = result[1].get("ubus_rpc_session")
                    if sid:
                        _UBUS_SESSION[self._key] = (sid, time.time() + TOKEN_TTL)
                        self._endpoint = endpoint
                        return sid
                last_error = LuciError(f"ubus 登录失败: {data.get('error') or result}")
            except (httpx.HTTPError, ValueError) as exc:
                last_error = exc
        raise LuciError(f"ubus 会话创建失败: {last_error}")

    # ---- high-level helpers ----
    async def test_connection(self) -> Dict[str, Any]:
        await self._session()
        board = await self._call("system", "board")
        info = await self._call("system", "info")
        return {**(board or {}), **(info or {})}

    async def sysinfo(self) -> Dict[str, Any]:
        info = await self._call("system", "info")
        info = info or {}
        board = await self._call("system", "board")
        board = board or {}
        return {
            "hostname": info.get("hostname", ""),
            "model": board.get("model_name") or board.get("model", ""),
            "version": info.get("release") or info.get("version", ""),
            "uptime": info.get("uptime", 0),
            "loadavg": info.get("loadavg", []),
            "memory": info.get("memory", {}),
            "localtime": info.get("localtime", ""),
        }

    async def uptime(self) -> int:
        info = await self._call("system", "info")
        return int((info or {}).get("uptime", 0))

    async def net_devices(self) -> List[Dict[str, Any]]:
        # netifd exposes device statistics via network.device.status
        try:
            body = await self._call("network.device", "status")
            if isinstance(body, dict):
                return [{"name": name, **(data or {})}
                        for name, data in body.items()]
            if isinstance(body, list):
                return body
        except LuciError:
            pass
        # fallback: parse /proc/net/dev
        content = await self.read_file("/proc/net/dev")
        rows = []
        for line in content.splitlines()[2:]:
            parts = line.split()
            if len(parts) >= 17:
                rows.append({"name": parts[0].rstrip(":"),
                             "rx_bytes": int(parts[1]), "tx_bytes": int(parts[9])})
        return rows

    async def net_conntrack(self) -> Dict[str, Any]:
        try:
            return await self._call("sys", "net.conntrack") or {}
        except LuciError:
            return {}

    async def uci_get_all(self, config: str) -> Dict[str, Any]:
        body = await self._call("uci", "get", {"config": config})
        return body if isinstance(body, dict) else {}

    async def uci_set(self, config: str, section: str, option: str, value: str) -> Any:
        return await self._call("uci", "set", {
            "config": config, "section": section,
            "option": option, "value": value,
        })

    async def uci_commit(self, config: str) -> Any:
        return await self._call("uci", "commit", {"config": config})

    async def uci_apply(self, config: str) -> Any:
        return await self._call("uci", "apply", {"config": config})

    async def read_file(self, path: str) -> str:
        body = await self._call("file", "read", {"path": path, "base64": False})
        data = (body or {}).get("data", "") if isinstance(body, dict) else ""
        return str(data)

    async def write_file(self, path: str, content: str) -> Any:
        return await self._call("file", "write", {
            "path": path, "data": content, "base64": False,
        })

    async def reboot(self) -> Any:
        return await self._call("system", "reboot")

    async def restart_network(self) -> Any:
        # netifd has no direct restart; file.exec runs the init script.
        return await self._call("file", "exec", {
            "command": "/etc/init.d/network", "params": ["restart"],
        })

    async def set_wifi_enabled(self, enabled: bool) -> Any:
        wireless = await self.uci_get_all("wireless")
        changed = False
        target = "0" if enabled else "1"
        for section, values in wireless.items():
            if not isinstance(values, dict):
                continue
            kind = values.get(".type") or values.get("type")
            if kind != "wifi-iface":
                continue
            if str(values.get("disabled", "0")) != target:
                await self.uci_set("wireless", section, "disabled", target)
                changed = True
        if changed:
            await self.uci_commit("wireless")
            try:
                await self.uci_apply("wireless")
            except LuciError:
                pass
        return {"changed": changed}


# ---------------------------------------------------------------------------
# Legacy LuCI RPC backend (old OpenWrt, requires luci-mod-rpc)
# ---------------------------------------------------------------------------
class LegacyRpcClient(_Backend):
    name = "rpc"

    def __init__(self, host: str, username: str, password: str,
                 port: int = 80, use_https: bool = False):
        self.host = host
        self.username = username
        self.password = password
        self.port = port
        self.scheme = "https" if use_https else "http"
        self.base = f"{self.scheme}://{host}:{port}/cgi-bin/luci/rpc"
        self._key = f"{self.base}|{username}"

    def _url(self, library: str, token: Optional[str] = None) -> str:
        url = f"{self.base}/{library}"
        return url + (f"?auth={token}" if token else "")

    async def _token(self, client: httpx.AsyncClient, force: bool = False) -> str:
        cached = _UBUS_SESSION.get("rpc:" + self._key)
        if not force and cached and cached[1] > time.time():
            return cached[0]
        resp = await client.post(
            self._url("auth"),
            json={"method": "login", "params": [self.username, self.password]},
            timeout=8.0,
        )
        if resp.status_code != 200:
            raise LuciError(f"LuCI 认证失败 (HTTP {resp.status_code})")
        data = resp.json()
        if data.get("error"):
            raise LuciError(f"LuCI 认证失败: {data['error']}")
        token = data.get("result")
        if not token or not isinstance(token, str):
            raise LuciError("LuCI 认证未返回 token")
        _UBUS_SESSION["rpc:" + self._key] = (token, time.time() + TOKEN_TTL)
        return token

    async def _call(self, library: str, method: str,
                    params: Optional[List[Any]] = None, _retry: bool = True) -> Any:
        payload = {"method": method}
        if params is not None:
            payload["params"] = params
        async with httpx.AsyncClient(verify=False) as client:
            token = await self._token(client)
            resp = await client.post(self._url(library, token), json=payload, timeout=8.0)
            if resp.status_code == 403 and _retry:
                token = await self._token(client, force=True)
                resp = await client.post(self._url(library, token), json=payload, timeout=8.0)
            if resp.status_code != 200:
                raise LuciError(f"LuCI {library}.{method} HTTP {resp.status_code}")
            data = resp.json()
            if data.get("error"):
                raise LuciError(f"LuCI {library}.{method}: {data['error']}")
            return data.get("result")

    async def test_connection(self) -> Dict[str, Any]:
        info = await self.call_safe("sys", "sysinfo")
        return info if isinstance(info, dict) else {}

    async def call_safe(self, library: str, method: str,
                        params: Optional[List[Any]] = None) -> Any:
        return await self._call(library, method, params)

    async def sysinfo(self) -> Dict[str, Any]:
        info = await self._call("sys", "sysinfo")
        if not isinstance(info, dict):
            return {}
        return {
            "hostname": info.get("hostname", ""), "model": info.get("model", ""),
            "version": info.get("version", ""), "uptime": info.get("uptime", 0),
            "loadavg": info.get("loadavg", []), "memory": info.get("memory", {}),
            "localtime": info.get("localtime", ""),
        }

    async def uptime(self) -> int:
        value = await self._call("sys", "uptime")
        return int(value) if isinstance(value, (int, float, str)) else 0

    async def net_devices(self) -> List[Dict[str, Any]]:
        devices = await self._call("sys", "net.devices")
        return devices if isinstance(devices, list) else []

    async def net_conntrack(self) -> Dict[str, Any]:
        result = await self._call("sys", "net.conntrack")
        return result if isinstance(result, dict) else {}

    async def uci_get_all(self, config: str) -> Dict[str, Any]:
        result = await self._call("uci", "get_all", [config])
        return result if isinstance(result, dict) else {}

    async def uci_set(self, config: str, section: str, option: str, value: str) -> Any:
        return await self._call("uci", "set", [config, section, option, value])

    async def uci_commit(self, config: str) -> Any:
        return await self._call("uci", "commit", [config])

    async def uci_apply(self, config: str) -> Any:
        return await self._call("uci", "apply", [config])

    async def read_file(self, path: str) -> str:
        result = await self._call("fs", "readfile", [path])
        if not isinstance(result, str):
            return ""
        try:
            return base64.b64decode(result).decode("utf-8", "replace")
        except Exception:
            return ""

    async def write_file(self, path: str, content: str) -> Any:
        return await self._call("fs", "writefile",
                                [path, base64.b64encode(content.encode()).decode()])

    async def reboot(self) -> Any:
        return await self._call("sys", "reboot")

    async def restart_network(self) -> Any:
        for method in ("call", "process.call"):
            try:
                return await self._call("sys", method,
                                        ["/etc/init.d/network", "restart"])
            except LuciError:
                continue
        raise LuciError("路由器未暴露网络重启方法")

    async def set_wifi_enabled(self, enabled: bool) -> Any:
        wireless = await self.uci_get_all("wireless")
        changed = False
        target = "0" if enabled else "1"
        for section, values in wireless.items():
            if not isinstance(values, dict):
                continue
            if values.get(".type") != "wifi-iface":
                continue
            if str(values.get("disabled", "0")) != target:
                await self.uci_set("wireless", section, "disabled", target)
                changed = True
        if changed:
            await self.uci_commit("wireless")
        return {"changed": changed}


# Backwards-compatible alias for any code importing the old name.
LuciClient = LegacyRpcClient


# ---------------------------------------------------------------------------
# Facade: ubus-first with automatic fallback
# ---------------------------------------------------------------------------
class LuciRouter(_Backend):
    """Auto-detecting router client. Use this everywhere.

    Probes ubus first (modern default), then legacy RPC. The chosen backend is
    cached per device; if a cached call fails, it falls back to the other one.
    """

    name = "auto"

    def __init__(self, host: str, username: str, password: str,
                 port: int = 80, use_https: bool = False):
        common = dict(host=host, username=username, password=password,
                      port=port, use_https=use_https)
        self.ubus = UbusClient(**common)
        self.legacy = LegacyRpcClient(**common)
        self._key = f"{'https' if use_https else 'http'}://{host}:{port}|{username}"

    async def _backend(self, force_probe: bool = False) -> _Backend:
        cached = _BACKEND_CACHE.get(self._key)
        if cached and not force_probe:
            return self.ubus if cached == "ubus" else self.legacy
        # Probe ubus — a successful session login means the gateway is available.
        try:
            await self.ubus._session()
            _BACKEND_CACHE[self._key] = "ubus"
            return self.ubus
        except LuciError:
            pass
        # Probe legacy RPC.
        try:
            async with httpx.AsyncClient(verify=False) as client:
                await self.legacy._token(client)
            _BACKEND_CACHE[self._key] = "rpc"
            return self.legacy
        except Exception as exc:
            raise LuciError(f"无法连接路由器（ubus 与 RPC 均失败）: {exc}") from exc

    async def _invoke(self, method: str, *args, _retried: bool = False, **kwargs) -> Any:
        backend = await self._backend()
        fn = getattr(backend, method)
        try:
            return await fn(*args, **kwargs)
        except Exception:
            if _retried:
                raise
            # Cached backend failed; try the other one once.
            other = self.legacy if backend is self.ubus else self.ubus
            _BACKEND_CACHE[self._key] = other.name
            try:
                return await getattr(other, method)(*args, **kwargs)
            except Exception:
                _BACKEND_CACHE.pop(self._key, None)
                raise

    async def test_connection(self) -> Dict[str, Any]:
        return await self._invoke("test_connection")

    async def sysinfo(self) -> Dict[str, Any]:
        return await self._invoke("sysinfo")

    async def uptime(self) -> int:
        return await self._invoke("uptime")

    async def net_devices(self) -> List[Dict[str, Any]]:
        return await self._invoke("net_devices")

    async def net_conntrack(self) -> Dict[str, Any]:
        return await self._invoke("net_conntrack")

    async def uci_get_all(self, config: str) -> Dict[str, Any]:
        return await self._invoke("uci_get_all", config)

    async def uci_set(self, config: str, section: str, option: str, value: str) -> Any:
        return await self._invoke("uci_set", config, section, option, value)

    async def uci_commit(self, config: str) -> Any:
        return await self._invoke("uci_commit", config)

    async def uci_apply(self, config: str) -> Any:
        return await self._invoke("uci_apply", config)

    async def read_file(self, path: str) -> str:
        return await self._invoke("read_file", path)

    async def write_file(self, path: str, content: str) -> Any:
        return await self._invoke("write_file", path, content)

    async def reboot(self) -> Any:
        return await self._invoke("reboot")

    async def restart_network(self) -> Any:
        return await self._invoke("restart_network")

    async def set_wifi_enabled(self, enabled: bool) -> Any:
        return await self._invoke("set_wifi_enabled", enabled)

    @property
    def active_backend(self) -> str:
        return _BACKEND_CACHE.get(self._key, "unknown")


async def gather_devices(devices: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Poll many routers concurrently (compat shim)."""
    async def one(device: Dict[str, Any]) -> Dict[str, Any]:
        out = {"id": device["id"], "name": device["name"], "host": device["host"]}
        try:
            client = LuciRouter(
                device["host"], device.get("username", "root"),
                device.get("_password", ""), device.get("port", 80),
                bool(device.get("use_https")),
            )
            out["status"] = "online"
            out["info"] = await client.sysinfo()
        except Exception as exc:
            out["status"] = "offline"
            out["error"] = str(exc)
        return out

    return await asyncio.gather(*(one(d) for d in devices))
