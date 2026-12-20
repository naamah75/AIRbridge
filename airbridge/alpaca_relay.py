"""Forward IPv4 Alpaca discovery and the advertised TCP service across AIRbridge."""

import argparse
import asyncio
import json
import socket
from contextlib import suppress
from dataclasses import dataclass
from ipaddress import IPv4Address, IPv4Network


DISCOVERY_PORT = 32227
DISCOVERY_REQUEST = b"alpacadiscovery1"
MAX_PENDING = 32


@dataclass(frozen=True)
class Config:
    lan_ip: str
    lan_network: IPv4Network
    wifi_ip: str
    device_ip: str
    lan_interface: str | None = None


def advertised_port(payload: bytes) -> int | None:
    try:
        message = json.loads(payload)
        port = message.get("AlpacaPort") if isinstance(message, dict) else None
    except (ValueError, RecursionError):
        return None
    return port if type(port) is int and 1024 <= port <= 65535 else None


async def discover(config: Config, destination_port: int = DISCOVERY_PORT) -> int | None:
    loop = asyncio.get_running_loop()
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as upstream:
            upstream.setblocking(False)
            upstream.bind((config.wifi_ip, 0))
            await loop.sock_sendto(upstream, DISCOVERY_REQUEST, (config.device_ip, destination_port))
            # Some devices only respond to broadcast discovery.
            if not IPv4Address(config.wifi_ip).is_loopback:
                with suppress(OSError):
                    upstream.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
                    broadcast = str(IPv4Network(f"{config.wifi_ip}/24", strict=False).broadcast_address)
                    await loop.sock_sendto(upstream, DISCOVERY_REQUEST, (broadcast, destination_port))
            async with asyncio.timeout(.8):
                while True:
                    data, peer = await loop.sock_recvfrom(upstream, 4096)
                    if peer[0] == config.device_ip and (port := advertised_port(data)):
                        return port
    except (OSError, TimeoutError):
        return None


async def forward(source: asyncio.StreamReader, target: asyncio.StreamWriter) -> None:
    while data := await source.read(65536):
        target.write(data)
        await target.drain()
    if target.can_write_eof():
        target.write_eof()


async def relay_tcp(reader, writer, config: Config, port: int) -> None:
    upstream = None
    try:
        peer = writer.get_extra_info("peername")
        if not peer or IPv4Address(peer[0]) not in config.lan_network:
            return
        async with asyncio.timeout(4):
            upstream_reader, upstream = await asyncio.open_connection(
                config.device_ip, port, local_addr=(config.wifi_ip, 0),
            )
        try:
            async with asyncio.TaskGroup() as tasks:
                tasks.create_task(forward(reader, upstream))
                tasks.create_task(forward(upstream_reader, writer))
        except* OSError:
            pass
    except (OSError, TimeoutError):
        pass
    finally:
        for connection in (upstream, writer):
            if connection is not None:
                connection.close()
                with suppress(OSError):
                    await connection.wait_closed()


def bind_to_lan(sock: socket.socket, config: Config) -> None:
    if config.lan_interface:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BINDTODEVICE, config.lan_interface.encode() + b"\0")


async def start_proxy(config: Config, port: int) -> asyncio.Server:
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        bind_to_lan(listener, config)
        listener.bind((config.lan_ip, port))
        listener.listen(socket.SOMAXCONN)
        listener.setblocking(False)
        return await asyncio.start_server(
            lambda reader, writer: relay_tcp(reader, writer, config, port), sock=listener,
        )
    except BaseException:
        listener.close()
        raise


async def serve(listener: socket.socket, config: Config) -> None:
    loop = asyncio.get_running_loop()
    proxy = None
    active_port = None
    lock = asyncio.Lock()
    pending = set()

    async def reply(peer) -> None:
        nonlocal active_port, proxy
        port = await discover(config)
        if port is None:
            return
        async with lock:
            if port != active_port:
                try:
                    replacement = await start_proxy(config, port)
                except OSError:
                    # Preserve existing services if the announced port is already in use.
                    return
                if proxy is not None:
                    proxy.close()
                    await proxy.wait_closed()
                proxy, active_port = replacement, port
            with suppress(OSError):
                await loop.sock_sendto(listener, json.dumps({"AlpacaPort": port}).encode(), peer)

    try:
        async with asyncio.TaskGroup() as tasks:
            while True:
                data, peer = await loop.sock_recvfrom(listener, 4096)
                if data != DISCOVERY_REQUEST or IPv4Address(peer[0]) not in config.lan_network or len(pending) >= MAX_PENDING:
                    continue
                task = tasks.create_task(reply(peer))
                pending.add(task)
                task.add_done_callback(pending.discard)
    finally:
        if proxy is not None:
            proxy.close()
            await proxy.wait_closed()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--interface", required=True)
    parser.add_argument("--home-network", type=IPv4Network, required=True)
    parser.add_argument("--home-ip", type=IPv4Address, required=True)
    parser.add_argument("--wifi-ip", type=IPv4Address, required=True)
    parser.add_argument("--device-ip", type=IPv4Address, required=True)
    args = parser.parse_args()
    if args.home_ip not in args.home_network:
        parser.error("--home-ip must belong to --home-network")
    config = Config(str(args.home_ip), args.home_network, str(args.wifi_ip), str(args.device_ip), args.interface)
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as listener:
        bind_to_lan(listener, config)
        listener.bind(("", DISCOVERY_PORT))
        listener.setblocking(False)
        asyncio.run(serve(listener, config))


if __name__ == "__main__":
    main()
