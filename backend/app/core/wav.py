"""PCM16 WAV validation mirroring lib/server/wav.ts."""

from __future__ import annotations

import struct
from dataclasses import dataclass

MAX_WAV_BYTES = 10 * 1024 * 1024


@dataclass(frozen=True)
class WavInfo:
    seconds: float
    sample_rate: int
    channels: int
    bits_per_sample: int
    data_bytes: int


def inspect_wav(data: bytes) -> WavInfo:
    if len(data) < 44 or len(data) > MAX_WAV_BYTES:
        raise ValueError("WAV_SIZE")
    if data[0:4] != b"RIFF" or data[8:12] != b"WAVE":
        raise ValueError("INVALID_WAV")

    pos = 12
    fmt: tuple[int, int, int, int, int] | None = None
    data_bytes = 0
    total_len = len(data)

    while pos + 8 <= total_len:
        chunk_id = data[pos : pos + 4]
        chunk_size = struct.unpack_from("<I", data, pos + 4)[0]
        start = pos + 8
        if chunk_size > total_len - start:
            raise ValueError("BAD_WAV_CHUNK")
        if chunk_id == b"fmt ":
            if chunk_size < 16:
                raise ValueError("BAD_WAV_FMT")
            audio_fmt, channels, sample_rate, byte_rate, _block_align, bits = struct.unpack_from(
                "<HHIIHH", data, start
            )
            fmt = (audio_fmt, channels, sample_rate, byte_rate, bits)
        elif chunk_id == b"data":
            data_bytes += chunk_size
        pos = start + chunk_size + (chunk_size % 2)

    if fmt is None:
        raise ValueError("WAV_PCM16_REQUIRED")
    audio_fmt, channels, sample_rate, byte_rate, bits = fmt
    if (
        audio_fmt != 1
        or bits != 16
        or channels < 1
        or channels > 2
        or sample_rate < 8000
        or sample_rate > 48000
        or data_bytes == 0
        or byte_rate != sample_rate * channels * 2
    ):
        raise ValueError("WAV_PCM16_REQUIRED")

    seconds = data_bytes / byte_rate
    if seconds < 0.1 or seconds > 120.0:
        raise ValueError("AUDIO_DURATION_LIMIT")

    return WavInfo(
        seconds=seconds,
        sample_rate=sample_rate,
        channels=channels,
        bits_per_sample=bits,
        data_bytes=data_bytes,
    )
