from __future__ import annotations

import sys
from dataclasses import dataclass


@dataclass(frozen=True)
class _VersionSpec:
    version: int
    size: int
    total_data_codewords: int
    ec_codewords_per_block: int
    num_blocks: int
    block_data_codewords: int
    max_byte_payload: int
    alignment_coords: tuple[int, ...]


# ISO/IEC 18004 Version 1-6 parameters for Error Correction Level L (Byte Mode).
_VERSION_SPECS: tuple[_VersionSpec, ...] = (
    _VersionSpec(
        version=1,
        size=21,
        total_data_codewords=19,
        ec_codewords_per_block=7,
        num_blocks=1,
        block_data_codewords=19,
        max_byte_payload=17,
        alignment_coords=(),
    ),
    _VersionSpec(
        version=2,
        size=25,
        total_data_codewords=34,
        ec_codewords_per_block=10,
        num_blocks=1,
        block_data_codewords=34,
        max_byte_payload=32,
        alignment_coords=(6, 18),
    ),
    _VersionSpec(
        version=3,
        size=29,
        total_data_codewords=55,
        ec_codewords_per_block=15,
        num_blocks=1,
        block_data_codewords=55,
        max_byte_payload=53,
        alignment_coords=(6, 22),
    ),
    _VersionSpec(
        version=4,
        size=33,
        total_data_codewords=80,
        ec_codewords_per_block=20,
        num_blocks=1,
        block_data_codewords=80,
        max_byte_payload=78,
        alignment_coords=(6, 26),
    ),
    _VersionSpec(
        version=5,
        size=37,
        total_data_codewords=108,
        ec_codewords_per_block=26,
        num_blocks=1,
        block_data_codewords=108,
        max_byte_payload=106,
        alignment_coords=(6, 30),
    ),
    _VersionSpec(
        version=6,
        size=41,
        total_data_codewords=136,
        ec_codewords_per_block=18,
        num_blocks=2,
        block_data_codewords=68,
        max_byte_payload=134,
        alignment_coords=(6, 34),
    ),
)

_MAX_PAYLOAD_BYTES = _VERSION_SPECS[-1].max_byte_payload

# GF(256) lookup tables with primitive polynomial x^8 + x^4 + x^3 + x^2 + 1 (0x11D).
_GF_EXP = [0] * 512
_GF_LOG = [0] * 256


def _init_gf_tables() -> None:
    x = 1
    for i in range(255):
        _GF_EXP[i] = x
        _GF_LOG[x] = i
        x <<= 1
        if x & 0x100:
            x ^= 0x11D
    for i in range(255, 512):
        _GF_EXP[i] = _GF_EXP[i - 255]


_init_gf_tables()


def _gf_mul(a: int, b: int) -> int:
    if a == 0 or b == 0:
        return 0
    return _GF_EXP[_GF_LOG[a] + _GF_LOG[b]]


def _rs_generator_poly(degree: int) -> list[int]:
    gen = [1]
    for i in range(degree):
        nxt = [0] * (len(gen) + 1)
        factor = _GF_EXP[i]
        for j, coeff in enumerate(gen):
            nxt[j] ^= coeff
            nxt[j + 1] ^= _gf_mul(coeff, factor)
        gen = nxt
    return gen


def _rs_encode_block(data: list[int], ec_count: int) -> list[int]:
    gen = _rs_generator_poly(ec_count)
    buf = list(data) + [0] * ec_count
    for i in range(len(data)):
        lead = buf[i]
        if lead != 0:
            for j in range(1, len(gen)):
                buf[i + j] ^= _gf_mul(gen[j], lead)
    return buf[len(data) :]


def _select_version(payload_len: int) -> _VersionSpec:
    if payload_len <= 0:
        raise ValueError("QR payload must be non-empty.")
    for spec in _VERSION_SPECS:
        if payload_len <= spec.max_byte_payload:
            return spec
    raise ValueError(
        f"QR payload exceeds Version 6 ECC Level L capacity "
        f"({payload_len} > {_MAX_PAYLOAD_BYTES} bytes)."
    )


def _encode_byte_mode_codewords(payload: bytes, spec: _VersionSpec) -> list[int]:
    bits: list[int] = []

    def _append_bits(value: int, width: int) -> None:
        for shift in range(width - 1, -1, -1):
            bits.append((value >> shift) & 1)

    # Mode indicator: 0100 (Byte mode)
    _append_bits(0b0100, 4)
    # Character count indicator: 8 bits for Versions 1-9 in Byte mode
    _append_bits(len(payload), 8)
    for byte in payload:
        _append_bits(byte, 8)

    capacity_bits = spec.total_data_codewords * 8
    terminator_bits = min(4, capacity_bits - len(bits))
    bits.extend([0] * terminator_bits)

    while len(bits) % 8 != 0:
        bits.append(0)

    codewords = [
        sum(bits[i + bit] << (7 - bit) for bit in range(8)) for i in range(0, len(bits), 8)
    ]

    pad_bytes = (0xEC, 0x11)
    pad_idx = 0
    while len(codewords) < spec.total_data_codewords:
        codewords.append(pad_bytes[pad_idx & 1])
        pad_idx += 1

    return codewords


def _interleave_blocks(data_codewords: list[int], spec: _VersionSpec) -> list[int]:
    data_blocks: list[list[int]] = []
    ec_blocks: list[list[int]] = []
    offset = 0
    for _ in range(spec.num_blocks):
        block = data_codewords[offset : offset + spec.block_data_codewords]
        offset += spec.block_data_codewords
        data_blocks.append(block)
        ec_blocks.append(_rs_encode_block(block, spec.ec_codewords_per_block))

    interleaved: list[int] = []
    for col in range(spec.block_data_codewords):
        for block in data_blocks:
            interleaved.append(block[col])
    for col in range(spec.ec_codewords_per_block):
        for ec_block in ec_blocks:
            interleaved.append(ec_block[col])
    return interleaved


def _place_finder_and_separator(
    matrix: list[list[bool]],
    is_function: list[list[bool]],
    row0: int,
    col0: int,
) -> None:
    size = len(matrix)
    for dr in range(-1, 8):
        r = row0 + dr
        if not (0 <= r < size):
            continue
        for dc in range(-1, 8):
            c = col0 + dc
            if not (0 <= c < size):
                continue
            if 0 <= dr <= 6 and 0 <= dc <= 6:
                dark = dr in (0, 6) or dc in (0, 6) or (2 <= dr <= 4 and 2 <= dc <= 4)
            else:
                dark = False
            matrix[r][c] = dark
            is_function[r][c] = True


def _overlaps_finder(r_center: int, c_center: int, size: int) -> bool:
    for r in range(r_center - 2, r_center + 3):
        for c in range(c_center - 2, c_center + 3):
            if (r < 8 and c < 8) or (r < 8 and c >= size - 8) or (r >= size - 8 and c < 8):
                return True
    return False


def _place_alignment_pattern(
    matrix: list[list[bool]],
    is_function: list[list[bool]],
    r_center: int,
    c_center: int,
) -> None:
    for dr in range(-2, 3):
        for dc in range(-2, 3):
            r = r_center + dr
            c = c_center + dc
            matrix[r][c] = max(abs(dr), abs(dc)) in (0, 2)
            is_function[r][c] = True


def _place_function_patterns(spec: _VersionSpec) -> tuple[list[list[bool]], list[list[bool]]]:
    size = spec.size
    matrix = [[False] * size for _ in range(size)]
    is_function = [[False] * size for _ in range(size)]

    # Three 7x7 finder patterns + 1-module separators
    _place_finder_and_separator(matrix, is_function, 0, 0)
    _place_finder_and_separator(matrix, is_function, 0, size - 7)
    _place_finder_and_separator(matrix, is_function, size - 7, 0)

    # Timing patterns on row 6 and column 6
    for i in range(8, size - 8):
        dark = i % 2 == 0
        matrix[6][i] = dark
        is_function[6][i] = True
        matrix[i][6] = dark
        is_function[i][6] = True

    # Alignment patterns (5x5), skipping overlaps with finder patterns
    for r_center in spec.alignment_coords:
        for c_center in spec.alignment_coords:
            if not _overlaps_finder(r_center, c_center, size):
                _place_alignment_pattern(matrix, is_function, r_center, c_center)

    # Dark module at (4 * version + 9, 8)
    matrix[4 * spec.version + 9][8] = True
    is_function[4 * spec.version + 9][8] = True

    # Reserve format information strips
    for i in range(9):
        if i != 6:
            is_function[8][i] = True
            is_function[i][8] = True
    for i in range(size - 8, size):
        is_function[8][i] = True
    for i in range(size - 7, size):
        is_function[i][8] = True

    return matrix, is_function


def _place_codewords(
    matrix: list[list[bool]],
    is_function: list[list[bool]],
    codewords: list[int],
) -> None:
    size = len(matrix)
    bits: list[bool] = [bool((cw >> shift) & 1) for cw in codewords for shift in range(7, -1, -1)]
    bit_idx = 0
    col = size - 1
    upward = True

    while col > 0:
        if col == 6:
            col -= 1
        row_range = range(size - 1, -1, -1) if upward else range(size)
        for row in row_range:
            for dc in (0, -1):
                c = col + dc
                if not is_function[row][c]:
                    matrix[row][c] = bits[bit_idx] if bit_idx < len(bits) else False
                    bit_idx += 1
        col -= 2
        upward = not upward


def _mask_condition(mask_id: int, r: int, c: int) -> bool:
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
    raise ValueError(f"Unsupported mask id: {mask_id}")


def _compute_format_bits(mask_id: int) -> int:
    # ECC Level L indicator = 01 (2 bits) + 3-bit mask_id
    data5 = (0b01 << 3) | mask_id
    rem = data5 << 10
    for shift in range(4, -1, -1):
        if rem & (1 << (shift + 10)):
            rem ^= 0x537 << shift
    return ((data5 << 10) | rem) ^ 0x5412


def _write_format_info(matrix: list[list[bool]], mask_id: int) -> None:
    size = len(matrix)
    fmt = _compute_format_bits(mask_id)

    def _bit(idx: int) -> bool:
        return bool((fmt >> idx) & 1)

    # Copy 1: around top-left finder (bit 14 MSB -> bit 0 LSB)
    strip1_top_left = (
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
    )
    for bit_pos, (r, c) in zip(range(14, -1, -1), strip1_top_left, strict=True):
        matrix[r][c] = _bit(bit_pos)

    # Copy 2: bottom-left column (bits 14..8) and top-right row (bits 7..0)
    for offset, bit_pos in enumerate(range(14, 7, -1)):
        matrix[size - 1 - offset][8] = _bit(bit_pos)
    for offset, bit_pos in enumerate(range(7, -1, -1)):
        matrix[8][size - 8 + offset] = _bit(bit_pos)


def _apply_mask(
    base_matrix: list[list[bool]],
    is_function: list[list[bool]],
    mask_id: int,
) -> list[list[bool]]:
    size = len(base_matrix)
    masked = [
        [
            (not base_matrix[r][c])
            if (not is_function[r][c] and _mask_condition(mask_id, r, c))
            else base_matrix[r][c]
            for c in range(size)
        ]
        for r in range(size)
    ]
    _write_format_info(masked, mask_id)
    return masked


def _evaluate_penalty(matrix: list[list[bool]]) -> int:
    size = len(matrix)
    penalty = 0

    # Rule 1: 5+ consecutive same-colored modules in rows and columns
    for r in range(size):
        row = matrix[r]
        run_len = 1
        for c in range(1, size):
            if row[c] == row[c - 1]:
                run_len += 1
            else:
                if run_len >= 5:
                    penalty += 3 + (run_len - 5)
                run_len = 1
        if run_len >= 5:
            penalty += 3 + (run_len - 5)

    for c in range(size):
        run_len = 1
        for r in range(1, size):
            if matrix[r][c] == matrix[r - 1][c]:
                run_len += 1
            else:
                if run_len >= 5:
                    penalty += 3 + (run_len - 5)
                run_len = 1
        if run_len >= 5:
            penalty += 3 + (run_len - 5)

    # Rule 2: 2x2 blocks of same-colored modules
    for r in range(size - 1):
        row_a = matrix[r]
        row_b = matrix[r + 1]
        for c in range(size - 1):
            val = row_a[c]
            if row_a[c + 1] == val and row_b[c] == val and row_b[c + 1] == val:
                penalty += 3

    # Rule 3: 1:1:3:1:1 finder-like ratio with 4 light modules before or after
    pattern_a = (True, False, True, True, True, False, True, False, False, False, False)
    pattern_b = (False, False, False, False, True, False, True, True, True, False, True)
    for r in range(size):
        row = matrix[r]
        for c in range(size - 10):
            window = tuple(row[c : c + 11])
            if window == pattern_a or window == pattern_b:
                penalty += 40
    for c in range(size):
        col = [matrix[r][c] for r in range(size)]
        for r in range(size - 10):
            window = tuple(col[r : r + 11])
            if window == pattern_a or window == pattern_b:
                penalty += 40

    # Rule 4: Balance of dark modules
    dark_count = sum(1 for row in matrix for cell in row if cell)
    total = size * size
    percent = (dark_count * 100) // total
    prev_mult = (percent // 5) * 5
    next_mult = prev_mult + 5
    penalty += min(abs(prev_mult - 50), abs(next_mult - 50)) * 2

    return penalty


def encode_qr_matrix(data: str) -> list[list[bool]]:
    """Encode UTF-8 text into a QR Code Model 2 (ECC Level L, Versions 1-6) module matrix.

    Returns a square ``list[list[bool]]`` where ``True`` represents a dark module and
    ``False`` represents a light module. Raises ``ValueError`` if the UTF-8 payload is
    empty or exceeds 134 bytes.
    """
    payload = data.encode("utf-8")
    spec = _select_version(len(payload))
    data_codewords = _encode_byte_mode_codewords(payload, spec)
    all_codewords = _interleave_blocks(data_codewords, spec)

    base_matrix, is_function = _place_function_patterns(spec)
    _place_codewords(base_matrix, is_function, all_codewords)

    best_matrix: list[list[bool]] | None = None
    best_penalty: int | None = None
    for mask_id in range(8):
        candidate = _apply_mask(base_matrix, is_function, mask_id)
        score = _evaluate_penalty(candidate)
        if best_penalty is None or score < best_penalty:
            best_penalty = score
            best_matrix = candidate

    assert best_matrix is not None
    return best_matrix


def render_terminal_qr(
    data: str,
    *,
    use_unicode: bool | None = None,
    use_ansi: bool = True,
    border: int = 2,
    indent: str = "    ",
) -> str:
    """Render a QR code string suitable for printing to a terminal.

    Uses compact Unicode half-block characters when UTF-8 output is supported, or falls
    back to ASCII ``##``/``  `` blocks. Returns ``""`` if ``data`` cannot be encoded
    within Version 1-6 ECC Level L capacity.
    """
    try:
        matrix = encode_qr_matrix(data)
    except ValueError:
        return ""

    if use_unicode is None:
        encoding = getattr(sys.stderr, "encoding", None) or ""
        use_unicode = "utf" in encoding.lower()

    pad = max(0, border)
    padded_width = len(matrix) + 2 * pad
    light_row = [False] * padded_width
    padded: list[list[bool]] = [list(light_row) for _ in range(pad)]
    for row in matrix:
        padded.append(([False] * pad) + list(row) + ([False] * pad))
    padded.extend(list(light_row) for _ in range(pad))

    lines: list[str] = []
    if use_unicode:
        for r in range(0, len(padded), 2):
            top = padded[r]
            bottom = padded[r + 1] if r + 1 < len(padded) else light_row
            chars: list[str] = []
            for t_cell, b_cell in zip(top, bottom, strict=True):
                if t_cell and b_cell:
                    chars.append("█")
                elif t_cell:
                    chars.append("▀")
                elif b_cell:
                    chars.append("▄")
                else:
                    chars.append(" ")
            lines.append("".join(chars))
    else:
        for row in padded:
            lines.append("".join("##" if cell else "  " for cell in row))

    if use_ansi:
        return "\n".join(f"{indent}\x1b[30;107m{line}\x1b[0m" for line in lines)
    return "\n".join(f"{indent}{line}" for line in lines)
