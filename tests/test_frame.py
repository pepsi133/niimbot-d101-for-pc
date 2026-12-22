import pytest

from niimbot_d101.frame import Frame, FrameReader, build


def test_every_recorded_frame_rebuilds(job_frames):
    assert len(job_frames) == 82
    for _, raw in job_frames:
        assert build(raw[2], raw[4:-3]) == raw


def test_reader_survives_a_split_at_every_byte(job_frames):
    stream = b"".join(raw for _, raw in job_frames)
    expected = [Frame(raw[2], raw[4:-3]) for _, raw in job_frames]
    for cut in range(len(stream) + 1):
        reader = FrameReader()
        assert reader.feed(stream[:cut]) + reader.feed(stream[cut:]) == expected
        assert reader.dropped == 0


def test_reader_byte_by_byte(job_frames):
    reader = FrameReader()
    got = [f for _, raw in job_frames for b in raw for f in reader.feed(bytes([b]))]
    assert [f.encode() for f in got] == [raw for _, raw in job_frames]


def test_reader_skips_noise_and_a_damaged_frame():
    good = build(0xDC, b"\x01")
    damaged = bytearray(good)
    damaged[5] ^= 0xFF
    reader = FrameReader()
    assert reader.feed(b"\x00\x55" + bytes(damaged) + b"\x01" + good) == [Frame(0xDC, b"\x01")]
    assert reader.dropped > 0


def test_build_refuses_oversized_data():
    with pytest.raises(ValueError):
        build(0x85, bytes(256))
