import asyncio
import json
import socket
import unittest
from ipaddress import IPv4Network
from unittest.mock import patch

from airbridge.alpaca_relay import Config, DISCOVERY_REQUEST, advertised_port, discover, serve


class AlpacaRelayTests(unittest.IsolatedAsyncioTestCase):
    async def test_real_discovery_request_and_variable_port(self):
        config = Config("127.0.0.1", IPv4Network("127.0.0.0/8"), "127.0.0.1", "127.0.0.2")
        loop = asyncio.get_running_loop()
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as device:
            device.bind(("127.0.0.2", 0))
            device.setblocking(False)

            async def answer():
                request, client = await loop.sock_recvfrom(device, 4096)
                self.assertEqual(request, DISCOVERY_REQUEST)
                await loop.sock_sendto(device, b'{"AlpacaPort":32323}', client)

            task = asyncio.create_task(answer())
            try:
                self.assertEqual(await discover(config, device.getsockname()[1]), 32323)
            finally:
                await task

    async def test_discovery_advertises_lan_proxy_and_transports_tcp(self):
        config = Config("127.0.0.1", IPv4Network("127.0.0.0/8"), "127.0.0.1", "127.0.0.2")

        async def camera(reader, writer):
            try:
                data = await reader.read()
                writer.write(b"camera:" + data)
                await writer.drain()
            finally:
                writer.close()
                await writer.wait_closed()

        device = await asyncio.start_server(camera, config.device_ip, 0)
        port = device.sockets[0].getsockname()[1]
        loop = asyncio.get_running_loop()
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as listener, socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as client:
            listener.bind((config.lan_ip, 0))
            listener.setblocking(False)
            client.setblocking(False)
            with patch("airbridge.alpaca_relay.discover", return_value=port):
                task = asyncio.create_task(serve(listener, config))
                try:
                    await loop.sock_sendto(client, DISCOVERY_REQUEST, listener.getsockname())
                    data, peer = await asyncio.wait_for(loop.sock_recvfrom(client, 4096), 2)
                    self.assertEqual(peer[0], config.lan_ip)
                    self.assertEqual(json.loads(data), {"AlpacaPort": port})
                    reader, writer = await asyncio.open_connection(peer[0], port)
                    writer.write(b"read-only-test")
                    await writer.drain()
                    writer.write_eof()
                    self.assertEqual(await asyncio.wait_for(reader.read(), 2), b"camera:read-only-test")
                    writer.close()
                    await writer.wait_closed()
                finally:
                    task.cancel()
                    with self.assertRaises(asyncio.CancelledError):
                        await task
                    device.close()
                    await device.wait_closed()

    def test_bad_announcements_are_rejected(self):
        for value in (b"{}", b'{"AlpacaPort":true}', b'{"AlpacaPort":22}', b'{"AlpacaPort":"32323"}', b'{"AlpacaPort":65536}'):
            self.assertIsNone(advertised_port(value))
