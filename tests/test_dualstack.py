"""Mock-server tests for the ubus-first dual-stack communication layer.

No real router needed. Spins up local HTTP servers that emulate:
  - an OpenWrt 25.12 ubus gateway (/ubus)
  - a legacy LuCI RPC endpoint (/cgi-bin/luci/rpc/*)
then asserts the client detects and calls the right backend, and falls back.
"""
import asyncio
import json
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from core.luci import UbusClient, LegacyRpcClient, LuciRouter, _BACKEND_CACHE  # noqa: E402


class UbusHandler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        length = int(self.headers.get("Content-Length", 0))
        req = json.loads(self.rfile.read(length))
        params = req.get("params", [])
        sid, obj, method = params[0], params[1], params[2]
        args = params[3] if len(params) > 3 else {}
        if self.path == "/ubus":
            if obj == "session" and method == "login":
                body = {"jsonrpc": "2.0", "id": 1,
                        "result": [0, {"ubus_rpc_session": "test-sid-123"}]}
            elif obj == "system" and method == "info":
                body = {"jsonrpc": "2.0", "id": 1, "result": [0, {
                    "hostname": "OpenWrt", "version": "25.12.7",
                    "uptime": 12345, "loadavg": [0.1, 0.2, 0.1],
                    "memory": {"total": 128000, "free": 64000},
                }]}
            elif obj == "system" and method == "board":
                body = {"jsonrpc": "2.0", "id": 1,
                        "result": [0, {"model_name": "Xiaomi AX3600"}]}
            elif obj == "uci" and method == "get":
                cfg = args.get("config")
                body = {"jsonrpc": "2.0", "id": 1, "result": [0, {
                    "cfg1": {".type": "wifi-iface", "disabled": "0"}}] if cfg == "wireless" else {}}
            elif obj == "file" and method == "read":
                body = {"jsonrpc": "2.0", "id": 1,
                        "result": [0, {"data": "config interface 'lan'\n"}]}
            else:
                body = {"jsonrpc": "2.0", "id": 1, "result": [0, {}]}
        else:
            body = {"error": "not found"}
        data = json.dumps(body).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


class LegacyHandler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        length = int(self.headers.get("Content-Length", 0))
        req = json.loads(self.rfile.read(length))
        if self.path.startswith("/cgi-bin/luci/rpc/auth"):
            body = {"result": "legacy-token", "error": None}
        elif self.path.startswith("/cgi-bin/luci/rpc/sys"):
            method = req.get("method")
            if method == "sysinfo":
                body = {"result": {"hostname": "OldRouter", "model": "TP-Link",
                                   "version": "19.07", "uptime": 999}, "error": None}
            else:
                body = {"result": {}, "error": None}
        else:
            body = {"result": {}, "error": None}
        data = json.dumps(body).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def serve(handler, port):
    srv = ThreadingHTTPServer(("127.0.0.1", port), handler)
    Thread(target=srv.serve_forever, daemon=True).start()
    return srv


async def main():
    srv1 = serve(UbusHandler, 18091)
    srv2 = serve(LegacyHandler, 18092)
    await asyncio.sleep(0.3)

    ok = 0
    fail = 0

    def check(name, cond):
        nonlocal ok, fail
        if cond:
            ok += 1
            print(f"  PASS  {name}")
        else:
            fail += 1
            print(f"  FAIL  {name}")

    print("\n[1] UbusClient direct")
    c = UbusClient("127.0.0.1", "root", "pass", port=18091)
    sid = await c._session()
    check("session.login returns sid", sid == "test-sid-123")
    info = await c.sysinfo()
    check("sysinfo hostname", info.get("hostname") == "OpenWrt")
    check("sysinfo model from board", info.get("model") == "Xiaomi AX3600")
    check("sysinfo version", info.get("version") == "25.12.7")
    wireless = await c.uci_get_all("wireless")
    check("uci.get wireless", "cfg1" in wireless)
    content = await c.read_file("/etc/config/network")
    check("file.read", "config interface" in content)

    print("\n[2] LuciRouter auto-detect -> ubus")
    _BACKEND_CACHE.clear()
    r = LuciRouter("127.0.0.1", "root", "pass", port=18091)
    b = await r._backend()
    check("detects ubus backend", b.name == "ubus")
    info2 = await r.sysinfo()
    check("facade sysinfo via ubus", info2.get("hostname") == "OpenWrt")
    check("active_backend=ubus", r.active_backend == "ubus")

    print("\n[3] LuciRouter auto-detect -> legacy RPC fallback")
    _BACKEND_CACHE.clear()
    r2 = LuciRouter("127.0.0.1", "root", "pass", port=18092)
    b2 = await r2._backend()
    check("detects rpc backend", b2.name == "rpc")
    info3 = await r2.sysinfo()
    check("facade sysinfo via rpc", info3.get("hostname") == "OldRouter")

    print("\n[4] LegacyRpcClient direct")
    lc = LegacyRpcClient("127.0.0.1", "root", "pass", port=18092)
    async with __import__("httpx").AsyncClient(verify=False) as client:
        token = await lc._token(client)
    check("legacy auth token", token == "legacy-token")

    srv1.shutdown()
    srv2.shutdown()
    print(f"\nRESULT: {ok} passed, {fail} failed")
    sys.exit(1 if fail else 0)


if __name__ == "__main__":
    asyncio.run(main())
