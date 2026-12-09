"""UOAM hub relay for Corks' UOAM Bridge

UOAM links to the bridge (127.0.0.1:2000) instead of the hub; the relay passes
everything through unchanged and reads the player list out of the hub's
replies, so CorksUI can show the other players on the EC map.

UOAM talks to its hub with Microsoft RPC (DCE/RPC over TCP, NDR). Worked out
from recordings of UOAM 8 and uoamhub.classicuo.org (see --capture). Every
call starts with the group password[20] and the sender's LAN IP[4].

  Map interface {9e156610-7b5c-11d2-b8cf-0080c7971be1} v1.0, context 0:
  opnum 0 join, 1 position (every 3 s), 3 leave (on exit); a 116-byte stub:
      password[20] ip[4] name[79] facet[1] x:u32 y:u32 z:u32
  opnum 2, the group's players (every ~3 s); request password[20] ip[4], reply
      count:u32 referent:u32 [max:u32] then count records of 92 bytes:
      name[79] facet[1] x:u32 y:u32 z:u32
  facet is a letter: f Felucca, t Trammel, i Ilshenar, m Malas, s Tokuno
  (UOAM's table is "ftims"; it has none for Ter Mur).

  UOAM also uses a chat interface {d76ea0a2-2cf0-46b9-a87b-e42277bc1ef2} on
  its other connections; the relay passes it through untouched.

UOAM doesn't take the map number the bridge posts it (it keeps sending 'f'),
so the relay sets the facet letter in UOAM's join, position and leave calls
to the EC's map on the way to the hub.

The relay writes the list to a text file the EC reads with LoadTextFile:

  UOAM|<update number>
  <facet>|<x>|<y>|<name>        one line per player, not including you
"""

import asyncio
import os
import struct
import threading
import time

FACETS = {"f": 0, "t": 1, "i": 2, "m": 3, "s": 4}
FACET_LETTERS = {v: k for k, v in FACETS.items()}

RPC_REQUEST = 0
RPC_RESPONSE = 2
FIRST_FRAG = 0x01
LAST_FRAG = 0x02
OBJECT_UUID = 0x80

OP_JOIN = 0
OP_POSITION = 1
OP_PLAYERS = 2
OP_LEAVE = 3
MAP_CONTEXT = 0  # the map interface's presentation context in UOAM's links
POSITION_STUB = 116
RECORD = 92


def _text(raw):
    """A fixed-size name field as plain text (UOAM pads with zeros)."""
    name = raw.split(b"\0", 1)[0].decode("latin-1")
    # One line per player in the file, fields split on "|"; keep it plain ASCII
    return "".join(c if 32 <= ord(c) < 127 and c != "|" else "?" for c in name).strip()


def parse_position(stub):
    """This player's update (opnum 1): (name, facet letter, x, y), or None."""
    if len(stub) != POSITION_STUB:
        return None
    name = _text(stub[24:103])
    facet = chr(stub[103])
    x, y = struct.unpack_from("<II", stub, 104)
    return name, facet, x, y


def parse_players(stub):
    """The player list (opnum 2): [(name, facet letter, x, y)], or None if malformed."""
    if len(stub) < 8:
        return None
    count, referent = struct.unpack_from("<II", stub, 0)
    if count == 0 or referent == 0:
        return []
    start = 12  # count, referent, then the array's max count
    if count > 1000 or start + count * RECORD > len(stub):
        return None
    players = []
    for i in range(count):
        r = stub[start + i * RECORD: start + (i + 1) * RECORD]
        x, y = struct.unpack_from("<II", r, 80)
        players.append((_text(r[:79]), chr(r[79]), x, y))
    return players


class RpcStream:
    """Splits one direction of a connection into DCE/RPC PDUs and joins fragments.

    feed() returns completed calls as (ptype, call_id, opnum or None, stub)."""

    def __init__(self):
        self.buf = bytearray()
        self.partial = {}  # call_id -> (ptype, opnum, bytearray)

    def feed(self, data):
        self.buf += data
        done = []
        while len(self.buf) >= 16:
            if self.buf[0] != 5:  # not RPC version 5: give up on this stream
                self.buf.clear()
                break
            frag_len, auth_len = struct.unpack_from("<HH", self.buf, 8)
            if frag_len < 16:
                self.buf.clear()
                break
            if len(self.buf) < frag_len:
                break
            pdu = bytes(self.buf[:frag_len])
            del self.buf[:frag_len]
            ptype, flags = pdu[2], pdu[3]
            if ptype not in (RPC_REQUEST, RPC_RESPONSE) or len(pdu) < 24:
                continue
            call_id = struct.unpack_from("<I", pdu, 12)[0]
            opnum = struct.unpack_from("<H", pdu, 22)[0] if ptype == RPC_REQUEST else None
            start = 24 + (16 if ptype == RPC_REQUEST and flags & OBJECT_UUID else 0)
            end = frag_len - (auth_len + 8 if auth_len else 0)
            stub = pdu[start:end]
            if flags & FIRST_FRAG:
                self.partial[call_id] = (ptype, opnum, bytearray())
            entry = self.partial.get(call_id)
            if entry is None:
                continue
            entry[2].extend(stub)
            if flags & LAST_FRAG:
                del self.partial[call_id]
                done.append((entry[0], call_id, entry[1], bytes(entry[2])))
        return done


class PduSplitter:
    """Splits a byte stream into whole DCE/RPC PDUs, so one can be changed
    before it's passed on. Anything that isn't RPC is passed on as it comes."""

    def __init__(self):
        self.buf = bytearray()
        self.passthrough = False

    def feed(self, data):
        if self.passthrough:
            return [bytes(data)]
        self.buf += data
        out = []
        while len(self.buf) >= 16:
            frag_len = struct.unpack_from("<H", self.buf, 8)[0]
            if self.buf[0] != 5 or frag_len < 16:
                self.passthrough = True
                out.append(bytes(self.buf))
                self.buf.clear()
                break
            if len(self.buf) < frag_len:
                break
            out.append(bytes(self.buf[:frag_len]))
            del self.buf[:frag_len]
        return out


# Where the facet letter sits in UOAM's position update: a single-fragment
# request, no object UUID or authentication, 24-byte header + 116-byte stub
POSITION_PDU = 24 + POSITION_STUB
POSITION_FACET_AT = 24 + 103


def fix_position_facet(pdu, letter):
    """UOAM's join, position update or leave with its facet letter set to
    letter; any other PDU is returned as it is."""
    if (letter is None or len(pdu) != POSITION_PDU or pdu[2] != RPC_REQUEST
            or pdu[3] & (FIRST_FRAG | LAST_FRAG | OBJECT_UUID) != FIRST_FRAG | LAST_FRAG
            or struct.unpack_from("<H", pdu, 10)[0] != 0
            or struct.unpack_from("<H", pdu, 20)[0] != MAP_CONTEXT
            or struct.unpack_from("<H", pdu, 22)[0] not in (OP_JOIN, OP_POSITION, OP_LEAVE)
            or pdu[POSITION_FACET_AT] == ord(letter)):
        return pdu
    fixed = bytearray(pdu)
    fixed[POSITION_FACET_AT] = ord(letter)
    return bytes(fixed)


PTYPE_NAMES = {0: "request", 2: "response", 3: "fault", 11: "bind", 12: "bind_ack",
               13: "bind_nak", 14: "alter_context", 15: "alter_context_resp",
               16: "auth3", 17: "shutdown", 18: "co_cancel", 19: "orphaned"}


class Capture:
    """Records UOAM's hub traffic to a text file (--capture), to learn the
    bind handshake and timing so the bridge can link to the hub itself.

    The first DETAILED PDUs of each connection are written in full as hex; after
    that one line per PDU (time, direction, type, opnum, length). The group
    password and IP in UOAM's position updates are masked, and the password
    wherever else it turns up: PDUs are held back until it is known."""

    DETAILED = 40
    MAX_LINES = 5000
    HOLD_LIMIT = 100  # PDUs held waiting for the password before hex is dropped

    def __init__(self, path, log):
        self.path = path
        self.log = log
        self.start = time.time()
        self.lines = 0
        self.held = []  # (text, raw bytes or None) waiting for the password
        self.secrets = set()
        self.next_conn = 0
        self.full = False
        try:
            with open(path, "w", encoding="ascii", newline="\n") as f:
                f.write("Corks' UOAM Bridge hub capture (password and IP masked)\n")
        except OSError as e:
            log(f"Couldn't write {path}: {e}")
        log(f"Recording UOAM's hub traffic to {path}")

    def new_connection(self):
        self.next_conn += 1
        return {"id": self.next_conn, "detailed": 0}

    def stamp(self, conn):
        return f"{time.time() - self.start:9.3f} #{conn['id']}"

    def event(self, conn, text):
        self.hold(f"{self.stamp(conn)} {text}", None)

    def pdu(self, conn, direction, pdu):
        if len(pdu) < 16 or pdu[0] != 5:
            self.event(conn, f"{direction} not RPC, {len(pdu)} bytes")
            return
        ptype, flags = pdu[2], pdu[3]
        call_id = struct.unpack_from("<I", pdu, 12)[0]
        opnum = None
        if ptype == RPC_REQUEST and len(pdu) >= 24:
            opnum = struct.unpack_from("<H", pdu, 22)[0]
        pdu = bytearray(pdu)
        if opnum is not None and flags & FIRST_FRAG:
            # Every call UOAM makes, on both interfaces, starts with the
            # group password[20] and its IP[4]
            at = 24 + (16 if flags & OBJECT_UUID else 0)
            if len(pdu) >= at + 24:
                password = bytes(pdu[at:at + 20]).split(b"\0", 1)[0]
                if password:
                    self.secrets.add(password)
                pdu[at:at + 24] = b"P" * 20 + b"I" * 4
        text = (f"{self.stamp(conn)} {direction} {PTYPE_NAMES.get(ptype, ptype)} flags=0x{flags:02x} "
                f"call={call_id}" + (f" opnum={opnum}" if opnum is not None else "") + f" len={len(pdu)}")
        raw = None
        if conn["detailed"] < self.DETAILED:
            conn["detailed"] += 1
            raw = bytes(pdu)
        self.hold(text, raw)

    def hold(self, text, raw):
        self.held.append((text, raw))
        if self.secrets:
            self.flush()
        elif len(self.held) > self.HOLD_LIMIT:
            # No password seen yet: write what's held without the hex
            self.held = [(t, None) for t, _ in self.held]
            self.flush()

    def mask(self, raw):
        raw = bytearray(raw)
        for secret in self.secrets:
            at = raw.find(secret)
            while at >= 0:
                raw[at:at + len(secret)] = b"*" * len(secret)
                at = raw.find(secret, at + len(secret))
        return bytes(raw)

    def flush(self):
        out = []
        for text, raw in self.held:
            out.append(text)
            if raw is not None:
                raw = self.mask(raw)
                out += ["            " + raw[i:i + 32].hex(" ") for i in range(0, len(raw), 32)]
        self.held = []
        if self.full or not out:
            return
        if self.lines + len(out) > self.MAX_LINES:
            out = out[:max(0, self.MAX_LINES - self.lines)] + ["(capture full; stopped recording)"]
            self.full = True
            self.log("The capture is full; it's no longer recording")
        self.lines += len(out)
        try:
            with open(self.path, "a", encoding="ascii", newline="\n") as f:
                f.write("\n".join(out) + "\n")
        except OSError:
            pass

    def close(self):
        """Writes anything still held (hex dropped if the password never came)."""
        if not self.secrets:
            self.held = [(t, None) for t, _ in self.held]
        self.flush()


TER_MUR = 5  # the EC's map number
TER_MUR_WIDTH = 1280
TER_MUR_HEIGHT = 4096


def maybe_ter_mur(facet, x, y):
    """UOAM sends Ter Mur positions as Felucca (it has no letter for Ter Mur), so
    a Felucca player inside Ter Mur's bounds may really be on Ter Mur."""
    return facet == FACETS["f"] and x < TER_MUR_WIDTH and y < TER_MUR_HEIGHT


class PlayersFile:
    """The other players, written to a text file the EC reads with LoadTextFile:

      UOAM|<update number>
      <facet>|<x>|<y>|<name>        one line per player, not including you

    A Felucca player who may really be on Ter Mur (maybe_ter_mur) gets a second
    line for the Ter Mur map, so they show on whichever one you're looking at.
    """

    def __init__(self, out_path, log, verbose=False):
        self.out_path = out_path
        self.log = log
        self.verbose = verbose
        self.own_name = None
        self.players = []
        self.update_number = 0
        self.unknown_facets = set()

    def set_players(self, players):
        others = []
        for name, letter, x, y in players:
            if name == self.own_name:
                continue
            facet = FACETS.get(letter)
            if facet is None:
                if letter not in self.unknown_facets:
                    self.unknown_facets.add(letter)
                    # The byte as a number too: UOAM may send an unprintable one
                    # (for Ter Mur it has no letter; its table is "ftims" then a 0)
                    shown = letter if " " < letter < "\x7f" else "?"
                    self.log(f"{name} is on a map UOAM calls '{shown}' (byte {ord(letter)}), at {x}, {y}; "
                             f"the bridge doesn't know it, so they aren't shown")
                continue
            others.append((facet, x, y, name))
        if self.verbose or len(others) != len(self.players):
            self.log(f"{len(others)} other UOAM player(s): " + ", ".join(p[3] for p in others))
        self.players = others
        self.write()

    def write(self, players=None):
        players = self.players if players is None else players
        self.update_number += 1
        lines = [f"UOAM|{self.update_number}"]
        for f, x, y, n in players:
            lines.append(f"{f}|{x}|{y}|{n}")
            if maybe_ter_mur(f, x, y):
                lines.append(f"{TER_MUR}|{x}|{y}|{n}")  # also on the EC's Ter Mur map
        text = "\n".join(lines) + "\n"
        tmp = self.out_path + ".tmp"
        for _ in range(5):  # the EC may be reading it; try again shortly
            try:
                with open(tmp, "w", encoding="ascii", newline="\n") as f:
                    f.write(text)
                os.replace(tmp, self.out_path)
                return
            except OSError:
                time.sleep(0.05)
        self.log(f"Couldn't write {self.out_path}")

    def clear(self):
        self.players = []
        self.write([])


class Relay:
    """Listens for UOAM, forwards to the hub, keeps the latest player list."""

    def __init__(self, hub_host, hub_port, listen_port, out_path, log, verbose=False, capture=None):
        self.capture = capture
        self.hub = (hub_host, hub_port)
        self.listen_port = listen_port
        self.log = log
        self.file = PlayersFile(out_path, log, verbose)
        self.own_facet = None
        self.connections = 0
        self.expected_facet = None  # set by the bridge from the EC's map number
        self.writers = set()  # both sides of every link, so stop() can close them
        self.loop = None
        self.server = None
        self.thread = None
        self.listening = False

    # --- player list --------------------------------------------------------

    def on_call(self, direction, ptype, opnum, stub, pending):
        if direction == "up" and ptype == RPC_REQUEST:
            if opnum == OP_POSITION:
                pos = parse_position(stub)
                if pos:
                    name, facet, _, _ = pos
                    if name != self.file.own_name:
                        self.log(f"UOAM is sending you as {name}")
                        self.file.own_name = name
                    if facet != self.own_facet:
                        self.own_facet = facet
                        self.check_own_facet()
            return
        if direction == "down" and ptype == RPC_RESPONSE and pending == OP_PLAYERS:
            players = parse_players(stub)
            if players is None:
                self.log("Couldn't read a player list from the hub; skipped it")
                return
            self.file.set_players(players)

    def check_own_facet(self):
        want = FACET_LETTERS.get(self.expected_facet)
        if self.own_facet and want and self.own_facet != want:
            # fix_position_facet corrects it on the way to the hub
            self.log(f"UOAM has you on map '{self.own_facet}', but the EC says '{want}'; "
                     f"the bridge sends '{want}' to the hub instead")

    def clear(self):
        self.file.clear()

    # --- network ------------------------------------------------------------

    async def pipe(self, direction, reader, writer, stream, pending, conn=None):
        # UOAM's own updates are passed on a whole PDU at a time, so the facet
        # letter can be corrected; the hub's replies are passed on as they come
        splitter = PduSplitter() if direction == "up" else None
        recorder = PduSplitter() if conn and direction == "down" else None
        try:
            while True:
                data = await reader.read(65536)
                if not data:
                    if conn:
                        self.capture.event(conn, f"{direction}: " + ("UOAM" if direction == "up" else "hub")
                                           + " closed the connection")
                    break
                if splitter:
                    letter = FACET_LETTERS.get(self.expected_facet)
                    for pdu in splitter.feed(data):
                        pdu = fix_position_facet(pdu, letter)
                        writer.write(pdu)
                        if conn:
                            self.capture.pdu(conn, direction, pdu)
                else:
                    writer.write(data)  # pass it on first; reading it never holds UOAM up
                    if recorder:
                        for pdu in recorder.feed(data):
                            self.capture.pdu(conn, direction, pdu)
                await writer.drain()
                try:
                    for ptype, call_id, opnum, stub in stream.feed(data):
                        if ptype == RPC_REQUEST:
                            pending[call_id] = opnum
                            self.on_call(direction, ptype, opnum, stub, None)
                        else:
                            self.on_call(direction, ptype, None, stub, pending.pop(call_id, None))
                except Exception as e:  # a decoding problem must never break the link
                    self.log(f"Couldn't decode hub traffic: {e}")
        except (ConnectionError, OSError):
            pass
        finally:
            try:
                writer.close()
            except Exception:
                pass

    async def handle(self, up_reader, up_writer):
        try:
            down_reader, down_writer = await asyncio.open_connection(*self.hub)
        except OSError as e:
            self.log(f"Couldn't reach the UOAM hub {self.hub[0]}:{self.hub[1]}: {e}")
            up_writer.close()
            return
        self.connections += 1
        self.writers.update((up_writer, down_writer))
        if self.connections == 1:
            self.log(f"UOAM linked through the bridge to {self.hub[0]}:{self.hub[1]}")
        conn = None
        if self.capture:
            conn = self.capture.new_connection()
            self.capture.event(conn, f"connected to {self.hub[0]}:{self.hub[1]}")
        pending = {}
        await asyncio.gather(
            self.pipe("up", up_reader, down_writer, RpcStream(), pending, conn),
            self.pipe("down", down_reader, up_writer, RpcStream(), pending, conn),
        )
        if conn:
            self.capture.event(conn, "connection ended")
            self.capture.close()
        self.writers.difference_update((up_writer, down_writer))
        self.connections -= 1
        if self.connections == 0:
            self.log("UOAM unlinked from the hub")
            self.clear()

    async def serve(self):
        self.loop = asyncio.get_running_loop()
        try:
            server = await asyncio.start_server(self.handle, "127.0.0.1", self.listen_port)
        except OSError as e:
            self.log(f"Couldn't listen on 127.0.0.1:{self.listen_port} ({e}); other players won't be shown")
            return
        self.server = server
        self.listening = True
        self.log(f"For other players on the EC map, link UOAM to 127.0.0.1 port {self.listen_port}")
        try:
            async with server:
                await server.serve_forever()
        except asyncio.CancelledError:
            pass  # stop() closed the server
        finally:
            self.listening = False

    def start(self):
        self.clear()
        self.thread = threading.Thread(target=lambda: asyncio.run(self.serve()), daemon=True)
        self.thread.start()

    def stop(self):
        """Stops listening and drops UOAM's links (UOAM can link to the hub itself)."""
        loop = self.loop
        if loop and not loop.is_closed():
            def shut():
                if self.server:
                    self.server.close()
                for writer in list(self.writers):
                    writer.close()
            try:
                loop.call_soon_threadsafe(shut)
            except RuntimeError:
                pass  # the loop has just ended
        if self.thread:
            self.thread.join(timeout=5)
        self.clear()
