import asyncio
import json
import socket
import unittest
from ipaddress import IPv4Network

from airbridge.discovery import Config, rewrite_reply, serve


class DiscoveryTests(unittest.IsolatedAsyncioTestCase):
    async def test_scan_air_reaches_device_and_advertises_lan_address(self):
        loop = asyncio.get_running_loop()
        with (
            socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as device,
            socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as listener,
            socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as app,
        ):
            for sock, address in ((device, "127.0.0.1"), (listener, "127.0.0.2"), (app, "127.0.0.1")):
                sock.bind((address, 0))
                sock.setblocking(False)
            config = Config(IPv4Network("127.0.0.0/8"), "127.0.0.2", "127.0.0.3", device.getsockname())
            request = b'{"id":1,"method":"scan_air"}\r\n'
            reply = {"code": 0, "id": 1, "method": "scan_air", "result": {"ip": "127.0.0.1", "model": "simulated"}}
            service = asyncio.create_task(serve(listener, config))
            try:
                async with asyncio.timeout(3):
                    await loop.sock_sendto(app, request, listener.getsockname())
                    payload, peer = await loop.sock_recvfrom(device, 4096)
                    self.assertEqual(payload, request)
                    self.assertEqual(peer[0], "127.0.0.3")
                    await loop.sock_sendto(device, json.dumps(reply).encode(), peer)
                    payload, sender = await loop.sock_recvfrom(app, 4096)
                    self.assertEqual(sender, listener.getsockname())
                    reply["result"]["ip"] = "127.0.0.2"
                    self.assertEqual(json.loads(payload), reply)
            finally:
                service.cancel()
                await asyncio.gather(service, return_exceptions=True)

    def test_reply_with_unrelated_id_or_device_address_is_not_forwarded(self):
        config = Config(IPv4Network("127.0.0.0/8"), "127.0.0.2", "127.0.0.3", ("127.0.0.1", 4720))
        reply = b'{"code":0,"id":2,"method":"scan_air","result":{"ip":"127.0.0.4"}}'
        self.assertIsNone(rewrite_reply(reply, 1, config))
        self.assertIsNone(rewrite_reply(reply, 2, config))
