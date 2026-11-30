"""Relay the ASIAIR scan_air discovery request between two IPv4 networks."""

import argparse
import asyncio
import json
import socket
from dataclasses import dataclass
from ipaddress import IPv4Address, IPv4Network

Endpoint = tuple[str, int]
MAX_DATAGRAM = 4096
MAX_PENDING = 32


@dataclass(frozen=True)
class Config:
    home_network: IPv4Network
    home_ip: str
    wifi_ip: str
    device: Endpoint


def decode(packet: bytes) -> dict:
    if len(packet) > MAX_DATAGRAM:
        return {}
    try:
        message = json.loads(packet)
    except (ValueError, RecursionError):
        return {}
    return message if isinstance(message, dict) else {}


def rewrite_reply(packet: bytes, request_id: int, config: Config) -> bytes | None:
    message = decode(packet)
    if message.get("method") != "scan_air" or message.get("id") != request_id:
        return None
    result = message.get("result")
    if message.get("code") != 0 or not isinstance(result, dict):
        return None
    if result.get("ip") != config.device[0]:
        return None
    result["ip"] = config.home_ip
    return json.dumps(message, separators=(",", ":")).encode()


async def relay_request(
    listener: socket.socket, payload: bytes, peer: Endpoint, request_id: int, config: Config
) -> None:
    loop = asyncio.get_running_loop()
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as upstream:
            upstream.setblocking(False)
            upstream.bind((config.wifi_ip, 0))
            await loop.sock_connect(upstream, config.device)
            await loop.sock_sendall(upstream, payload)
            async with asyncio.timeout(1):
                reply = await loop.sock_recv(upstream, MAX_DATAGRAM + 1)
        if rewritten := rewrite_reply(reply, request_id, config):
            await loop.sock_sendto(listener, rewritten, peer)
    except (OSError, TimeoutError):
        # A missing or restarting ASIAIR only affects this discovery attempt.
        return


async def serve(listener: socket.socket, config: Config) -> None:
    loop = asyncio.get_running_loop()
    pending: set[asyncio.Task[None]] = set()
    async with asyncio.TaskGroup() as tasks:
        while True:
            payload, peer = await loop.sock_recvfrom(listener, MAX_DATAGRAM + 1)
            if len(pending) >= MAX_PENDING or IPv4Address(peer[0]) not in config.home_network:
                continue
            request = decode(payload)
            request_id = request.get("id")
            if request.get("method") != "scan_air" or type(request_id) is not int:
                continue
            task = tasks.create_task(relay_request(listener, payload, peer, request_id, config))
            pending.add(task)
            task.add_done_callback(pending.discard)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--interface", required=True)
    parser.add_argument("--home-network", type=IPv4Network, required=True)
    parser.add_argument("--home-ip", type=IPv4Address, required=True)
    parser.add_argument("--wifi-ip", type=IPv4Address, required=True)
    parser.add_argument("--device-ip", type=IPv4Address, required=True)
    args = parser.parse_args()
    if args.home_ip not in args.home_network:
        parser.error("--home-ip deve appartenere a --home-network")
    config = Config(args.home_network, str(args.home_ip), str(args.wifi_ip), (str(args.device_ip), 4720))
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as listener:
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_BINDTODEVICE, args.interface.encode() + b"\0")
        listener.bind(("", 4720))
        listener.setblocking(False)
        asyncio.run(serve(listener, config))


if __name__ == "__main__":
    main()
