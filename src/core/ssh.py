"""SSH channel manager for the Web terminal and command actions.

Opens a per-session SSH connection to a router via paramiko, exposes a
channel-based read/write loop that the WebSocket endpoint bridges to the
browser.
"""
import asyncio
from typing import Optional

import paramiko


class SSHSession:
    def __init__(self, host: str, port: int, username: str, password: str):
        self.host = host
        self.port = port
        self.username = username
        self.password = password
        self.client: Optional[paramiko.SSHClient] = None
        self.channel = None

    def connect(self, cols: int = 80, rows: int = 24) -> None:
        client = paramiko.SSHClient()
        client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
        client.connect(
            self.host, port=self.port, username=self.username,
            password=self.password, timeout=8, allow_agent=False,
            look_for_keys=False,
        )
        channel = client.invoke_shell(term="xterm-256color", width=cols, height=rows)
        channel.setblocking(False)
        self.client = client
        self.channel = channel

    def resize(self, cols: int, rows: int) -> None:
        if self.channel:
            self.channel.resize_pty(width=cols, height=rows)

    def send(self, data: bytes) -> None:
        if self.channel:
            self.channel.send(data)

    async def read(self, chunk_size: int = 4096) -> bytes:
        """Non-blocking read with an async-friendly poll."""
        loop = asyncio.get_running_loop()
        while self.channel and not self.channel.closed:
            if self.channel.recv_ready():
                return await loop.run_in_executor(
                    None, self.channel.recv, chunk_size
                )
            await asyncio.sleep(0.02)
        return b""

    def close(self) -> None:
        if self.channel:
            try:
                self.channel.close()
            except Exception:
                pass
        if self.client:
            try:
                self.client.close()
            except Exception:
                pass
        self.channel = None
        self.client = None


def run_command(host: str, port: int, username: str, password: str,
                command: str, timeout: int = 15) -> str:
    """One-shot command execution used for reboot/network actions fallback."""
    client = paramiko.SSHClient()
    client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    try:
        client.connect(host, port=port, username=username, password=password,
                       timeout=8, allow_agent=False, look_for_keys=False)
        stdin, stdout, stderr = client.exec_command(command, timeout=timeout)
        out = stdout.read().decode("utf-8", "replace")
        err = stderr.read().decode("utf-8", "replace")
        return out or err
    finally:
        client.close()
