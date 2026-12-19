#!/usr/bin/env python3
"""
Mock Garena servers for offline testing of the HAZU match flow.

Speaks just enough of the real wire format to drive br_engine for real:
  * TCP "gateway": accepts the bot's startup packet and answers with a
    match-found frame (the 0x03 big packet), exactly how the real gateway
    does when matchmaking succeeds.
  * UDP "match server": answers the RUDP hello/ack handshake, accepts the
    thunder/sharma startup, counts movement packets and can end the match
    with MATCH_END (cmd 103).

Everything is recorded in `.events` so tests can assert on what the engine
actually did (who joined which match, did all 4 bots land in the same room).
"""
import asyncio
import time
from typing import Dict, List, Optional

import br_engine as E


def _match_found_frame(account_id: int, match_code: str, server_ip_port: str,
                       udp_key: str, token: str, block_val: int = 7) -> bytes:
    """Build the 0x03 match-found frame the gateway sends on a successful search."""
    proto = E.create_proto({
        1: int(account_id),
        5: {1: int(block_val), 2: str(server_ip_port), 3: str(udp_key), 4: str(token), 42: str(match_code)},
        42: str(match_code),
    })
    # 10-byte opaque gateway header: bots only care that it starts with 0x03 0x00
    # 5-byte gateway header: 0x03 0x00 + 3 pad bytes -> engine's hex offset 10 lands on the body
    header = bytes.fromhex('0300') + b'\x00\x00\x00'
    return header + proto


def _team_roster_frame(account_id: int, uids: List[int], team_code: str, group_id: str) -> bytes:
    """Build a 0x05 team packet (create_team reply / roster / invite)."""
    inner = E.create_proto({
        4: 12,
        5: [{1: {1: [int(u) for u in uids]}, 11: str(team_code), 6: [{1: int(u)} for u in uids]}],
        7: str(group_id),
        9: int(account_id),
    })
    return bytes.fromhex('0515') + inner


class MockGarena:
    def __init__(self, tcp_port: int = 0, udp_port: int = 0):
        self.tcp_port = tcp_port
        self.udp_port = udp_port
        self.events: List[dict] = []
        self.udp_key = '2f3a4b5c6d7e8f901122334455667788'
        self.match_code = '0122234'   # validated header-layout mask (round-trips through build+decode)
        self.token = 'T' * 900
        self.mode = 'all'            # 'all' | 'leader-only' | 'none' | 'per-bot-room'
        self.room_per_bot = False    # True -> every bot gets its OWN room (production desync)
        self.team_group_id = '6534489873065906362'   # must pass _is_valid_group_id (no a_ prefix)
        self.team_code = '5551234'

        # control knobs
        self.match_found_after = 1.5     # seconds after the bot's startup packet
        self.end_match_after = 6.0       # seconds after UDP startup before MATCH_END
        self.send_goal = None            # optional override

        # Armed-session model + loss injection (2026-12-14 stuck-join2/4):
        # the real server only sends own-state (2001) to clients that sent
        # the cmd0x65 session auth AND completed the 447/448 join — join
        # alone yields player-join (101) frames but never a spawn (the
        # documented 'never armed' failure). The *_loss_quota knobs drop
        # the FIRST such datagram of the first N distinct clients so the
        # offline harness can reproduce the partial-spawn failure.
        self.auth_loss_quota = 0
        self.join_loss_quota = 0
        self._auth_seen: Dict[str, int] = {}
        self._join_seen: Dict[str, set] = {}
        self._authed_addrs: set = set()
        self._joined_addrs: set = set()
        self._join101_sent: set = set()
        self._own_state_sent: set = set()
        self._addr_uid: Dict[str, int] = {}
        self._addr_map: Dict[str, tuple] = {}
        self._addr_sid: Dict[str, int] = {}   # compact room-local sid (1..64)
        self._others_sent = False

        self._tcp_server: Optional[asyncio.AbstractServer] = None
        self._udp_transport = None
        self._connected: Dict[int, asyncio.StreamWriter] = {}
        self.leader_uid: Optional[int] = None
        self._udp_clients: Dict[str, dict] = {}
        self._stop = asyncio.Event()

    # ---------------------------------------------------------------- events
    def log(self, kind: str, **kw):
        ev = {'t': time.time(), 'kind': kind}
        ev.update(kw)
        self.events.append(ev)

    def udp_events(self, kind: str):
        return [e for e in self.events if e['kind'] == kind]

    # ------------------------------------------------------------------- TCP
    async def start(self):
        self._tcp_server = await asyncio.start_server(self._handle_tcp, '127.0.0.1', self.tcp_port)
        self.tcp_port = self._tcp_server.sockets[0].getsockname()[1]

        loop = asyncio.get_running_loop()

        class _Proto(asyncio.DatagramProtocol):
            def connection_made(proto, transport):
                self._udp_transport = transport
                self.udp_port = transport.get_extra_info('sockname')[1]

            def datagram_received(proto, data, addr):
                async def _safe():
                    try:
                        await self._handle_udp(data, addr, loop, proto)
                    except Exception as e:
                        self.log('mock_udp_error', err=repr(e))
                asyncio.create_task(_safe())

        self._udp_transport, _ = await loop.create_datagram_endpoint(_Proto, local_addr=('127.0.0.1', self.udp_port))
        return self

    async def stop(self):
        self._stop.set()
        for w in list(self._connected.values()):
            try:
                w.close()
            except Exception:
                pass
        if self._tcp_server:
            self._tcp_server.close()
            try:
                await self._tcp_server.wait_closed()
            except Exception:
                pass
        if self._udp_transport:
            self._udp_transport.close()

    @property
    def addr(self):
        return f'127.0.0.1:{self.tcp_port}'

    async def _handle_tcp(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter):
        """The bot speaks two un-framed hex envelopes on one TCP stream:
             login/startup : '72xx' + uid16 + ts8 + '00000000' + len8 + cipherhex
             team layer    : '05xx' + 8 pad/len chars + cipherhex
        We only need to classify the first bytes, so parse opportunistically."""
        peer = writer.get_extra_info('peername')
        self.log('tcp_connect', peer=str(peer))
        buf = bytearray()
        uid = None
        try:
            while not self._stop.is_set():
                chunk = await asyncio.wait_for(reader.read(8192), timeout=120)
                if not chunk:
                    break
                buf.extend(chunk)
                while buf:
                    first = buf[0]
                    if first in (0x72, 0x92) or (0x65 <= first <= 0x95):
                        # startup packet: uid is plaintext at hex chars 4..20
                        if len(buf) < 20:
                            break
                        hexs = bytes(buf).hex()
                        try:
                            uid = int(hexs[4:20], 16)
                        except Exception:
                            uid = None
                        if uid:
                            self.register_uid(uid, writer)
                            self.log('startup_packet', uid=uid, size=len(buf))
                            asyncio.create_task(self._maybe_match_found(writer, uid))
                        buf.clear()
                        break
                    if first == 0x05:
                        if len(buf) < 12:
                            break
                        hexs = bytes(buf).hex()
                        try:
                            body_len = int(hexs[8:12], 16)
                        except Exception:
                            body_len = 0
                        total = 12 + body_len * 2
                        if len(buf) < total:
                            break
                        frame = bytes(buf[:total])
                        del buf[:total]
                        await self._on_team_frame(frame, writer, uid)
                        continue
                    if first == 0x02:          # keep-alive (2 bytes)
                        del buf[:2]
                        continue
                    # unknown byte: drop it so we cannot wedge the loop
                    self.log('tcp_unknown_byte', byte=hex(first))
                    del buf[:1]
        except (asyncio.TimeoutError, ConnectionResetError):
            pass
        except Exception as e:
            self.log('tcp_error', err=str(e))
        finally:
            self.log('tcp_close', uid=uid)
            try:
                writer.close()
            except Exception:
                pass

    async def _on_team_frame(self, frame: bytes, writer, uid):
        hexs = frame.hex()
        self.log('team_packet', uid=uid, size=len(frame), head=hexs[:16])
        # identify the sub-command by decrypting the payload
        sub = None
        try:
            body = bytes.fromhex(hexs[12:])
            key = bytes.fromhex(self.team_aes_key) if getattr(self, 'team_aes_key', None) else None
            if key:
                plain = E._sync_tea_cbc_decrypt(body, key) if False else None
            sub = None
        except Exception:
            sub = None
        # first 0x05 packet of a squad == leader's create_team
        if uid is not None and (self.leader_uid is None):
            self.leader_uid = uid
            self.log('create_team_seen', uid=uid)
            await self._broadcast_roster(exclude=uid)
        else:
            self.log('team_packet_followup', uid=uid)


    def _known_uids(self):
        return sorted(self._connected.keys())

    async def _maybe_match_found(self, writer: asyncio.StreamWriter, uid: int):
        await asyncio.sleep(self.match_found_after)
        send = self.mode == 'all'
        if self.mode == 'leader-only':
            send = (uid == (self.leader_uid if self.leader_uid is not None else min(self._connected.keys())))
        if self.mode == 'none':
            send = False
        if not send:
            self.log('match_found_withheld', uid=uid)
            return
        code = self.match_code
        key = self.udp_key
        if self.room_per_bot:
            # distinct, VALID layout mask per bot -> each bot is told a different room
            _masks = ['0122234', '0122324', '0122342', '0123224', '0123242', '0123422']
            code = _masks[uid % len(_masks)]
            key = f'{uid:032x}'[:32]
        frame = _match_found_frame(uid, code, f'127.0.0.1:{self.udp_port}', key, self.token)
        try:
            writer.write(frame)
            await writer.drain()
            self.log('match_found_sent', uid=uid, code=code, key=key)
        except Exception as e:
            self.log('match_found_failed', uid=uid, err=str(e))

    def register_uid(self, uid: int, writer):
        self._connected[int(uid)] = writer

    async def _broadcast_roster(self, exclude=None):
        """Garena pushes the team roster to every member -> each bot accepts the invite."""
        uids = sorted(self._connected.keys())
        for uid, w in list(self._connected.items()):
            if uid == exclude or w is None:
                continue
            try:
                inviter = self.leader_uid or (uids[0] if uids else 1)
                frame = _team_roster_frame(inviter, uids, self.team_code, self.team_group_id)
                w.write(frame)
                await w.drain()
                self.log('roster_pushed', uid=uid, members=uids)
            except Exception as e:
                self.log('roster_push_failed', uid=uid, err=str(e))

    # ------------------------------------------------------------------- UDP
    def _vi(self, n: int) -> bytes:
        out = bytearray()
        while True:
            b = n & 0x7F
            n >>= 7
            if n:
                out.append(b | 0x80)
            else:
                out.append(b)
                return bytes(out)

    @staticmethod
    def _own_state_content(slot: int, pos) -> bytes:
        """Server-style cmd2001 body the client's _on_own_state expects:
        varints [0, 2, slot, zz(x), zz(y), zz(z), stick(3), move(2),
        vel(3), physx_state, physx_pose] -> v[0]=0, v[1]=2, v[2]=slot,
        v[3..5]=pos, v[12]=vel_y, v[14]=physx_state (len(v) >= 16)."""
        b = bytearray()
        b += E._sync_uleb_encode(0)
        b += E._sync_uleb_encode(2)
        b += E._sync_uleb_encode(int(slot) & 0xFF)
        for v in pos:
            b += E._sync_zigzag_encode(int(round(v)))
        for _ in range(3):                      # stick xyz
            b += E._sync_zigzag_encode(0)
        for _ in range(2):                      # move input
            b += E._sync_zigzag_encode(0)
        for _ in range(3):                      # vel xyz (v12 = vel_y)
            b += E._sync_zigzag_encode(0)
        b += E._sync_uleb_encode(0)             # v14 physx_state
        b += E._sync_uleb_encode(0)             # v15 physx_pose
        return bytes(b)

    async def _server_push_join_and_state(self, saddr: str, addr, key: bytes, nr):
        """Model the real server: join processed -> cmd101 identity to all;
        session armed (auth) + joined -> cmd2001 own-state so the client
        spawns. Idempotent per client."""
        if saddr not in self._joined_addrs:
            return
        uid = self._addr_uid.get(saddr, 900000000 + (addr[1] % 10000000))
        _sid = self._addr_sid.get(saddr, 1)
        if saddr not in self._join101_sent:
            self._join101_sent.add(saddr)
            name = b'BOT'
            full = (int(uid) & 0xFFFFFF00) | (_sid & 0xFF)
            body = (self._vi(uid) + self._vi(0) + self._vi(full)
                    + self._vi(len(name) << 1) + name)
            try:
                pkt = E._sync_build_packet(101, nr, 0, 101, None, 1, body, key)
                self._udp_transport.sendto(pkt, addr)
                self.log('udp_send_player_join', addr=saddr, uid=uid)
            except Exception as e:
                self.log('udp_send_101_failed', err=str(e))
        if saddr in self._authed_addrs and saddr not in self._own_state_sent:
            self._own_state_sent.add(saddr)
            if len(self._own_state_sent) >= 4 and not self._others_sent:
                self._others_sent = True
                self._broadcast_other_states(key, nr)
            idx = len([a for a in self._own_state_sent]) % 8
            pos = [128749 + idx * 60, 15456, 590657 + idx * 60]
            try:
                pkt = E._sync_build_packet(
                    E.AUTO_MOVE_MSG_KEYS[0], nr, 0, 2000 + 1, None, 1,
                    self._own_state_content(idx, pos), key)
                self._udp_transport.sendto(pkt, addr)
                self.log('udp_send_own_state', addr=saddr, uid=uid, slot=idx)
            except Exception as e:
                self.log('udp_send_2001_failed', err=str(e))

    def _broadcast_other_states(self, key: bytes, nr):
        """cmd2012 snapshot of the OTHER players to every armed client so
        the engine's squad-formation input path is exercised offline."""
        try:
            for saddr, addr in list(self._addr_map.items()):
                if saddr not in self._own_state_sent:
                    continue
                my_uid = self._addr_uid.get(saddr)
                body = bytearray(b"\x00\x00")
                n = 0
                for other_saddr, other_uid in self._addr_uid.items():
                    if other_uid == my_uid or other_saddr not in self._own_state_sent:
                        continue
                    sid = self._addr_sid.get(other_saddr, 0)
                    if not (1 <= sid <= 64):
                        continue
                    # every client must know the OTHER players' identities
                    # (cmd101) — the roster feeds formation's sid->uid map
                    try:
                        oname = b'BOT'
                        ofull = (int(other_uid) & 0xFFFFFF00) | (sid & 0xFF)
                        obody = (self._vi(other_uid) + self._vi(0)
                                 + self._vi(ofull)
                                 + self._vi(len(oname) << 1) + oname)
                        opkt = E._sync_build_packet(101, nr, 0, 101, None, 1,
                                                    obody, key)
                        self._udp_transport.sendto(opkt, addr)
                    except Exception:
                        pass
                    x = 128749 + (n * 120)
                    z = 590657 + (n * 120)
                    body.append(sid)
                    for v in (x, 15456, z, 0, 0, 0):
                        body += E._sync_zigzag_encode(int(v))
                    body += bytes(5)
                    body += E._sync_uleb_encode(0)
                    body.append(0)
                    n += 1
                if n:
                    # msg_key is a single byte; cmd stays2012 in the header
                    pkt = E._sync_build_packet(2012 & 0xFF, nr, 0, 2012,
                                               None, 1, bytes(body), key)
                    self._udp_transport.sendto(pkt, addr)
                    self.log("udp_send_other_states", addr=saddr, players=n)
        except Exception as e:
            self.log("udp_send_2012_failed", err=str(e))

    async def _handle_udp(self, data: bytes, addr, loop, proto):
        # cmd0x65 match auth is plaintext (not a framed packet)
        if data and data[0] == 0x65:
            saddr = str(addr)
            uid = int.from_bytes(data[2:10], 'big') if len(data) >= 11 else None
            if uid:
                self._addr_uid[saddr] = uid
                self._addr_map[saddr] = addr
                if saddr not in self._addr_sid:
                    self._addr_sid[saddr] = min(64, len(self._addr_sid) + 1)
            n = self._auth_seen.get(saddr, 0) + 1
            self._auth_seen[saddr] = n
            if n == 1 and self.auth_loss_quota > 0:
                self.auth_loss_quota -= 1
                self.log('udp_auth_dropped', addr=saddr, uid=uid)
                return
            first = saddr not in self._authed_addrs
            self._authed_addrs.add(saddr)
            if first:
                self.log('udp_auth', addr=saddr, uid=uid)
                _, nr = E._sync_layouts_from_mask(self.match_code)
                await self._server_push_join_and_state(
                    saddr, addr, bytes.fromhex(self.udp_key), nr)
            return
        key = bytes.fromhex(self.udp_key)
        frame = E._sync_decode_packet(data, key, self.match_code, needed_cmds=None)
        if not frame:
            self.log('udp_undecodable', size=len(data), head=data[:6].hex())
            return
        cmd = frame['cmd']
        kind = E._sync_classify(frame)
        self.log('udp_in', cmd=cmd, cls=kind, size=len(data))
        _, nr = E._sync_layouts_from_mask(self.match_code)

        if kind == 'HELLO':
            reply = E._sync_build_packet(104, nr, 0, 2, None, 1, b'\x01\x00', key)
            self._udp_transport.sendto(reply, addr)
            self.log('udp_hello_reply', addr=str(addr))
            self._udp_clients[str(addr)] = {'joined': time.time(), 'moves': 0}
            asyncio.create_task(self._match_lifecycle(str(addr), addr, key, nr, proto))
            return

        if kind in ('ACK', 'PING', 'JOIN_MATCH'):
            reply = E._sync_reply_for(frame, key, self.match_code)[1]
            if reply:
                self._udp_transport.sendto(reply, addr)
            return

        if cmd == E.MSG_PLAYER_STATE_SYNC:
            cl = self._udp_clients.get(str(addr))
            if cl:
                cl['moves'] += 1
            return

        if cmd in (447, 448):
            saddr = str(addr)
            parts = self._join_seen.setdefault(saddr, set())
            if cmd == 447 and not parts and self.join_loss_quota > 0:
                # first join datagram of this client is lost: the server
                # never sees the join until the engine retransmits it
                self.join_loss_quota -= 1
                self.log('udp_join_dropped', addr=saddr, cmd=cmd)
                return
            parts.add(cmd)
            self.log('udp_startup', cmd=cmd, addr=saddr,
                     attempt=len(parts))
            if {447, 448} <= parts:
                self._joined_addrs.add(saddr)
                await self._server_push_join_and_state(saddr, addr, key, nr)
            return

        self.log('udp_other', cmd=cmd, addr=str(addr))

    async def _match_lifecycle(self, key_addr, addr, key, nr, proto):
        await asyncio.sleep(self.end_match_after)
        try:
            end = E._sync_build_packet(103, nr, 0, 103, None, 1, b'\x01\x02\x03\x04\x00\x00\x00\x00', key)
            self._udp_transport.sendto(end, addr)
            self.log('match_end_sent', addr=str(addr), code=self.match_code)
        except Exception as e:
            self.log('match_end_failed', err=str(e))
