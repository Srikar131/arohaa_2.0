"""G.711 mu-law to and from 16-bit PCM (ITU-T G.711), so the SIP harness can read and write RTP without extra
packages."""

from __future__ import annotations

import struct
from array import array
from typing import Final

_BIAS: Final = 0x84
_CLIP: Final = 32635


def _linear_to_ulaw(sample: int) -> int:
    sign = 0x80 if sample < 0 else 0x00
    magnitude = min(-sample if sample < 0 else sample, _CLIP) + _BIAS
    exponent = 7
    mask = 0x4000
    while exponent > 0 and not (magnitude & mask):
        exponent -= 1
        mask >>= 1
    mantissa = (magnitude >> (exponent + 3)) & 0x0F
    return ~(sign | (exponent << 4) | mantissa) & 0xFF


def _ulaw_to_linear(byte: int) -> int:
    inverted = ~byte & 0xFF
    sign = inverted & 0x80
    exponent = (inverted >> 4) & 0x07
    mantissa = inverted & 0x0F
    magnitude = ((mantissa << 3) + _BIAS) << exponent
    return (_BIAS - magnitude) if sign else (magnitude - _BIAS)


_ULAW_DECODE: Final = tuple(_ulaw_to_linear(value) for value in range(256))
_ULAW_ENCODE: Final = bytes(_linear_to_ulaw(value - 32768) for value in range(0, 65536, 4))


def pcm_to_ulaw(pcm: bytes) -> bytes:
    """Encode 16-bit little-endian PCM to mu-law, one byte per sample."""
    samples = struct.unpack(f"<{len(pcm) // 2}h", pcm)
    return bytes(_ULAW_ENCODE[(sample + 32768) >> 2] for sample in samples)


def ulaw_to_pcm(ulaw: bytes) -> bytes:
    """Decode mu-law to 16-bit little-endian PCM."""
    decoded = array("h", (_ULAW_DECODE[byte] for byte in ulaw))
    return decoded.tobytes()


def ulaw_silence(samples: int) -> bytes:
    """Mu-law bytes for digital silence."""
    return bytes([_ULAW_ENCODE[(0 + 32768) >> 2]]) * samples
