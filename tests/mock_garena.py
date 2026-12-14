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
                    if first == 0x72 or first == 0x92:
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
    async def _handle_udp(self, data: bytes, addr, loop, proto):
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
            self.log('udp_startup', cmd=cmd, addr=str(addr))
            return

        self.log('udp_other', cmd=cmd, addr=str(addr))

    async def _match_lifecycle(self, key_addr, addr, key, nr, proto):
        await asyncio.sleep(self.end_match_after)
        try:
            end = E._sync_build_packet(103, nr, 0, 103, None, 1, b'\x01\x02\x03\x04\x00\x00\x00\x00', key)
            proto._transport.sendto(end, addr)
            self.log('match_end_sent', addr=str(addr), code=self.match_code)
        except Exception as e:
            self.log('match_end_failed', err=str(e))
