"""Links Corks' UOAM Bridge to the UOAM hub itself, without UOAM (--direct)

Does what UOAM's map link does (see uoam_relay.py for the protocol): binds the
map interface, joins with the EC player's position, sends it every 3 seconds,
asks for the group's players every 3 seconds, and leaves on exit. The players
go to the same file the relay writes, for CorksUI to show on the EC map.

Only the map; UOAM's chat interface isn't used. UOAM has no facet letter for
Ter Mur and sends Ter Mur positions as Felucca ('f'); the bridge does the same.
"""

import asyncio
import socket
import struct
import threading
import uuid

from uoam_relay import (FACET_LETTERS, FIRST_FRAG, LAST_FRAG, OP_JOIN, OP_LEAVE, OP_PLAYERS,
                        OP_POSITION, RPC_REQUEST, RPC_RESPONSE, parse_players)

MAP_INTERFACE = uuid.UUID("9e156610-7b5c-11d2-b8cf-0080c7971be1")
NDR = uuid.UUID("8a885d04-1ceb-11c9-9fe8-08002b104860")
RPC_FAULT = 3
RPC_BIND = 11
RPC_BIND_ACK = 12
RPC_BIND_NAK = 13
MAX_FRAG = 5840  # what UOAM offers

UPDATE_EVERY = 3  # seconds, as UOAM does, for the list and your position while still
MOVE_EVERY = 1  # seconds: the soonest your position is sent again after you move
TIMEOUT = 15  # seconds to wait for any reply
RETRY_FIRST = 10  # seconds before linking again after a failure, doubling...
RETRY_MAX = 120  # ...up to this
TER_MUR = 5  # the EC's map number; sent as Felucca, as UOAM does
NAME_SIZE = 79
PASSWORD_SIZE = 20


class HubError(Exception):
    pass


def pdu_header(ptype, call_id, body_len):
    """The 16-byte common header: version 5.0, first+last fragment, little-endian NDR."""
    return struct.pack("<BBBB4sHHI", 5, 0, ptype, FIRST_FRAG | LAST_FRAG, b"\x10\0\0\0",
                       16 + body_len, 0, call_id)


def bind_pdu(call_id):
    body = struct.pack("<HHI", MAX_FRAG, MAX_FRAG, 0)  # max xmit/recv, new association
    body += struct.pack("<B3x", 1)  # one presentation context
    body += struct.pack("<HB1x", 0, 1)  # context 0, one transfer syntax
    body += MAP_INTERFACE.bytes_le + struct.pack("<HH", 1, 0)
    body += NDR.bytes_le + struct.pack("<I", 2)
    return pdu_header(RPC_BIND, call_id, len(body)) + body


def request_pdu(call_id, opnum, stub):
    body = struct.pack("<IHH", len(stub), 0, opnum) + stub  # alloc hint, context 0
    return pdu_header(RPC_REQUEST, call_id, len(body)) + body


def fixed(text, size):
    """text as a zero-padded field of size bytes, always zero-terminated."""
    raw = text.encode("latin-1", errors="replace")[:size - 1]
    return raw.ljust(size, b"\0")


def position_stub(password, ip, name, letter, x, y):
    return (fixed(password, PASSWORD_SIZE) + ip + fixed(name, NAME_SIZE) + letter.encode("ascii")
            + struct.pack("<III", x, y, 0))


def bind_accepted(pdu):
    """True if a bind_ack accepted our one presentation context."""
    if len(pdu) < 26:
        return False
    addr_len = struct.unpack_from("<H", pdu, 24)[0]
    at = 26 + addr_len
    at += (-at) % 4  # padded to 4
    if len(pdu) < at + 6 or pdu[at] < 1:
        return False
    return struct.unpack_from("<H", pdu, at + 4)[0] == 0  # first result: acceptance


class HubClient:
    def __init__(self, hub_host, hub_port, name, password, players_file, log, verbose=False):
        self.hub = (hub_host, hub_port)
        self.name = name
        self.password = password
        self.file = players_file
        self.file.own_name = name
        self.log = log
        self.verbose = verbose
        self.position = None  # (map, x, y), set by the bridge
        self.loop = None
        self.writer = None
        self.reader = None
        self.call_id = 0
        self.ip = b"\0\0\0\0"
        self.joined = False
        self.stopping = False
        self.warned_map = None

    # --- RPC ------------------------------------------------------------------

    async def read_pdu(self):
        head = await asyncio.wait_for(self.reader.readexactly(16), TIMEOUT)
        if head[0] != 5:
            raise HubError("the hub didn't answer in DCE/RPC")
        frag_len = struct.unpack_from("<H", head, 8)[0]
        if frag_len < 16:
            raise HubError("a broken reply from the hub")
        rest = await asyncio.wait_for(self.reader.readexactly(frag_len - 16), TIMEOUT)
        return head + rest

    async def call(self, opnum, stub):
        """Makes one call and returns the reply's stub."""
        self.call_id += 1
        call_id = self.call_id
        self.writer.write(request_pdu(call_id, opnum, stub))
        await self.writer.drain()
        reply = bytearray()
        while True:
            pdu = await self.read_pdu()
            ptype, flags = pdu[2], pdu[3]
            if struct.unpack_from("<I", pdu, 12)[0] != call_id:
                continue  # not ours (shouldn't happen: calls are one at a time)
            if ptype == RPC_FAULT:
                status = struct.unpack_from("<I", pdu, 24)[0] if len(pdu) >= 28 else 0
                raise HubError(f"the hub refused call {opnum} (fault 0x{status:08x})")
            if ptype != RPC_RESPONSE or len(pdu) < 24:
                raise HubError(f"an unexpected reply from the hub (type {ptype})")
            auth_len = struct.unpack_from("<H", pdu, 10)[0]
            end = len(pdu) - (auth_len + 8 if auth_len else 0)
            reply += pdu[24:end]
            if flags & LAST_FRAG:
                return bytes(reply)

    # --- the link -------------------------------------------------------------

    def my_stub(self):
        """The join/position/leave stub, or None while there's nothing to send."""
        if not self.position:
            return None
        facet, x, y = self.position
        letter = FACET_LETTERS.get(facet)
        if facet == TER_MUR:
            # UOAM has no letter for Ter Mur: it sends Felucca with the Ter Mur
            # coordinates (seen 2026-12-08), so do the same
            letter = "f"
            if self.warned_map != facet:
                self.warned_map = facet
                self.log("You're on Ter Mur, which UOAM can't show: the group sees you on Felucca "
                         "at your Ter Mur coordinates, as UOAM players on Ter Mur appear")
        elif letter is None:
            if self.warned_map != facet:
                self.warned_map = facet
                self.log(f"UOAM has no map for EC map {facet}; your position isn't sent while you're there")
            return None
        else:
            self.warned_map = None
        return position_stub(self.password, self.ip, self.name, letter, x, y)

    async def link(self):
        self.reader, self.writer = await asyncio.wait_for(asyncio.open_connection(*self.hub), TIMEOUT)
        sockname = self.writer.get_extra_info("sockname")
        try:
            self.ip = socket.inet_aton(sockname[0])
        except (OSError, TypeError, IndexError):
            self.ip = b"\0\0\0\0"
        self.call_id += 1
        self.writer.write(bind_pdu(self.call_id))
        await self.writer.drain()
        ack = await self.read_pdu()
        if ack[2] == RPC_BIND_NAK:
            raise HubError("the hub refused the bridge's link (bind_nak)")
        if ack[2] != RPC_BIND_ACK or not bind_accepted(ack):
            raise HubError("the hub didn't accept the bridge's link")

        while not self.my_stub():
            if self.stopping:
                return
            await asyncio.sleep(1)  # no position yet (EC not logged in, or on Ter Mur)
        await self.call(OP_JOIN, self.my_stub())
        self.joined = True
        self.log(f"Linked to the UOAM hub {self.hub[0]}:{self.hub[1]} as {self.name}")

        list_stub = fixed(self.password, PASSWORD_SIZE) + self.ip
        loop = asyncio.get_running_loop()
        sent_stub, sent_at = None, 0.0
        listed_at = -UPDATE_EVERY
        while not self.stopping:
            now = loop.time()
            # Your position: as soon as you move (at most every MOVE_EVERY),
            # and every UPDATE_EVERY while you stand still, as UOAM does
            stub = self.my_stub()
            if stub and ((stub != sent_stub and now - sent_at >= MOVE_EVERY)
                         or now - sent_at >= UPDATE_EVERY):
                await self.call(OP_POSITION, stub)
                sent_stub, sent_at = stub, loop.time()
            if now - listed_at >= UPDATE_EVERY:
                listed_at = now
                players = parse_players(await self.call(OP_PLAYERS, list_stub))
                if players is None:
                    self.log("Couldn't read a player list from the hub; skipped it")
                else:
                    self.file.set_players(players)
            await asyncio.sleep(0.1)
        await self.leave()

    async def leave(self):
        if self.joined and self.writer:
            stub = self.my_stub()
            if stub:
                try:
                    await asyncio.wait_for(self.call(OP_LEAVE, stub), 5)
                except Exception:
                    pass
        self.joined = False
        await self.close()

    async def close(self):
        if self.writer:
            try:
                self.writer.close()
            except Exception:
                pass
        self.writer = self.reader = None

    async def run(self):
        retry = RETRY_FIRST
        while not self.stopping:
            try:
                await self.link()
                retry = RETRY_FIRST
            except (OSError, asyncio.TimeoutError, asyncio.IncompleteReadError, HubError) as e:
                if self.stopping:
                    break
                why = str(e) or type(e).__name__
                self.log(f"Lost the UOAM hub ({why}); trying again in {retry}s")
            if self.stopping:
                break
            self.joined = False
            await self.close()
            self.file.clear()
            for _ in range(retry * 10):
                if self.stopping:
                    break
                await asyncio.sleep(0.1)
            retry = min(retry * 2, RETRY_MAX)

    # --- thread ---------------------------------------------------------------

    def start(self):
        self.file.clear()
        self.log(f"Linking to the UOAM hub {self.hub[0]}:{self.hub[1]} as {self.name}")
        ready = threading.Event()

        def main():
            self.loop = asyncio.new_event_loop()
            ready.set()
            self.task = self.loop.create_task(self.run())
            try:
                self.loop.run_until_complete(self.task)
            finally:
                self.loop.close()

        self.thread = threading.Thread(target=main, daemon=True)
        self.thread.start()
        ready.wait()

    def stop(self):
        """Leaves the hub (so you drop off the others' maps) and stops. The
        link sends the leave itself, after the call it may be waiting on."""
        if not self.loop:
            return
        self.stopping = True
        self.thread.join(timeout=TIMEOUT + 6)
        if self.thread.is_alive():
            self.log("The UOAM hub didn't answer; stopped without leaving it")
        self.file.clear()
