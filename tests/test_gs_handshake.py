import asyncio
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import br_engine as br


class _FakeWriter:
    def __init__(self):
        self.data = b''
        self.drains = 0

    def write(self, b):
        self.data += bytes(b)

    async def drain(self):
        self.drains += 1


def test_gs_envelope_frame_bytes():
    w = _FakeWriter()
    br._FUNC_WRITERS['gs-test-uid'] = w
    old = br.GS_HANDSHAKE_ENABLED
    br.GS_HANDSHAKE_ENABLED = True   # default is OFF; this tests the A/B path
    try:
        key = b'\x11' * 16
        iv = b'\x22' * 16
        ok = asyncio.run(br.gs_send_frame('gs-test-uid', br.GS_JOIN_READY, key, iv, 'NA'))
        assert ok is True
        assert w.drains == 1
        expected = br.create_packet(
            br.create_proto({1: br.GS_JOIN_READY}).hex(),
            br._sq_prefix('05', 'NA'), key, iv)
        assert w.data == expected, 'frame must be the room-framed {1:20} envelope'
        # pre-encryption payload is exactly protobuf field1=20 (tag 0x16, value 20)
        assert br.create_proto({1: br.GS_JOIN_READY}) == b'\x08\x14'
    finally:
        br.GS_HANDSHAKE_ENABLED = old
        br._FUNC_WRITERS.pop('gs-test-uid', None)


def test_gs_ids_confirmed_from_metadata():
    assert br.GS_JOIN_READY == 20
    assert br.GS_START_GAME_READY == 18
    # default OFF: first live test showed no server effect (env-gated A/B only)
    assert br.GS_HANDSHAKE_ENABLED is False


def test_gs_disabled_flag_sends_nothing():
    old = br.GS_HANDSHAKE_ENABLED
    br.GS_HANDSHAKE_ENABLED = False
    try:
        w = _FakeWriter()
        br._FUNC_WRITERS['gs-test-uid'] = w
        ok = asyncio.run(br.gs_send_frame('gs-test-uid', 18, b'\x11' * 16, b'\x22' * 16, 'NA'))
        assert ok is False
        assert w.data == b''
    finally:
        br.GS_HANDSHAKE_ENABLED = old
        br._FUNC_WRITERS.pop('gs-test-uid', None)


def test_gs_missing_writer_returns_false():
    ok = asyncio.run(br.gs_send_frame('definitely-not-registered', 18, b'\x11' * 16, b'\x22' * 16, 'NA'))
    assert ok is False


if __name__ == '__main__':
    test_gs_envelope_frame_bytes()
    test_gs_ids_confirmed_from_metadata()
    test_gs_disabled_flag_sends_nothing()
    test_gs_missing_writer_returns_false()
    print('test_gs_handshake: 4/4 OK')
