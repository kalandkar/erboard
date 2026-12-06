from __future__ import annotations

import io
import sys
from unittest.mock import patch

import pytest

from erboard.reporting import encode_qr_matrix, render_terminal_qr

# GF(256) with primitive polynomial 0x11D for independent Reed-Solomon syndrome checks.
_EXP = [0] * 512
_LOG = [0] * 256
_x = 1
for _i in range(255):
    _EXP[_i] = _x
    _LOG[_x] = _i
    _x <<= 1
    if _x & 0x100:
        _x ^= 0x11D
for _i in range(255, 512):
    _EXP[_i] = _EXP[_i - 255]


def _gf_mul(a: int, b: int) -> int:
    if a == 0 or b == 0:
        return 0
    return _EXP[_LOG[a] + _LOG[b]]


def _rs_syndrome(codewords: list[int], ec_count: int) -> list[int]:
    """Evaluate block polynomial at alpha^0 .. alpha^(ec_count - 1) over GF(256)."""
    syndromes: list[int] = []
    for i in range(ec_count):
        val = 0
        root = _EXP[i]
        for cw in codewords:
            val = _gf_mul(val, root) ^ cw
        syndromes.append(val)
    return syndromes


def _bch_format_remainder(raw15: int) -> int:
    rem = raw15
    for shift in range(4, -1, -1):
        if rem & (1 << (shift + 10)):
            rem ^= 0x537 << shift
    return rem


def _mask_bit(mask_id: int, r: int, c: int) -> bool:
    if mask_id == 0:
        return (r + c) % 2 == 0
    if mask_id == 1:
        return r % 2 == 0
    if mask_id == 2:
        return c % 3 == 0
    if mask_id == 3:
        return (r + c) % 3 == 0
    if mask_id == 4:
        return (r // 2 + c // 3) % 2 == 0
    if mask_id == 5:
        return ((r * c) % 2) + ((r * c) % 3) == 0
    if mask_id == 6:
        return (((r * c) % 2) + ((r * c) % 3)) % 2 == 0
    if mask_id == 7:
        return (((r + c) % 2) + ((r * c) % 3)) % 2 == 0
    raise AssertionError(f"Invalid mask id: {mask_id}")


_VERSION_LAYOUT = {
    1: (19, 7, 1, ()),
    2: (34, 10, 1, (6, 18)),
    3: (55, 15, 1, (6, 22)),
    4: (80, 20, 1, (6, 26)),
    5: (108, 26, 1, (6, 30)),
    6: (136, 18, 2, (6, 34)),
}


def _decode_qr_matrix(matrix: list[list[bool]]) -> str:
    """Independently verify format BCH, RS syndromes, and decode Byte-Mode payload."""
    size = len(matrix)
    assert all(len(row) == size for row in matrix)
    version = (size - 17) // 4
    assert version in _VERSION_LAYOUT

    # 1. Read both format information strips and verify BCH(15, 5) syndrome == 0
    strip1 = [
        (8, 0),
        (8, 1),
        (8, 2),
        (8, 3),
        (8, 4),
        (8, 5),
        (8, 7),
        (8, 8),
        (7, 8),
        (5, 8),
        (4, 8),
        (3, 8),
        (2, 8),
        (1, 8),
        (0, 8),
    ]
    strip2 = [
        (size - 1, 8),
        (size - 2, 8),
        (size - 3, 8),
        (size - 4, 8),
        (size - 5, 8),
        (size - 6, 8),
        (size - 7, 8),
        (8, size - 8),
        (8, size - 7),
        (8, size - 6),
        (8, size - 5),
        (8, size - 4),
        (8, size - 3),
        (8, size - 2),
        (8, size - 1),
    ]

    fmt1 = 0
    for r, c in strip1:
        fmt1 = (fmt1 << 1) | int(matrix[r][c])
    fmt2 = 0
    for r, c in strip2:
        fmt2 = (fmt2 << 1) | int(matrix[r][c])
    assert fmt1 == fmt2

    raw15 = fmt1 ^ 0x5412
    assert _bch_format_remainder(raw15) == 0
    data5 = raw15 >> 10
    ecc_bits = (data5 >> 3) & 0b11
    mask_id = data5 & 0b111
    assert ecc_bits == 0b01  # ECC Level L

    # 2. Build function-module map to extract and unmask data bits
    total_data_cw, ec_cw_per_block, num_blocks, align_coords = _VERSION_LAYOUT[version]
    is_func = [[False] * size for _ in range(size)]
    for r0, c0 in ((0, 0), (0, size - 7), (size - 7, 0)):
        for r in range(max(0, r0 - 1), min(size, r0 + 8)):
            for c in range(max(0, c0 - 1), min(size, c0 + 8)):
                is_func[r][c] = True
    for i in range(8, size - 8):
        is_func[6][i] = True
        is_func[i][6] = True
    for rc in align_coords:
        for cc in align_coords:
            overlaps = any(
                (r < 8 and c < 8) or (r < 8 and c >= size - 8) or (r >= size - 8 and c < 8)
                for r in range(rc - 2, rc + 3)
                for c in range(cc - 2, cc + 3)
            )
            if not overlaps:
                for r in range(rc - 2, rc + 3):
                    for c in range(cc - 2, cc + 3):
                        is_func[r][c] = True
    is_func[4 * version + 9][8] = True
    for r, c in strip1 + strip2:
        is_func[r][c] = True

    bits: list[int] = []
    col = size - 1
    upward = True
    while col > 0:
        if col == 6:
            col -= 1
        rows = range(size - 1, -1, -1) if upward else range(size)
        for row in rows:
            for dc in (0, -1):
                c = col + dc
                if not is_func[row][c]:
                    bit = int(matrix[row][c]) ^ int(_mask_bit(mask_id, row, c))
                    bits.append(bit)
        col -= 2
        upward = not upward

    total_cw = total_data_cw + ec_cw_per_block * num_blocks
    codewords = [sum(bits[i * 8 + b] << (7 - b) for b in range(8)) for i in range(total_cw)]

    # 3. De-interleave blocks and verify Reed-Solomon syndromes == 0
    block_data_cw = total_data_cw // num_blocks
    data_blocks: list[list[int]] = [[] for _ in range(num_blocks)]
    ec_blocks: list[list[int]] = [[] for _ in range(num_blocks)]

    idx = 0
    for _ in range(block_data_cw):
        for b in range(num_blocks):
            data_blocks[b].append(codewords[idx])
            idx += 1
    for _ in range(ec_cw_per_block):
        for b in range(num_blocks):
            ec_blocks[b].append(codewords[idx])
            idx += 1

    for b in range(num_blocks):
        assert _rs_syndrome(data_blocks[b] + ec_blocks[b], ec_cw_per_block) == [0] * ec_cw_per_block

    # 4. Reassemble data bitstream and decode Byte-Mode payload
    data_bytes = [cw for block in data_blocks for cw in block]
    data_bits = [(byte >> shift) & 1 for byte in data_bytes for shift in range(7, -1, -1)]
    mode = sum(data_bits[i] << (3 - i) for i in range(4))
    assert mode == 0b0100  # Byte mode
    char_count = sum(data_bits[4 + i] << (7 - i) for i in range(8))
    payload = bytes(
        sum(data_bits[12 + k * 8 + b] << (7 - b) for b in range(8)) for k in range(char_count)
    )
    return payload.decode("utf-8")


@pytest.mark.parametrize(
    ("length", "expected_size"),
    [
        (10, 21),
        (30, 25),
        (50, 29),
        (75, 33),
        (100, 37),
        (130, 41),
        (134, 41),
    ],
)
def test_encode_qr_matrix_versions_1_to_6_sizes_and_decode(length: int, expected_size: int) -> None:
    payload = "a" * length
    matrix = encode_qr_matrix(payload)
    assert len(matrix) == expected_size
    assert all(len(row) == expected_size for row in matrix)
    assert _decode_qr_matrix(matrix) == payload


@pytest.mark.parametrize(
    ("payload", "expected_size"),
    [
        ("http://192.168.1.42:8765/defects", 25),
        ("http://192.168.1.42:8765/signals", 25),
        ("http://192.168.100.254:18765/defects?view=triage&severity=high", 33),
        (
            "http://team-standup-host.internal.example.org:8765/signals"
            "?project=engineering-review-board&tab=contributors&filter=recent",
            41,
        ),
        ("http://192.168.1.42:8765/defects#café", 29),
    ],
)
def test_encode_qr_matrix_structural_invariants_and_url_roundtrip(
    payload: str, expected_size: int
) -> None:
    matrix = encode_qr_matrix(payload)
    size = len(matrix)
    assert size == expected_size
    version = (size - 17) // 4

    # 1. Three 7x7 finder patterns + 1-module white separators
    for r0, c0 in ((0, 0), (0, size - 7), (size - 7, 0)):
        for dr in range(7):
            for dc in range(7):
                expected = dr in (0, 6) or dc in (0, 6) or (2 <= dr <= 4 and 2 <= dc <= 4)
                assert matrix[r0 + dr][c0 + dc] is expected
        for dr in range(-1, 8):
            for dc in range(-1, 8):
                r, c = r0 + dr, c0 + dc
                if 0 <= r < size and 0 <= c < size and not (0 <= dr <= 6 and 0 <= dc <= 6):
                    assert matrix[r][c] is False

    # 2. Alternating timing patterns on row 6 and column 6
    for i in range(8, size - 8):
        assert matrix[6][i] is (i % 2 == 0)
        assert matrix[i][6] is (i % 2 == 0)

    # 3. Dark module at (4 * version + 9, 8)
    assert matrix[4 * version + 9][8] is True

    # 4. Mathematical end-to-end decode verification (BCH + RS + Byte mode)
    assert _decode_qr_matrix(matrix) == payload


def test_encode_qr_matrix_rejects_empty_and_oversized_payloads() -> None:
    with pytest.raises(ValueError, match="non-empty"):
        encode_qr_matrix("")

    with pytest.raises(ValueError, match="134"):
        encode_qr_matrix("x" * 135)

    # Multi-byte UTF-8 exceeds 134 bytes even with fewer than 134 code points
    with pytest.raises(ValueError, match="134"):
        encode_qr_matrix("é" * 68)


def test_render_terminal_qr_unicode_ascii_ansi_and_fallback() -> None:
    url = "http://192.168.1.42:8765/defects"

    unicode_ansi = render_terminal_qr(url, use_unicode=True, use_ansi=True)
    assert unicode_ansi
    assert any(ch in unicode_ansi for ch in ("█", "▀", "▄"))
    lines = unicode_ansi.splitlines()
    assert all(line.startswith("    \x1b[30;107m") and line.endswith("\x1b[0m") for line in lines)

    ascii_plain = render_terminal_qr(url, use_unicode=False, use_ansi=False, indent="  ")
    assert ascii_plain
    assert "##" in ascii_plain
    assert "▀" not in ascii_plain
    assert "▄" not in ascii_plain
    assert "█" not in ascii_plain
    assert "\x1b[" not in ascii_plain
    assert all(line.startswith("  ") for line in ascii_plain.splitlines())

    ascii_ansi = render_terminal_qr(url, use_unicode=False, use_ansi=True)
    assert "##" in ascii_ansi
    assert all(
        line.startswith("    \x1b[30;107m") and line.endswith("\x1b[0m")
        for line in ascii_ansi.splitlines()
    )

    # Auto-detect encoding from sys.stderr
    utf8_stream = io.TextIOWrapper(io.BytesIO(), encoding="utf-8")
    with patch.object(sys, "stderr", utf8_stream):
        auto_utf8 = render_terminal_qr(url, use_ansi=False)
        assert any(ch in auto_utf8 for ch in ("█", "▀", "▄"))

    ascii_stream = io.TextIOWrapper(io.BytesIO(), encoding="ascii")
    with patch.object(sys, "stderr", ascii_stream):
        auto_ascii = render_terminal_qr(url, use_ansi=False)
        assert "##" in auto_ascii

    # Oversized and empty payloads degrade gracefully to ""
    assert render_terminal_qr("x" * 135) == ""
    assert render_terminal_qr("") == ""
