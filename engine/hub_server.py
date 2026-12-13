"""零额外依赖的本地 HTTP + WebSocket (RFC6455) Hub 总线服务端。

设计要点：
- 作为“大管家”监听 127.0.0.1:<port>（默认 18765）
- 同时支持 HTTP JSON (`GET /health`, `POST /event`) 与原生 WebSocket (`GET /ws`)
- 维护多适配器客户端心跳，所有已连接适配器退出或心跳超时后自动触发关闭回调，防止后台残留
- 统一输入/输出标准 JSON 协议，为未来多宠同屏（如双子星双宠互哈）预留扩展位
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import struct
import threading
import time
from typing import Any, Callable, Dict, Optional, Set

WS_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"


class _WSClient:
    def __init__(self, writer: asyncio.StreamWriter):
        self.writer = writer
        self.client_key: Optional[str] = None

    async def send_json(self, payload: Dict[str, Any]) -> None:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        frame = _encode_ws_text_frame(data)
        self.writer.write(frame)
        await self.writer.drain()


def _encode_ws_text_frame(payload: bytes) -> bytes:
    header = bytearray([0x81])  # FIN + text opcode
    length = len(payload)
    if length < 126:
        header.append(length)
    elif length < 65536:
        header.append(126)
        header.extend(struct.pack("!H", length))
    else:
        header.append(127)
        header.extend(struct.pack("!Q", length))
    return bytes(header) + payload


async def _read_ws_frame(reader: asyncio.StreamReader) -> Optional[tuple[int, bytes]]:
    try:
        head = await reader.readexactly(2)
    except (asyncio.IncompleteReadError, ConnectionError):
        return None

    b1, b2 = head[0], head[1]
    opcode = b1 & 0x0F
    masked = bool(b2 & 0x80)
    length = b2 & 0x7F

    if length == 126:
        length = struct.unpack("!H", await reader.readexactly(2))[0]
    elif length == 127:
        length = struct.unpack("!Q", await reader.readexactly(8))[0]

    mask_key = await reader.readexactly(4) if masked else b""
    payload = bytearray(await reader.readexactly(length))
    if masked:
        for i in range(length):
            payload[i] ^= mask_key[i % 4]
    return opcode, bytes(payload)


class HubServer:
    """运行在独立线程中的异步 HTTP + WebSocket Hub 服务端。"""

    def __init__(
        self,
        host: str = "127.0.0.1",
        port: int = 18765,
        heartbeat_timeout: float = 15.0,
        startup_grace: float = 35.0,
        auto_exit: bool = True,
        on_message: Optional[Callable[[Dict[str, Any]], None]] = None,
        on_all_disconnected: Optional[Callable[[str], None]] = None,
        state_provider: Optional[Callable[[], Dict[str, Any]]] = None,
    ):
        self.host = host
        self.port = port
        self.heartbeat_timeout = heartbeat_timeout
        self.startup_grace = startup_grace
        self.auto_exit = auto_exit
        self.on_message = on_message
        self.on_all_disconnected = on_all_disconnected
        self.state_provider = state_provider

        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._thread: Optional[threading.Thread] = None
        self._server: Optional[asyncio.AbstractServer] = None
        self._ws_clients: Set[_WSClient] = set()
        self._heartbeats: Dict[str, float] = {}
        self._ever_had_client = False
        self._started_at = time.time()
        self._stopped = False

    def start(self) -> None:
        self._thread = threading.Thread(target=self._run_loop, name="PetHubServer", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stopped = True
        if self._loop and self._loop.is_running():
            self._loop.call_soon_threadsafe(self._loop.stop)

    def broadcast_sync(self, payload: Dict[str, Any]) -> None:
        """从 UI 线程向所有已连接的 WebSocket 适配器广播标准 JSON。"""
        if not self._loop or not self._loop.is_running():
            return
        asyncio.run_coroutine_threadsafe(self._broadcast(payload), self._loop)

    async def _broadcast(self, payload: Dict[str, Any]) -> None:
        dead: list[_WSClient] = []
        for client in list(self._ws_clients):
            try:
                await client.send_json(payload)
            except Exception:
                dead.append(client)
        for c in dead:
            self._ws_clients.discard(c)

    def _run_loop(self) -> None:
        self._loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self._loop)
        try:
            self._loop.run_until_complete(self._serve())
            self._loop.run_forever()
        except Exception:
            pass
        finally:
            try:
                pending = asyncio.all_tasks(self._loop)
                for task in pending:
                    task.cancel()
                if pending:
                    self._loop.run_until_complete(asyncio.gather(*pending, return_exceptions=True))
            except Exception:
                pass
            self._loop.close()

    async def _serve(self) -> None:
        self._server = await asyncio.start_server(self._handle_connection, self.host, self.port)
        self._started_at = time.time()
        if self.auto_exit:
            asyncio.create_task(self._watchdog_loop())

    async def _watchdog_loop(self) -> None:
        while not self._stopped:
            await asyncio.sleep(2.0)
            now = time.time()
            # 清理超时心跳
            expired = [
                k for k, ts in list(self._heartbeats.items())
                if (now - ts) > self.heartbeat_timeout
            ]
            for k in expired:
                self._heartbeats.pop(k, None)

            if self._ever_had_client and not self._heartbeats and not self._ws_clients:
                if self.on_all_disconnected:
                    self.on_all_disconnected("所有适配器已关闭或心跳超时，桌宠自动退出")
                return

            if (not self._ever_had_client) and (now - self._started_at) > self.startup_grace:
                if self.on_all_disconnected:
                    self.on_all_disconnected("启动等待期内未检测到适配器连接，桌宠自动退出")
                return

    async def _handle_connection(
        self,
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
    ) -> None:
        try:
            request_line = await asyncio.wait_for(reader.readline(), timeout=5.0)
            if not request_line:
                writer.close()
                return
            parts = request_line.decode("utf-8", errors="ignore").strip().split(" ")
            if len(parts) < 2:
                writer.close()
                return
            method, path = parts[0].upper(), parts[1]

            headers: Dict[str, str] = {}
            while True:
                line = await asyncio.wait_for(reader.readline(), timeout=5.0)
                if not line or line in (b"\r\n", b"\n"):
                    break
                decoded = line.decode("utf-8", errors="ignore").strip()
                if ":" in decoded:
                    k, v = decoded.split(":", 1)
                    headers[k.strip().lower()] = v.strip()

            # 判断是否为 WebSocket 升级请求
            if headers.get("upgrade", "").lower() == "websocket":
                await self._handle_websocket(reader, writer, headers)
                return

            content_length = int(headers.get("content-length", "0") or "0")
            body = b""
            if content_length > 0:
                body = await asyncio.wait_for(reader.readexactly(content_length), timeout=5.0)

            await self._handle_http(method, path, body, writer)
        except Exception:
            try:
                writer.close()
            except Exception:
                pass

    async def _handle_http(
        self,
        method: str,
        path: str,
        body: bytes,
        writer: asyncio.StreamWriter,
    ) -> None:
        if method == "OPTIONS":
            await self._write_http_json(writer, 200, {"ok": True})
            return

        if method == "GET" and path.startswith("/health"):
            state = self.state_provider() if self.state_provider else {}
            await self._write_http_json(
                writer,
                200,
                {
                    "ok": True,
                    "hub": "ai-ide-companion",
                    "port": self.port,
                    "active_clients": list(self._heartbeats.keys()),
                    "ws_count": len(self._ws_clients),
                    "pet": state,
                },
            )
            return

        if method == "POST" and path.startswith("/event"):
            try:
                payload = json.loads(body.decode("utf-8") or "{}")
            except Exception:
                await self._write_http_json(writer, 400, {"ok": False, "error": "invalid_json"})
                return
            self._process_incoming(payload)
            await self._write_http_json(writer, 200, {"ok": True, "type": "ack"})
            return

        await self._write_http_json(writer, 404, {"ok": False, "error": "not_found"})

    async def _write_http_json(
        self,
        writer: asyncio.StreamWriter,
        status_code: int,
        payload: Dict[str, Any],
    ) -> None:
        reason = {200: "OK", 400: "Bad Request", 404: "Not Found"}.get(status_code, "OK")
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        resp = (
            f"HTTP/1.1 {status_code} {reason}\r\n"
            "Content-Type: application/json; charset=utf-8\r\n"
            "Access-Control-Allow-Origin: *\r\n"
            "Access-Control-Allow-Headers: Content-Type\r\n"
            f"Content-Length: {len(data)}\r\n"
            "Connection: close\r\n\r\n"
        ).encode("utf-8") + data
        writer.write(resp)
        await writer.drain()
        writer.close()

    async def _handle_websocket(
        self,
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
        headers: Dict[str, str],
    ) -> None:
        sec_key = headers.get("sec-websocket-key", "")
        if not sec_key:
            writer.close()
            return
        accept = base64.b64encode(
            hashlib.sha1((sec_key + WS_GUID).encode("utf-8")).digest()
        ).decode("utf-8")
        handshake = (
            "HTTP/1.1 101 Switching Protocols\r\n"
            "Upgrade: websocket\r\n"
            "Connection: Upgrade\r\n"
            f"Sec-WebSocket-Accept: {accept}\r\n\r\n"
        ).encode("utf-8")
        writer.write(handshake)
        await writer.drain()

        client = _WSClient(writer)
        self._ws_clients.add(client)
        self._ever_had_client = True

        try:
            while not self._stopped:
                frame = await _read_ws_frame(reader)
                if frame is None:
                    break
                opcode, data = frame
                if opcode == 0x8:  # Close
                    break
                if opcode == 0x9:  # Ping -> Pong
                    writer.write(bytes([0x8A, len(data)]) + data)
                    await writer.drain()
                    continue
                if opcode == 0x1:  # Text
                    try:
                        payload = json.loads(data.decode("utf-8"))
                    except Exception:
                        continue
                    client_key = self._process_incoming(payload)
                    if client_key:
                        client.client_key = client_key
                    await client.send_json(
                        {
                            "type": "ack",
                            "source": "hub",
                            "pet_id": payload.get("pet_id", "antigravity_main"),
                            "timestamp": time.time(),
                        }
                    )
        except Exception:
            pass
        finally:
            self._ws_clients.discard(client)
            if client.client_key:
                self._heartbeats.pop(client.client_key, None)
            try:
                writer.close()
            except Exception:
                pass

    def _process_incoming(self, payload: Dict[str, Any]) -> Optional[str]:
        source = str(payload.get("source") or "unknown")
        pet_id = str(payload.get("pet_id") or f"{source}_main")
        msg_type = str(payload.get("type") or "pet_state")
        client_key = f"{source}:{pet_id}"

        if msg_type == "unregister":
            self._heartbeats.pop(client_key, None)
        else:
            self._ever_had_client = True
            self._heartbeats[client_key] = time.time()

        if self.on_message:
            self.on_message(payload)
        return client_key
