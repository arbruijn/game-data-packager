from __future__ import annotations

from typing import Optional
from dataclasses import dataclass, field
from typing import Final
from pathlib import Path

import logging
import argparse
import hashlib
import sys
import fnmatch

class PatchError(RuntimeError):
    pass

@dataclass
class DeferredBlock:
    file_id: int
    offset: int
    length: int


@dataclass(frozen=True)
class PendingLiteralBlock:
    offset: int
    length: int
    output_offset: Optional[int] = None


@dataclass(frozen=True)
class Type2000RecordMetadata:
    path_selector: bytes
    inline_kind: int
    is_instruction_stream: bool
    short_name: str
    file_attributes: int
    checksum: bytes
    name: str


@dataclass(frozen=True)
class Type5000EntryMetadata:
    short_name: str
    file_attributes: int
    size_hint: int
    checksum: bytes
    name: str


@dataclass(frozen=True)
class Type5000RecordMetadata:
    header_kind: int
    inline_kind: int
    is_instruction_stream: bool
    variant_flags: Optional[int]
    primary_entry: Type5000EntryMetadata
    secondary_entry: Optional[Type5000EntryMetadata]
    entries: tuple[Type5000EntryMetadata, ...]


@dataclass(frozen=True)
class Record:
    offset: int
    flags: int
    subflags: Optional[int]
    path: str
    next_record_offset: int
    history_version_count: int = 1
    body_offset: Optional[int] = None
    stream_offset: Optional[int] = None
    compressed_offset: Optional[int] = None
    compressed_size: Optional[int] = None
    checksum: Optional[bytes] = None
    decompressed_size: Optional[int] = None
    type_2000: Optional[Type2000RecordMetadata] = None
    type_5000: Optional[Type5000RecordMetadata] = None

    @property
    def is_instruction_stream(self) -> bool:
        if self.type_2000 is not None:
            return self.type_2000.is_instruction_stream
        if self.type_5000 is not None:
            return self.type_5000.is_instruction_stream
        return False


@dataclass(frozen=True)
class Package:
    version: int
    flags: int
    engine_flags: int
    package_flags: int
    string_flags: int
    roots: tuple[str, ...]
    records: tuple[Record, ...]
    banner_lines: tuple[str, ...] = ()


@dataclass(frozen=True)
class CompressedStream:
    offset: int
    bytes_consumed: int
    payload: bytes


@dataclass(frozen=True)
class RecordVersion:
    record: Record
    version_index: int
    stream_offset: int
    stream_end: int


@dataclass(frozen=True)
class RecordFileVersions:
    record: Record
    versions: tuple[RecordVersion, ...]

# === checksum ===

CHECKSUM_WORD31_MASK = 0x7FFFFFFF
CHECKSUM_WORD30_MASK = 0x3FFFFFFF
CHECKSUM_STATE_SIZE = 10

def rotate_left_masked(value: int, shift: int, width: int) -> int:
    mask = (1 << width) - 1
    shift %= width
    value &= mask
    if shift == 0:
        return value
    return ((value << shift) & mask) | (value >> (width - shift))

def unpack_checksum_state(state: bytes | bytearray | memoryview | None = None) -> tuple[int, int, int, int]:
    if state is None:
        return 0, 0, 0, 0
    raw = bytes(state)
    if len(raw) != CHECKSUM_STATE_SIZE:
        raise PatchError(f"checksum state must be {CHECKSUM_STATE_SIZE} bytes, got {len(raw)}")
    return (
        raw[0],
        raw[1],
        int.from_bytes(raw[2:6], "little") & CHECKSUM_WORD31_MASK,
        int.from_bytes(raw[6:10], "little") & CHECKSUM_WORD30_MASK,
    )

def pack_checksum_state(counter31: int, counter30: int, state31: int, state30: int) -> bytes:
    return bytes(
        [
            counter31 % 0x1F,
            counter30 % 0x1E,
        ]
    ) + (
        state31 & CHECKSUM_WORD31_MASK
    ).to_bytes(4, "little") + (
        state30 & CHECKSUM_WORD30_MASK
    ).to_bytes(4, "little")

def update_checksum_state_bytes(data: bytes, state: bytes | bytearray | memoryview | None = None) -> bytes:
    counter31, counter30, state31, state30 = unpack_checksum_state(state)
    if not data:
        return pack_checksum_state(counter31, counter30, state31, state30)

    counter31 = (counter31 + len(data)) % 0x1F
    counter30 = (counter30 + len(data)) % 0x1E
    for byte in data:
        state31 ^= byte
        state31 = ((state31 << 1) & 0x7FFFFFFF) | (state31 >> 30)
        state30 ^= byte
        state30 = ((state30 << 1) & 0x3FFFFFFF) | (state30 >> 29)
    return pack_checksum_state(counter31, counter30, state31, state30)

def update_cyclic_checksum_state_bytes(
    data: bytes,
    state: bytes | bytearray | memoryview | None = None,
) -> bytes:
    counter31, counter30, state31, state30 = unpack_checksum_state(state)
    if not data:
        return pack_checksum_state(counter31, counter30, state31, state30)

    counter31 = (counter31 + len(data)) % 0x1F
    counter30 = (counter30 + len(data)) % 0x1E
    for byte in data:
        state31 ^= byte
        state31 = ((state31 << 8) & 0x7FFFFFFF) | (state31 >> 23)
        state30 ^= byte
        state30 = ((state30 << 8) & 0x3FFFFFFF) | (state30 >> 22)
    return pack_checksum_state(counter31, counter30, state31, state30)

def update_checksum_with_rotation_bytes(
    data: bytes,
    offset: int,
    state: bytes | bytearray | memoryview | None = None,
) -> bytes:
    original_counter31, original_counter30, state31, state30 = unpack_checksum_state(state)
    rotated_counter31 = offset % 0x1F
    rotated_counter30 = offset % 0x1E

    state31 = rotate_left_masked(
        state31,
        (rotated_counter31 - original_counter31) % 0x1F,
        31,
    )
    state30 = rotate_left_masked(
        state30,
        (rotated_counter30 - original_counter30) % 0x1E,
        30,
    )

    rotated_state = update_checksum_state_bytes(
        data,
        pack_checksum_state(rotated_counter31, rotated_counter30, state31, state30),
    )
    current_counter31, current_counter30, state31, state30 = unpack_checksum_state(rotated_state)
    state30 = rotate_left_masked(
        state30,
        (original_counter30 - current_counter30) % 0x1E,
        30,
    )
    state31 = rotate_left_masked(
        state31,
        (original_counter31 - current_counter31) % 0x1F,
        31,
    )
    return pack_checksum_state(original_counter31, original_counter30, state31, state30)

def update_bitstream_state_with_modulo_rotation_bytes(
    data: bytes,
    offset: int,
    state: bytes | bytearray | memoryview | None = None,
) -> bytes:
    original_counter31, original_counter30, state31, state30 = unpack_checksum_state(state)
    rotated_counter31 = offset % 0x1F
    rotated_counter30 = offset % 0x1E

    state31 = rotate_left_masked(
        state31,
        ((rotated_counter31 - original_counter31) % 0x1F) * 8,
        31,
    )
    state30 = rotate_left_masked(
        state30,
        ((rotated_counter30 - original_counter30) % 0x1E) * 8,
        30,
    )

    rotated_state = update_cyclic_checksum_state_bytes(
        data,
        pack_checksum_state(rotated_counter31, rotated_counter30, state31, state30),
    )
    current_counter31, current_counter30, state31, state30 = unpack_checksum_state(rotated_state)
    state30 = rotate_left_masked(
        state30,
        ((original_counter30 - current_counter30) % 0x1E) * 8,
        30,
    )
    state31 = rotate_left_masked(
        state31,
        ((original_counter31 - current_counter31) % 0x1F) * 8,
        31,
    )
    return pack_checksum_state(original_counter31, original_counter30, state31, state30)

def verify_checksum(data: bytes, expected: bytes, *, context: str) -> str:
    classic = update_checksum_state_bytes(data)
    if classic == expected:
        return "classic"

    cyclic = update_cyclic_checksum_state_bytes(data)
    if cyclic == expected:
        return "cyclic"

    raise PatchError(
        f"{context} checksum mismatch: expected {expected.hex()}, "
        f"classic {classic.hex()}, cyclic {cyclic.hex()}"
    )

# === decompression ===

#!/usr/bin/env python3
""" decompression helpers.

This module now includes a Python decoder for the custom compressed stream
traced from ``patchw32.dll``:

- adaptive Huffman symbol decoding
- token block reconstruction
- LZ-style dictionary inflation
"""


MAGIC: Final[int] = 0xB59C
TOKEN_BLOCK_SIZE: Final[int] = 0x200
RANGE_TABLE_SLOTS: Final[int] = 24


class CompressionError(RuntimeError):
    pass


@dataclass
class HuffmanTable:
    raw_bits: int
    max_code_len: int
    counter_reset: int
    cooldown_reset: int
    active_symbols: int = 1
    active_levels: int = 1
    counter: int = field(init=False)
    cooldown: int = field(init=False)
    cooldown_base: int = field(init=False)
    cooldown_orig: int = field(init=False)
    counter_orig: int = field(init=False)
    escape_symbol: int = field(init=False)
    dummy_symbol: int = field(init=False)
    symbol_order: list[int] = field(init=False)
    freqs: list[int] = field(init=False)
    level_counts: list[int] = field(init=False)
    row_ptrs: list[int] = field(init=False)
    range_table: list[list[int]] = field(init=False)

    def __post_init__(self) -> None:
        self.counter = self.counter_reset
        self.cooldown = self.cooldown_reset
        self.cooldown_base = self.cooldown_reset
        self.cooldown_orig = self.cooldown_reset
        self.counter_orig = self.counter_reset

        raw_symbol_count = 1 << self.raw_bits
        self.escape_symbol = raw_symbol_count
        self.dummy_symbol = raw_symbol_count + 1

        self.symbol_order = [self.dummy_symbol] * (raw_symbol_count + 2)
        self.symbol_order[0] = self.escape_symbol

        self.freqs = [0x8000] * raw_symbol_count + [0, 0]
        self.level_counts = [0] * self.max_code_len
        self.level_counts[0] = 2
        self.row_ptrs = [2] * (self.max_code_len + 1)
        self.row_ptrs[0] = 0
        self.range_table = [[0, 0, 0, 0] for _ in range(RANGE_TABLE_SLOTS)]

    def rebuild_row_ptrs(self) -> None:
        total = 0
        self.row_ptrs[0] = 0
        for idx, count in enumerate(self.level_counts):
            total += count
            self.row_ptrs[idx + 1] = total

    def decrement_counter_and_update_array(self, symbol: int) -> bool:
        self.freqs[symbol] += 1
        self.counter -= 1
        return self.counter == 0

    def update_huffman_table_offsets(self, start_level: int) -> None:
        base = 2 if start_level == 0 else self.range_table[start_level - 1][0] * 2
        for level in range(start_level, self.max_code_len):
            start = base - self.level_counts[level]
            self.range_table[level][0] = start
            base = start * 2
            self.range_table[level][1] = base
            self.range_table[level][2] = start * 4
            self.range_table[level][3] = start * 16

    def update_huffman_tree_structure(self, symbol: int) -> int:
        self.freqs[symbol] = 1
        self.symbol_order[self.active_symbols] = symbol
        self.active_symbols += 1
        if self.active_symbols == 2:
            return 0

        if self.active_levels < self.max_code_len:
            level = self.active_levels - 1
            self.active_levels += 1
        else:
            level = self.active_levels - 2
            while level >= 0 and self.level_counts[level] == 0:
                level -= 1
            if level < 0:
                raise CompressionError("invalid Huffman tree state")

        self.level_counts[level] -= 1
        self.level_counts[level + 1] += 2
        self.rebuild_row_ptrs()
        return level

    def optimize_huffman_table(self) -> None:
        self.cooldown -= 1
        max_freq = 0
        for idx in range(self.active_symbols):
            symbol = self.symbol_order[idx]
            freq = self.freqs[symbol]
            if self.cooldown == 0:
                freq >>= 1
                self.freqs[symbol] = freq
            if max_freq < freq:
                max_freq = freq

        if max_freq != 0:
            mask = 0x8000
            while (max_freq & mask) == 0:
                mask = ((mask >> 1) | 0x8000) & 0xFFFF

            idx = 0
            while idx < self.active_symbols:
                symbol = self.symbol_order[idx]
                if (self.freqs[symbol] & mask) != 0:
                    idx += 1
                    continue

                scan = idx + 1
                last = idx
                if self.active_symbols <= scan:
                    break

                while scan < self.active_symbols:
                    scan_symbol = self.symbol_order[scan]
                    if (self.freqs[scan_symbol] & mask) != 0:
                        last += 1
                        self.symbol_order[last - 1] = scan_symbol
                        self.symbol_order[scan] = symbol
                        symbol = self.symbol_order[last]
                    scan += 1

                if last != idx:
                    idx = last - 1

                mask = ((mask >> 1) | 0x8000) & 0xFFFF
                if (mask & 1) != 0:
                    break

        adjustments = 0
        last_level = self.active_levels - 1
        self.rebuild_row_ptrs()

        level = 0
        while level < self.active_levels:
            count = self.level_counts[level]
            if count == 0:
                level += 1
                continue

            start = self.row_ptrs[level]
            end = self.row_ptrs[level + 1]
            first_freq = self.freqs[self.symbol_order[start]]

            branch_a = False
            if count < 3 or level == self.max_code_len - 1:
                branch_a = True
            else:
                tail_1 = self.freqs[self.symbol_order[end - 1]]
                tail_2 = self.freqs[self.symbol_order[end - 2]]
                if first_freq < tail_1 + tail_2:
                    branch_a = True

            if branch_a:
                found_level: int | None = None
                if level + 1 < self.active_levels:
                    candidate = self.freqs[self.symbol_order[self.row_ptrs[level + 1] - 1]]
                    for deeper in range(level + 2, self.active_levels):
                        candidate -= self.freqs[self.symbol_order[self.row_ptrs[deeper]]]
                        if self.level_counts[deeper] > 1:
                            next_freq = self.freqs[self.symbol_order[self.row_ptrs[deeper] + 1]]
                            if candidate < 0 or candidate < next_freq:
                                found_level = deeper
                                break
                if found_level is None:
                    level += 1
                    continue

                self.level_counts[level] -= 1
                self.level_counts[level + 1] += 2
                self.level_counts[found_level - 1] += 1
                self.level_counts[found_level] -= 2
                adjustments += 1
                if self.level_counts[last_level] == 0 and self.active_levels > 1:
                    self.active_levels -= 1
                    last_level -= 1
                self.rebuild_row_ptrs()
                level = 0
                continue

            self.level_counts[level - 1] += 1
            self.level_counts[level] -= 3
            self.level_counts[level + 1] += 2
            adjustments += 1
            if last_level == level:
                self.active_levels += 1
                last_level += 1
            self.rebuild_row_ptrs()
            level = 0

        if adjustments < 0x10:
            if adjustments < 8 and self.cooldown_base != 1:
                self.counter_reset <<= 1
                self.cooldown >>= 1
                self.cooldown_base >>= 1
        else:
            self.counter_reset = self.counter_orig
            self.cooldown_base = self.cooldown_orig

        self.counter = self.counter_reset
        if self.cooldown == 0:
            self.cooldown = self.cooldown_base


@dataclass(frozen=True)
class Token:
    is_copy: bool
    value: int
    length: int


class Decompressor:
    def __init__(self, data: bytes):
        self.data = data
        self.byte_pos = 0
        self.bits_left = 8
        self.literal_mode: int | None = None
        self.window_selector: int | None = None
        self.window_size = 0
        self.window_mask = 0
        self.window_low_bits = 0
        self.end_seen = False

        self.literal_table: HuffmanTable | None = None
        self.length_table: HuffmanTable | None = None
        self.distance_table: HuffmanTable | None = None

        self.dictionary = bytearray()
        self.dict_pos = 0

        self.initialize_compression_context()

    def require_byte(self, pos: int) -> int:
        if pos < 0 or pos >= len(self.data):
            raise CompressionError("unexpected EOF in compressed stream")
        return self.data[pos]

    def current_unread_bits(self) -> int:
        return self.require_byte(self.byte_pos) & ((1 << self.bits_left) - 1)

    def read_bitstream_variable_length_uint(self, width: int) -> int:
        if width < 0:
            raise CompressionError(f"negative bit width: {width}")
        if width == 0:
            return 0

        value = 0
        remaining = width
        while remaining:
            current = self.current_unread_bits()
            take = min(remaining, self.bits_left)
            shift = self.bits_left - take
            value = (value << take) | (current >> shift)
            self.bits_left -= take
            remaining -= take
            if self.bits_left == 0:
                self.byte_pos += 1
                self.bits_left = 8
        return value

    def get_next_bit_from_compressed_stream(self) -> int:
        return self.read_bitstream_variable_length_uint(1)

    def initialize_compression_context(self) -> None:
        magic = self.read_bitstream_variable_length_uint(16)
        if magic != MAGIC:
            raise CompressionError(f"unexpected  stream magic {magic:#x}")

        self.literal_mode = self.read_bitstream_variable_length_uint(8)
        unused_field = self.read_bitstream_variable_length_uint(8)
        table_reset = self.read_bitstream_variable_length_uint(12)
        table_cooldown = self.read_bitstream_variable_length_uint(12)
        self.window_selector = self.read_bitstream_variable_length_uint(4)

        if self.window_selector == 8:
            self.window_size = 0x2000
            self.window_mask = 0x1FFF
            self.window_low_bits = 7
        else:
            self.window_size = 0x1000
            self.window_mask = 0x0FFF
            self.window_low_bits = 6

        if self.literal_mode == 0:
            self.literal_table = HuffmanTable(
                raw_bits=8,
                max_code_len=0x10,
                counter_reset=table_reset,
                cooldown_reset=table_cooldown,
            )

        self.length_table = HuffmanTable(
            raw_bits=6,
            max_code_len=0x0C,
            counter_reset=table_reset,
            cooldown_reset=table_cooldown,
        )
        self.distance_table = HuffmanTable(
            raw_bits=6,
            max_code_len=0x0C,
            counter_reset=table_reset,
            cooldown_reset=table_cooldown,
        )

        self.dictionary = bytearray(self.window_size)
        self.dict_pos = 0

    def decode_huffman_symbol_with_length(self, table: HuffmanTable) -> int:
        if self.bits_left == 0:
            raise CompressionError("no bits left for Huffman decode")

        value = self.current_unread_bits()
        range_index = self.bits_left - 1
        available_bits = self.bits_left
        local_byte_pos = self.byte_pos

        while value < table.range_table[range_index][0]:
            local_byte_pos += 1
            next_byte = self.require_byte(local_byte_pos)
            range_index += 8
            available_bits += 8
            value = ((value << 8) | next_byte) & 0xFFFFFFFF

        range_index -= 1
        remaining_bits = 0
        extra_bits = available_bits - 1
        while extra_bits:
            threshold = 0 if range_index < 0 else table.range_table[range_index][1]
            if value < threshold:
                break
            range_index -= 1
            extra_bits -= 1
            value >>= 1
            remaining_bits += 1

        level = range_index + 1
        row_start = table.row_ptrs[level]
        symbol_slot = row_start + (value - table.range_table[level][0])
        if symbol_slot < 0 or symbol_slot >= len(table.symbol_order):
            raise CompressionError("invalid Huffman symbol index")

        symbol = table.symbol_order[symbol_slot]
        if symbol == table.dummy_symbol:
            raise CompressionError("decoded an uninitialized Huffman symbol")

        self.byte_pos = local_byte_pos
        if remaining_bits == 0:
            self.byte_pos += 1
            self.bits_left = 0 if self.byte_pos >= len(self.data) else 8
        else:
            self.bits_left = remaining_bits

        if table.decrement_counter_and_update_array(symbol):
            table.optimize_huffman_table()
            table.update_huffman_table_offsets(0)

        if symbol == table.escape_symbol:
            raw_symbol = self.read_bitstream_variable_length_uint(table.raw_bits)
            start_level = table.update_huffman_tree_structure(raw_symbol)
            table.update_huffman_table_offsets(start_level)
            return raw_symbol

        return symbol

    def decode_next_token(self) -> Token | None:
        if self.end_seen:
            raise CompressionError("attempted to decode past end-of-stream marker")
        if self.length_table is None or self.distance_table is None:
            raise CompressionError("compression tables were not initialized")

        decision = self.get_next_bit_from_compressed_stream()
        if decision == 0:
            if self.literal_mode == 0:
                if self.literal_table is None:
                    raise CompressionError("literal table missing")
                literal = self.decode_huffman_symbol_with_length(self.literal_table)
            else:
                literal = self.read_bitstream_variable_length_uint(8)
            return Token(is_copy=False, value=literal, length=1)

        distance_low = self.read_bitstream_variable_length_uint(self.window_low_bits)
        distance_high = self.decode_huffman_symbol_with_length(self.distance_table)
        distance = (distance_high << self.window_low_bits) | distance_low
        if distance == 0:
            self.end_seen = True
            return None

        length = self.decode_huffman_symbol_with_length(self.length_table)
        return Token(is_copy=True, value=distance + 1, length=length)

    def decode_compressed_integer_stream(self) -> list[Token]:
        if self.end_seen:
            return []

        tokens: list[Token] = []
        for _ in range(TOKEN_BLOCK_SIZE):
            token = self.decode_next_token()
            if token is None:
                break
            tokens.append(token)
        return tokens

    def decode_tokens(self, count: int) -> list[Token]:
        if count < 0:
            raise CompressionError(f"negative token count: {count}")

        tokens: list[Token] = []
        for _ in range(count):
            token = self.decode_next_token()
            if token is None:
                break
            tokens.append(token)
        return tokens

    def inflate_compressed_stream_with_dictionary(self, tokens: list[Token]) -> bytes:
        out = bytearray()
        for token in tokens:
            if not token.is_copy:
                byte = token.value & 0xFF
                out.append(byte)
                self.dictionary[self.dict_pos] = byte
                self.dict_pos = (self.dict_pos + 1) & self.window_mask
                continue

            distance = token.value
            if distance <= 0:
                raise CompressionError(f"invalid back-reference distance: {distance}")
            for _ in range(token.length):
                src_pos = (self.dict_pos - distance) & self.window_mask
                byte = self.dictionary[src_pos]
                out.append(byte)
                self.dictionary[self.dict_pos] = byte
                self.dict_pos = (self.dict_pos + 1) & self.window_mask
        return bytes(out)

    def decompress(self) -> bytes:
        out = bytearray()
        while not self.end_seen:
            tokens = self.decode_compressed_integer_stream()
            out.extend(self.inflate_compressed_stream_with_dictionary(tokens))
        return bytes(out)

    @property
    def bytes_consumed(self) -> int:
        if self.bits_left == 0 or self.bits_left == 8:
            return self.byte_pos
        return self.byte_pos + 1


def decompress_stream(blob: bytes) -> bytes:
    """Decode a general  compressed stream."""

    decompressor = Decompressor(blob)
    payload = decompressor.decompress()
    return (payload, decompressor.bytes_consumed)


_all__ = [
    "CompressionError",
    "Decompressor",
    "decompress_stream",
]

# === buffer ===

class BufferReader:
    def __init__(self, data: bytes, offset: int = 0):
        self.data = data
        self.pos = offset

    def remaining(self) -> int:
        return len(self.data) - self.pos

    def eof(self) -> bool:
        return self.pos >= len(self.data)

    def tell(self) -> int:
        return self.pos

    def seek(self, offset: int) -> None:
        if offset < 0 or offset > len(self.data):
            raise PatchError(f"seek out of range: {offset}")
        self.pos = offset

    def read_u8(self) -> int:
        if self.pos >= len(self.data):
            raise PatchError("unexpected EOF reading u8")
        val = self.data[self.pos]
        self.pos += 1
        return val

    def read_bytes(self, n: int) -> bytes:
        if n < 0:
            raise PatchError(f"negative read length: {n}")
        end = self.pos + n
        if end > len(self.data):
            raise PatchError(f"unexpected EOF reading {n} bytes")
        chunk = self.data[self.pos : end]
        self.pos = end
        return chunk

    def read_u16le(self) -> int:
        return int.from_bytes(self.read_bytes(2), "little", signed=False)

    def read_u32le(self) -> int:
        return int.from_bytes(self.read_bytes(4), "little", signed=False)

    def read_i32le(self) -> int:
        return int.from_bytes(self.read_bytes(4), "little", signed=True)

    def read_cstring(self) -> str:
        start = self.pos
        while self.pos < len(self.data) and self.data[self.pos] != 0:
            self.pos += 1
        if self.pos >= len(self.data):
            raise PatchError("unterminated string")
        raw = self.data[start : self.pos]
        self.pos += 1
        return raw.decode("utf-8", errors="replace")

    def read_len_prefixed_utf8(self) -> str:
        length = self.read_u8()
        if length == 0xFF:
            length = self.read_u16le()
        if length == 0:
            return ""
        return self.read_bytes(length).decode("utf-8", errors="replace")

    def read_len_prefixed_bytes(self) -> bytes:
        length = self.read_u8()
        if length == 0xFF:
            length = self.read_u16le()
        if length == 0:
            return b""
        return self.read_bytes(length)


class MutableFile:
    def __init__(self, path: Path, initial_data: Optional[bytes] = None):
        self.path = path
        if initial_data is None:
            initial_data = path.read_bytes() if path.exists() else b""
        self.data = bytearray(initial_data)

    def ensure_size(self, size: int) -> None:
        if size > len(self.data):
            self.data.extend(b"\x00" * (size - len(self.data)))

    def write_at(self, offset: int, chunk: bytes) -> None:
        if offset < 0:
            raise PatchError(f"negative write offset: {offset}")
        self.ensure_size(offset + len(chunk))
        self.data[offset : offset + len(chunk)] = chunk

    def fill_at(self, offset: int, length: int, value: int) -> None:
        if offset < 0 or length < 0:
            raise PatchError(f"invalid fill region: offset={offset} length={length}")
        self.ensure_size(offset + length)
        self.data[offset : offset + length] = bytes([value & 0xFF]) * length

    def read_at(self, offset: int, length: int) -> bytes:
        if offset < 0 or length < 0:
            raise PatchError(f"invalid read region: offset={offset} length={length}")
        self.ensure_size(offset + length)
        return bytes(self.data[offset : offset + length])

    def add_at(self, offset: int, width: int, delta: int) -> None:
        if offset < 0:
            raise PatchError(f"negative add offset: {offset}")
        self.ensure_size(offset + width)
        cur = int.from_bytes(
            self.data[offset : offset + width], "little", signed=False
        )
        mask = (1 << (width * 8)) - 1
        new = (cur + delta) & mask
        self.data[offset : offset + width] = new.to_bytes(
            width, "little", signed=False
        )

    def truncate(self, size: int) -> None:
        if size < 0:
            raise PatchError(f"negative truncate size: {size}")
        del self.data[size:]

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_bytes(bytes(self.data))

# === parse ===

TYPE_2000_SHORT_NAME_SIZE = 14
TYPE_5000_DIRECT_HEADER_KIND = 0x02C2
TYPE_5000_PATCH_HEADER_KIND = 0x02C4
TYPE_5000_DIRECT_INLINE_KIND = 0x01
TYPE_5000_PATCH_INLINE_KIND = 0x0101
TYPE_5000_PATCH_VARIANT_FLAGS = 0x0009
TYPE_4000_PATCH_HEADER_KIND = 0x4000
TYPE_4000_PATCH_INLINE_KIND = 0x0101
TYPE_4000_PATCH_VARIANT_FLAGS = 0x0009
LEGACY_BANNER_LINE_SIZE = 37


def read_package_string(reader: BufferReader, string_flags: int) -> str:
    if (string_flags & 0x8) != 0:
        raise PatchError("wide package strings are not yet supported")
    length = reader.read_u8()
    if length == 0:
        return ""
    return normalize_rel_path(
        reader.read_bytes(length).decode("latin1", errors="replace")
    )


def engine_reads_second_delta(engine_flags: int) -> bool:
    return (engine_flags & 0x7) == 0 and ((engine_flags >> 16) & 0x1) != 0


def decode_latin1_cstring(raw: bytes) -> str:
    nul = raw.find(0)
    if nul >= 0:
        raw = raw[:nul]
    return normalize_rel_path(raw.decode("latin1", errors="replace"))


def read_len_prefixed_cstring(reader: BufferReader) -> str:
    raw = reader.read_len_prefixed_bytes()
    if not raw:
        return ""
    if raw[-1] != 0:
        raise PatchError("expected counted string to include a trailing NUL")
    return decode_latin1_cstring(raw)


def expected_record_name(path: str) -> str:
    return normalize_rel_path(path).rsplit("/", 1)[-1]


def type_5000_max_size_hint(metadata: Optional[Type5000RecordMetadata]) -> int:
    if metadata is None or not metadata.entries:
        return 0
    return max(entry.size_hint for entry in metadata.entries)


def looks_like_record_flags(flags: int) -> bool:
    record_type = flags & 0xF000
    return record_type in (0x1000, 0x2000, 0x4000, 0x5000)


def read_legacy_banner_lines(reader: BufferReader) -> tuple[str, ...]:
    start_offset = reader.tell()
    if len(reader.data) - start_offset < 2:
        return ()
    first_flags = int.from_bytes(reader.data[start_offset : start_offset + 2], "little")
    if looks_like_record_flags(first_flags):
        return ()

    line_count = reader.read_u16le()
    if line_count == 0:
        reader.seek(start_offset)
        return ()

    candidate_offset = reader.tell() + line_count * LEGACY_BANNER_LINE_SIZE
    if candidate_offset + 2 > len(reader.data):
        reader.seek(start_offset)
        return ()

    candidate_flags = int.from_bytes(
        reader.data[candidate_offset : candidate_offset + 2], "little"
    )
    if not looks_like_record_flags(candidate_flags):
        reader.seek(start_offset)
        return ()

    lines: list[str] = []
    for _ in range(line_count):
        raw = reader.read_bytes(LEGACY_BANNER_LINE_SIZE)
        lines.append(
            raw.split(b"\x00", 1)[0].decode("latin1", errors="replace").rstrip(" ")
        )
    return tuple(lines)


def read_type_5000_entry_metadata(
    reader: BufferReader,
    *,
    start_offset: int,
    expected_name: str,
    entry_index: int,
) -> Type5000EntryMetadata:
    short_name = decode_latin1_cstring(reader.read_bytes(TYPE_2000_SHORT_NAME_SIZE))
    file_attributes = reader.read_u16le()
    size_hint = reader.read_u32le()
    reader.read_bytes(4)
    checksum = reader.read_bytes(10)
    reader.read_bytes(8)
    name = read_len_prefixed_cstring(reader)
    if name.lower() != expected_name.lower():
        raise PatchError(
            f"type-0x5000 record at {start_offset:#x} entry {entry_index} embeds "
            f"name {name!r}, expected {expected_name!r}"
        )
    return Type5000EntryMetadata(
        short_name=short_name,
        file_attributes=file_attributes,
        size_hint=size_hint,
        checksum=checksum,
        name=name,
    )


def read_legacy_type_5000_entry_metadata(
    reader: BufferReader,
) -> Type5000EntryMetadata:
    short_name = decode_latin1_cstring(reader.read_bytes(TYPE_2000_SHORT_NAME_SIZE))
    file_attributes = reader.read_u16le()
    size_hint = reader.read_u32le()
    reader.read_bytes(4)
    checksum = reader.read_bytes(10)
    return Type5000EntryMetadata(
        short_name=short_name,
        file_attributes=file_attributes,
        size_hint=size_hint,
        checksum=checksum,
        name=short_name,
    )


def parse_type_5000_record(
    reader: BufferReader,
    start_offset: int,
    flags: int,
    subflags: Optional[int],
    path: str,
) -> Record:
    rel_next = reader.read_u32le()
    history_version_count = reader.read_u16le()
    reader.read_bytes(10)
    body_start = reader.tell()
    next_record_offset = body_start + rel_next
    if next_record_offset < body_start or next_record_offset > len(reader.data):
        raise PatchError(f"record at {start_offset:#x} jumps outside package")
    expected_name = expected_record_name(path)
    header_kind = reader.read_u16le()
    variant_flags: Optional[int] = None

    if header_kind == TYPE_5000_DIRECT_HEADER_KIND:
        inline_kind = reader.read_u8()
        if inline_kind != TYPE_5000_DIRECT_INLINE_KIND:
            raise PatchError(
                f"unsupported type-0x5000 inline kind {inline_kind:#x} "
                f"at offset {start_offset:#x}"
            )
    elif header_kind == TYPE_5000_PATCH_HEADER_KIND:
        variant_flags = reader.read_u16le()
        inline_kind = reader.read_u16le()
        if variant_flags != TYPE_5000_PATCH_VARIANT_FLAGS:
            raise PatchError(
                f"unsupported type-0x5000 variant flags {variant_flags:#x} "
                f"at offset {start_offset:#x}"
            )
        if inline_kind != TYPE_5000_PATCH_INLINE_KIND:
            raise PatchError(
                f"unsupported type-0x5000 inline kind {inline_kind:#x} "
                f"at offset {start_offset:#x}"
            )
    else:
        raise PatchError(
            f"unsupported type-0x5000 header kind {header_kind:#x} "
            f"at offset {start_offset:#x}"
        )

    output_size = reader.read_u32le()
    compressed_size = reader.read_u32le()
    primary_entry = read_type_5000_entry_metadata(
        reader,
        start_offset=start_offset,
        expected_name=expected_name,
        entry_index=1,
    )
    secondary_entry: Optional[Type5000EntryMetadata] = None
    if header_kind == TYPE_5000_DIRECT_HEADER_KIND:
        if primary_entry.size_hint != output_size:
            raise PatchError(
                f"type-0x5000 record at {start_offset:#x} repeats output size "
                f"{primary_entry.size_hint:#x}, expected {output_size:#x}"
            )
    else:
        secondary_entry = read_type_5000_entry_metadata(
            reader,
            start_offset=start_offset,
            expected_name=expected_name,
            entry_index=2,
        )

    stream_offset = reader.tell()
    stream_end_offset = stream_offset + compressed_size
    if (
        stream_end_offset < stream_offset
        or stream_end_offset > next_record_offset
    ):
        raise PatchError(f"record at {start_offset:#x} overruns package payload")
    return Record(
        offset=start_offset,
        flags=flags,
        subflags=subflags,
        path=path,
        next_record_offset=next_record_offset,
        history_version_count=history_version_count,
        body_offset=body_start,
        stream_offset=stream_offset,
        compressed_size=compressed_size,
        decompressed_size=output_size,
        type_5000=Type5000RecordMetadata(
            header_kind=header_kind,
            inline_kind=inline_kind,
            is_instruction_stream=(header_kind == TYPE_5000_PATCH_HEADER_KIND),
            variant_flags=variant_flags,
            primary_entry=primary_entry,
            secondary_entry=secondary_entry,
            entries=(
                (primary_entry,)
                if secondary_entry is None
                else (primary_entry, secondary_entry)
            ),
        ),
    )


def parse_legacy_type_4000_record(
    reader: BufferReader,
    start_offset: int,
    flags: int,
    subflags: Optional[int],
    path: str,
) -> Record:
    body_start = reader.tell()
    reader.read_bytes(10)
    variant_flags = reader.read_u16le()
    inline_kind = reader.read_u16le()
    if variant_flags != TYPE_4000_PATCH_VARIANT_FLAGS:
        raise PatchError(
            f"unsupported type-0x4000 variant flags {variant_flags:#x} "
            f"at offset {start_offset:#x}"
        )
    if inline_kind != TYPE_4000_PATCH_INLINE_KIND:
        raise PatchError(
            f"unsupported type-0x4000 inline kind {inline_kind:#x} "
            f"at offset {start_offset:#x}"
        )

    output_size = reader.read_u32le()
    compressed_size = reader.read_u32le()
    primary_entry = read_legacy_type_5000_entry_metadata(reader)
    secondary_entry = read_legacy_type_5000_entry_metadata(reader)
    stream_offset = reader.tell()
    next_record_offset = stream_offset + compressed_size
    if next_record_offset < stream_offset or next_record_offset > len(
        reader.data
    ):
        raise PatchError(f"record at {start_offset:#x} overruns package payload")

    resolved_path = path or secondary_entry.name or primary_entry.name
    return Record(
        offset=start_offset,
        flags=flags,
        subflags=subflags,
        path=resolved_path,
        next_record_offset=next_record_offset,
        body_offset=body_start,
        stream_offset=stream_offset,
        compressed_size=compressed_size,
        decompressed_size=output_size,
        type_5000=Type5000RecordMetadata(
            header_kind=TYPE_4000_PATCH_HEADER_KIND,
            inline_kind=inline_kind,
            is_instruction_stream=True,
            variant_flags=variant_flags,
            primary_entry=primary_entry,
            secondary_entry=secondary_entry,
            entries=(primary_entry, secondary_entry),
        ),
    )


def parse_type_2000_record(
    reader: BufferReader,
    start_offset: int,
    flags: int,
    subflags: Optional[int],
    path: str,
    *,
    legacy: bool = False,
) -> Record:
    body_start = reader.tell()
    path_selector = reader.read_bytes(10)
    inline_kind = read_varint_from_reader(reader)
    if inline_kind != 1:
        raise PatchError(
            f"unsupported type-0x2000 inline kind {inline_kind} at offset {start_offset:#x}"
        )
    output_size = reader.read_u32le()
    compressed_size = reader.read_u32le()
    short_name = decode_latin1_cstring(reader.read_bytes(TYPE_2000_SHORT_NAME_SIZE))
    file_attributes = reader.read_u16le()
    repeated_output_size = reader.read_u32le()
    if repeated_output_size != output_size:
        raise PatchError(
            f"type-0x2000 record at {start_offset:#x} repeats output size "
            f"{repeated_output_size:#x}, expected {output_size:#x}"
    )
    if legacy:
        reader.read_bytes(4)
        checksum = reader.read_bytes(10)
        name = short_name
        resolved_path = path or short_name
    else:
        reader.read_bytes(4)
        checksum = reader.read_bytes(10)
        reader.read_bytes(8)
        name = read_len_prefixed_cstring(reader)
        expected_name = expected_record_name(path)
        if name.lower() != expected_name.lower():
            raise PatchError(
                f"type-0x2000 record at {start_offset:#x} embeds name {name!r}, "
                f"expected {expected_name!r}"
            )
        resolved_path = path
    compressed_offset = reader.tell()
    next_record_offset = compressed_offset + compressed_size
    if next_record_offset < compressed_offset or next_record_offset > len(reader.data):
        raise PatchError(f"record at {start_offset:#x} overruns package payload")
    return Record(
        offset=start_offset,
        flags=flags,
        subflags=subflags,
        path=resolved_path,
        next_record_offset=next_record_offset,
        body_offset=body_start,
        compressed_offset=compressed_offset,
        compressed_size=compressed_size,
        decompressed_size=output_size,
        type_2000=Type2000RecordMetadata(
            path_selector=path_selector,
            inline_kind=inline_kind,
            is_instruction_stream=False,
            short_name=short_name,
            file_attributes=file_attributes,
            checksum=checksum,
            name=name,
        ),
    )


def parse_record(
    reader: BufferReader,
    package_flags: int,
    engine_flags: int,
    string_flags: int,
    *,
    has_legacy_records: bool = False,
) -> Optional[Record]:
    start_offset = reader.tell()
    flags = reader.read_u16le()
    record_type = flags & 0xF000
    if record_type == 0x1000:
        return None

    subflags: Optional[int] = None
    effective_subflags = package_flags
    if (flags & 0x2) != 0:
        subflags = reader.read_u16le()
        effective_subflags = subflags

    path = ""
    if (flags & 0x4) != 0:
        path = read_package_string(reader, string_flags)

    if (effective_subflags & 0xC0) != 0:
        read_varint_from_reader(reader)
        if engine_reads_second_delta(engine_flags):
            read_varint_from_reader(reader)

    if (flags & 0x80) != 0:
        read_varint_from_reader(reader)

    if (flags & 0x100) != 0:
        reader.read_u16le()

    if (flags & 0x200) != 0 and record_type != 0x5000:
        read_package_string(reader, string_flags)
        read_package_string(reader, string_flags)

    if record_type == 0x5000:
        return parse_type_5000_record(reader, start_offset, flags, subflags, path)
    if record_type == 0x2000:
        return parse_type_2000_record(
            reader, start_offset, flags, subflags, path, legacy=has_legacy_records
        )
    if record_type == 0x4000 and has_legacy_records:
        return parse_legacy_type_4000_record(
            reader, start_offset, flags, subflags, path
        )
    raise PatchError(
        f"unsupported record type {record_type:#x} at offset {start_offset:#x}"
    )


def parse_package(data: bytes) -> Package:
    reader = BufferReader(data)
    magic = reader.read_u16le()
    if magic != 0x2A4B:
        raise PatchError(f"unexpected package magic {magic:#x}")
    version = reader.read_u16le()
    flags = reader.read_u16le()
    engine_flags = reader.read_u32le() if (flags & 0x8000) != 0 else 0
    package_flags = reader.read_u16le()
    reader.read_u32le()
    reader.read_u32le()
    reader.read_u16le()
    reader.read_u16le()
    string_flags = reader.read_u16le()
    if (string_flags & 0x4) != 0:
        reader.read_u32le()
    reader.read_u32le()

    roots: list[str] = []
    if flags & 0x0200:
        root_count = reader.read_u16le()
        for _ in range(root_count):
            roots.append(read_package_string(reader, string_flags))
    banner_lines = read_legacy_banner_lines(reader)

    records: list[Record] = []
    while not reader.eof():
        record = parse_record(
            reader,
            package_flags=package_flags,
            engine_flags=engine_flags,
            string_flags=string_flags,
            has_legacy_records=bool(banner_lines),
        )
        if record is None:
            break
        records.append(record)
        reader.seek(record.next_record_offset)

    if not records:
        raise PatchError("did not recover any records from package")

    return Package(
        version=version,
        flags=flags,
        engine_flags=engine_flags,
        package_flags=package_flags,
        string_flags=string_flags,
        roots=tuple(roots),
        records=tuple(records),
        banner_lines=banner_lines,
    )

# === patch_applier ===

def normalize_rel_path(path: str) -> str:
    return path.rstrip("\x00").replace("\\", "/")


def resolve_casefold_path(base_dir: Path, rel_path: str) -> Path:
    current = base_dir
    parts = [
        part
        for part in Path(normalize_rel_path(rel_path)).parts
        if part not in ("", ".")
    ]
    if not parts:
        return base_dir

    for part in parts:
        candidate = current / part
        if candidate.exists():
            current = candidate
            continue
        if not current.is_dir():
            current = candidate
            continue

        folded = part.lower()
        match = next(
            (entry for entry in current.iterdir() if entry.name.lower() == folded),
            None,
        )
        current = match if match is not None else candidate
    return current


def read_varint(data: bytes, pos: int) -> tuple[int, int]:
    """Decode the variable-length integer used by the outer package parser."""

    if pos >= len(data):
        raise PatchError("unexpected EOF in variable-length integer")
    first = data[pos]
    pos += 1

    prefix_mask = 0x40
    value_mask = 0x3F
    extra = 0
    while first & prefix_mask:
        extra += 1
        prefix_mask >>= 1
        value_mask >>= 1
    value = first & value_mask
    extra_bytes: list[int] = []
    for _ in range(extra):
        if pos >= len(data):
            raise PatchError("truncated variable-length integer")
        extra_bytes.append(data[pos])
        pos += 1
    for byte in reversed(extra_bytes):
        value = (value << 8) | byte
    if first & 0x80:
        value = -value
    return value, pos


def read_varint_from_reader(reader: BufferReader) -> int:
    value, next_pos = read_varint(reader.data, reader.tell())
    reader.seek(next_pos)
    return value


class PatchApplier:
    def __init__(
        self,
        patch_bytes: bytes,
        target_dir: Path,
        *,
        record: Record,
        output_size: int,
        stream_offset: int = 0,
        expected_input_checksum: Optional[bytes] = None,
        expected_output_checksum: Optional[bytes] = None,
    ):
        self.reader = BufferReader(patch_bytes, stream_offset)
        self.patch_bytes = patch_bytes
        self.target_dir = target_dir
        self.record = record
        self.output_rel_path = normalize_rel_path(record.path)
        self.out_path = resolve_casefold_path(self.target_dir, self.output_rel_path)
        self.output_size = output_size
        self.expected_input_checksum = expected_input_checksum
        self.expected_output_checksum = expected_output_checksum
        self.reset_version_state()

    def reset_version_state(self) -> None:
        source_bytes = self.out_path.read_bytes() if self.out_path.exists() else b""

        # The patch VM reads copy blocks from the current on-disk file and builds the
        # next version in a separate output image that queue/fill opcodes mutate.
        self.source_image = MutableFile(self.out_path, initial_data=source_bytes)
        self.output_image = MutableFile(self.out_path, initial_data=b"")
        self.output_image.ensure_size(self.output_size)

        self.selected_file_id: Optional[int] = None
        self.output_cursor = 0
        self.delta_cursor = 0
        self.deferred_output_blocks: list[DeferredBlock] = []
        self.pending_literal_blocks: list[PendingLiteralBlock] = []

    def read_patch_varint(self) -> int:
        return read_varint_from_reader(self.reader)

    def read_nonnegative_varint(self, what: str) -> int:
        value = self.read_patch_varint()
        if value < 0:
            raise PatchError(f"{what} must be non-negative, got {value}")
        return value

    def read_signed_value(self, width: int) -> int:
        return int.from_bytes(self.reader.read_bytes(width), "little", signed=True)

    def select_source_file(self, file_id: int) -> None:
        if file_id != 0:
            raise PatchError(f"unsupported file id {file_id} for {self.record.path!r}")
        self.selected_file_id = file_id
        self.output_cursor = 0
        self.delta_cursor = 0

    def require_source_image(self) -> MutableFile:
        if self.selected_file_id is None:
            raise PatchError("instruction stream used file data before opcode 0x02")
        return self.source_image

    def queue_pending_literal(
        self,
        length: int,
        output_offset: Optional[int] = None,
    ) -> None:
        if length == 0:
            return
        self.require_source_image()
        self.pending_literal_blocks.append(
            PendingLiteralBlock(
                offset=self.output_cursor,
                length=length,
                output_offset=output_offset,
            )
        )
        self.output_image.fill_at(self.output_cursor, length, 0)
        self.output_cursor += length

    def write_output_block(
        self, block: DeferredBlock, literal_prefix: int = 0
    ) -> None:
        if block.file_id != 0:
            raise PatchError(
                f"unsupported output file id {block.file_id} for {self.record.path!r}"
            )
        if literal_prefix:
            self.queue_pending_literal(
                literal_prefix,
                output_offset=self.output_cursor,
            )

        source_image = self.require_source_image()
        chunk = source_image.read_at(block.offset, block.length)
        self.output_image.write_at(self.output_cursor, chunk)
        self.output_cursor += block.length

    def read_inline_output_block(self) -> DeferredBlock:
        file_id = 0
        offset = self.read_nonnegative_varint("output offset")
        length = self.read_nonnegative_varint("output length")
        return DeferredBlock(file_id=file_id, offset=offset, length=length)

    def fill_output_with_pattern(self, pattern: bytes, length: int) -> None:
        self.require_source_image()
        if length == 0:
            return
        repeated = (pattern * ((length + len(pattern) - 1) // len(pattern)))[:length]
        self.output_image.write_at(self.output_cursor, repeated)
        self.output_cursor += length

    def process_pending_literals(self) -> None:
        if self.output_cursor < self.output_size:
            self.pending_literal_blocks.append(
                PendingLiteralBlock(
                    length=self.output_size - self.output_cursor,
                    offset=self.output_cursor,
                    output_offset=self.output_cursor,
                )
            )
        self.require_source_image()
        for block in self.pending_literal_blocks:
            literal = self.reader.read_bytes(block.length)
            dest_offset = (
                block.output_offset if block.output_offset is not None else block.offset
            )
            self.output_image.write_at(dest_offset, literal)
        self.pending_literal_blocks.clear()

    def apply_uniform_add_queue(self, width: int) -> None:
        value = self.read_signed_value(width)
        count = self.read_nonnegative_varint("queue count")
        self.delta_cursor = 0
        self.require_source_image()
        for _ in range(count):
            self.delta_cursor += self.read_nonnegative_varint("queue delta")
            self.output_image.add_at(self.delta_cursor, width, value)

    def apply_queue_type_d(self) -> None:
        count = self.read_nonnegative_varint("queue count")
        self.delta_cursor = 0
        self.require_source_image()
        for _ in range(count):
            self.delta_cursor += self.read_nonnegative_varint("queue delta")
            value = self.read_signed_value(1)
            self.output_image.add_at(self.delta_cursor, 1, value)

    def apply_single_byte_delta(self) -> None:
        self.delta_cursor = self.read_nonnegative_varint("queue delta")
        value = self.read_signed_value(1)
        self.require_source_image()
        self.output_image.add_at(self.delta_cursor, 1, value)

    def apply_one_version(self) -> int:
        while not self.reader.eof():
            opcode = self.reader.read_u8()
            if opcode == 1:
                if self.pending_literal_blocks:
                    raise PatchError(
                        "instruction stream reached end-of-version with pending literal blocks"
                    )
                self.output_image.save()
                return self.reader.tell()
            if opcode == 2:
                self.select_source_file(self.read_nonnegative_varint("file id"))
                continue
            if opcode in (3, 4):
                literal_prefix = (
                    self.read_nonnegative_varint("literal prefix")
                    if opcode == 4
                    else 0
                )
                self.write_output_block(
                    self.read_inline_output_block(),
                    literal_prefix=literal_prefix,
                )
                continue
            if opcode == 5:
                self.process_pending_literals()
                continue
            if opcode == 6:
                self.apply_single_byte_delta()
                continue
            if opcode == 7:
                self.apply_uniform_add_queue(1)
                continue
            if opcode == 8:
                self.deferred_output_blocks.append(self.read_inline_output_block())
                continue
            if opcode in (9, 10):
                literal_prefix = (
                    self.read_nonnegative_varint("literal prefix")
                    if opcode == 10
                    else 0
                )
                block_index = self.read_nonnegative_varint("output block index")
                if block_index >= len(self.deferred_output_blocks):
                    raise PatchError(
                        f"output block index {block_index} is out of range at "
                        f"{self.reader.tell() - 1:#x}"
                    )
                self.write_output_block(
                    self.deferred_output_blocks[block_index],
                    literal_prefix=literal_prefix,
                )
                continue
            if opcode in (11, 12):
                if opcode == 12:
                    literal_prefix = self.read_nonnegative_varint("literal prefix")
                    self.queue_pending_literal(literal_prefix, self.output_cursor)
                length = self.read_nonnegative_varint("fill length")
                self.fill_output_with_pattern(b"\x00", length)
                continue
            if opcode == 13:
                self.apply_queue_type_d()
                continue
            if opcode == 14:
                self.apply_uniform_add_queue(1)
                continue
            if opcode == 15:
                self.apply_uniform_add_queue(2)
                continue
            if opcode == 16:
                self.apply_uniform_add_queue(4)
                continue
            if opcode in (17, 18, 19, 20, 21, 22):
                literal_prefix = 0
                if opcode >= 20:
                    literal_prefix = self.read_nonnegative_varint("literal prefix")
                    self.queue_pending_literal(literal_prefix, self.output_cursor)
                pattern_width = {17: 1, 18: 2, 19: 4, 20: 1, 21: 2, 22: 4}[opcode]
                pattern = self.reader.read_bytes(pattern_width)
                length = self.read_nonnegative_varint("fill length")
                self.fill_output_with_pattern(pattern, length)
                continue
            raise PatchError(
                f"unsupported opcode {opcode:#x} at offset {self.reader.tell() - 1:#x}"
            )

        raise PatchError(
            "instruction stream ended without an opcode 0x01 version terminator"
        )

    def apply(self) -> None:
        if self.expected_input_checksum is not None:
            current_bytes = (
                self.out_path.read_bytes() if self.out_path.exists() else b""
            )
            verify_checksum(
                current_bytes,
                self.expected_input_checksum,
                context=f"source file for {self.record.path!r}",
            )
        self.apply_one_version()
        if not self.reader.eof():
            raise PatchError(
                f"instruction stream for {self.record.path!r} has {self.reader.remaining()} "
                f"trailing bytes after one version payload"
            )
        if self.expected_output_checksum is not None:
            verify_checksum(
                self.out_path.read_bytes(),
                self.expected_output_checksum,
                context=f"output file for {self.record.path!r}",
            )
# === apply ===

INPUT_TRAILER_SIZE = 8
INPUT_TRAILER_OFFSET_SIZE = 4
INPUT_TRAILER_SIGNATURE = b"DKNJ"


def record_stream_bounds(record: Record) -> Optional[tuple[int, int]]:
    stream_offset: Optional[int] = None
    if record.compressed_offset is not None:
        stream_offset = record.compressed_offset
    elif record.stream_offset is not None:
        stream_offset = record.stream_offset
    if stream_offset is None:
        return None

    stream_end = record.next_record_offset
    if record.compressed_size is not None:
        stream_end = stream_offset + record.compressed_size
        if stream_end < stream_offset or stream_end > record.next_record_offset:
            raise PatchError(
                f"record at {record.offset:#x} declares compressed payload ending at "
                f"{stream_end:#x} outside record boundary {record.next_record_offset:#x}"
            )
    return stream_offset, stream_end


def record_version_output_size(version: RecordVersion) -> Optional[int]:
    if version.record.type_2000 is not None:
        return version.record.decompressed_size

    metadata = version.record.type_5000
    if metadata is None:
        return version.record.decompressed_size
    if version.version_index == 0 and metadata.secondary_entry is not None:
        return metadata.secondary_entry.size_hint
    return metadata.primary_entry.size_hint


def load_input_package_bytes(input_path: Path) -> bytes:
    raw = input_path.read_bytes()
    if len(raw) < INPUT_TRAILER_SIZE:
        raise PatchError(
            f"input file is too small to contain the expected trailer: {input_path}"
        )

    trailer = raw[-INPUT_TRAILER_SIZE:]
    start_offset = int.from_bytes(trailer[:INPUT_TRAILER_OFFSET_SIZE], "little")
    if trailer[INPUT_TRAILER_OFFSET_SIZE:] != INPUT_TRAILER_SIGNATURE:
        return raw
        #raise PatchError(
        #    f"input file {input_path} is missing the expected trailer signature "
        #    f"{INPUT_TRAILER_SIGNATURE!r}"
        #)
    if start_offset >= len(raw) - INPUT_TRAILER_SIZE:
        raise PatchError(
            f"input file {input_path} trailer offset {start_offset:#x} does not "
            f"point to package data"
        )

    data = bytearray(raw[start_offset:])
    # The trailer offset identifies where the package begins in the
    # wrapper executable; normalize it so the package bytes match the extracted
    # blob and existing package hashes remain stable.
    data[-INPUT_TRAILER_SIZE:-INPUT_TRAILER_OFFSET_SIZE] = (
        b"\x00" * INPUT_TRAILER_OFFSET_SIZE
    )
    return bytes(data)


def decompress_record_stream(
    data: bytes,
    stream_offset: int,
    stream_end_offset: int,
    expected_compressed_size: Optional[int] = None,
) -> CompressedStream:
    payload, bytes_consumed = decompress_stream(data[stream_offset:stream_end_offset])
    if (
        expected_compressed_size is not None
        and bytes_consumed != expected_compressed_size
    ):
        raise PatchError(
            f"compressed payload at {stream_offset:#x} consumed {bytes_consumed:#x}, "
            f"expected {expected_compressed_size:#x}"
        )
    if stream_offset + bytes_consumed > stream_end_offset:
        raise PatchError(
            f"compressed payload at {stream_offset:#x} overruns bounded stream ending at "
            f"{stream_end_offset:#x}"
        )
    return CompressedStream(
        offset=stream_offset,
        bytes_consumed=bytes_consumed,
        payload=payload,
    )


def iter_record_payloads(
    package: Package, data: bytes
) -> tuple[RecordFileVersions, ...]:
    files: list[RecordFileVersions] = []
    for record in package.records:
        versions = iter_record_version_payloads(record, data)
        if not versions:
            continue
        files.append(RecordFileVersions(record=record, versions=versions))
    return tuple(files)


def matches_file_filters(path: str, filters: tuple[str, ...]) -> bool:
    if not filters:
        return True

    normalized_path = path.lower()
    return any(fnmatch.fnmatchcase(normalized_path, pattern.lower()) for pattern in filters)


def parse_type_5000_history_chunk(
    data: bytes,
    start_offset: int,
    *,
    path: str,
) -> tuple[Record, int]:
    reader = BufferReader(data, start_offset)
    header_kind = reader.read_u16le()
    variant_flags = reader.read_u16le()
    inline_kind = reader.read_u8()
    output_size = reader.read_u32le()
    compressed_size = reader.read_u32le()
    checksum = reader.read_bytes(10)

    expected_name = expected_record_name(path)
    primary_entry = read_type_5000_entry_metadata(
        reader,
        start_offset=start_offset,
        expected_name=expected_name,
        entry_index=1,
    )
    stream_offset = reader.tell()
    next_offset = stream_offset + compressed_size
    if next_offset < stream_offset or next_offset > len(data):
        raise PatchError(
            f"type-0x5000 history chunk at {start_offset:#x} overruns package payload"
        )

    return (
        Record(
            offset=start_offset,
            flags=0x5000,
            subflags=None,
            path=path,
            next_record_offset=next_offset,
            history_version_count=1,
            body_offset=start_offset,
            stream_offset=stream_offset,
            compressed_size=compressed_size,
            checksum=checksum,
            decompressed_size=output_size,
            type_5000=Type5000RecordMetadata(
                header_kind=header_kind,
                inline_kind=inline_kind,
                is_instruction_stream=(header_kind == TYPE_5000_PATCH_HEADER_KIND),
                variant_flags=variant_flags,
                primary_entry=primary_entry,
                secondary_entry=None,
                entries=(primary_entry,),
            ),
        ),
        next_offset,
    )


def iter_record_version_payloads(
    record: Record, data: bytes
) -> tuple[RecordVersion, ...]:
    bounds = record_stream_bounds(record)
    if bounds is None:
        return ()

    base_stream_offset, base_stream_end = bounds
    versions: list[RecordVersion] = [
        RecordVersion(
            record=record,
            version_index=0,
            stream_offset=base_stream_offset,
            stream_end=base_stream_end,
        )
    ]
    expanded_count = 1
    if record.type_5000 is None or record.history_version_count <= 1:
        return tuple(versions)

    next_offset = base_stream_end
    while next_offset < record.next_record_offset:
        chunk_record, next_offset = parse_type_5000_history_chunk(
            data,
            next_offset,
            path=record.path,
        )
        chunk_bounds = record_stream_bounds(chunk_record)
        if chunk_bounds is None:
            raise PatchError(
                f"type-0x5000 history chunk at {chunk_record.offset:#x} has no payload stream"
            )
        versions.append(
            RecordVersion(
                record=chunk_record,
                version_index=expanded_count,
                stream_offset=chunk_bounds[0],
                stream_end=chunk_bounds[1],
            )
        )
        expanded_count += 1

    if expanded_count != record.history_version_count:
        raise PatchError(
            f"record at {record.offset:#x} expanded to {expanded_count} version payload(s), "
            f"expected {record.history_version_count}"
        )
    return tuple(versions)


def write_record_payload(target_dir: Path, record_path: str, payload: bytes) -> None:
    out_path = resolve_casefold_path(target_dir, record_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(payload)


def expected_input_checksum(version: RecordVersion) -> Optional[bytes]:
    metadata = version.record.type_5000
    if (
        metadata is None
        or metadata.secondary_entry is None
        or version.version_index != 0
    ):
        return None
    return metadata.primary_entry.checksum


def calc_expected_output_checksum(version: RecordVersion) -> Optional[bytes]:
    if version.record.type_2000 is not None:
        return version.record.type_2000.checksum

    metadata = version.record.type_5000
    if metadata is None:
        return None
    if version.version_index == 0 and metadata.secondary_entry is not None:
        return metadata.secondary_entry.checksum
    return metadata.primary_entry.checksum


def detect_file_version_state(
    file_versions: RecordFileVersions, file_path: Optional[Path]
) -> tuple[str, int]:
    """Classify the current file and identify the next version to apply.

    The returned start index is the first version that still needs to be
    applied. A value equal to ``len(file_versions.versions)`` means the file is
    already at the final checkpoint and no work is needed.
    """

    versions = file_versions.versions
    if file_path is None or not file_path.exists():
        if versions[0].record.is_instruction_stream:
            return "missing", 0
        return "ok", 0

    file_checksums = set(compute_file_checksums(file_path))

    final_checksum = calc_expected_output_checksum(versions[-1])
    if final_checksum is not None and final_checksum in file_checksums:
        return "already_updated", len(versions)

    initial_checksum = expected_input_checksum(versions[0])
    if initial_checksum is not None and initial_checksum in file_checksums:
        return "ok", 0

    for version_index in range(len(versions) - 2, -1, -1):
        checksum = calc_expected_output_checksum(versions[version_index])
        if checksum is not None and checksum in file_checksums:
            return "ok", version_index + 1

    if versions[0].record.is_instruction_stream:
        return "unknown", 0
    return "ok", 0


def apply_record_payloads(
    package: Package,
    data: bytes,
    target_dir: Path,
    filters: tuple[str, ...],
    quiet: bool = False,
    lower: bool = False
) -> dict[str, int]:
    files = iter_record_payloads(package, data)
    result = []
    for file_versions in files:
        path = file_versions.record.path
        if lower:
          path = path.lower()
        if not matches_file_filters(path, filters):
            continue
        _, start_index = detect_file_version_state(
            file_versions, resolve_casefold_path(target_dir, path)
        )
        if start_index >= len(file_versions.versions):
            summary["already_patched"] += 1
            if not quiet:
                print(f"{path}: already patched")
            continue
        applied_any = False
        failed = False
        is_new = False
        for version in file_versions.versions:
            if version.version_index < start_index:
                continue
            applied_any = True
            try:
                output_size = record_version_output_size(version)
                stream = decompress_record_stream(
                    data,
                    stream_offset=version.stream_offset,
                    stream_end_offset=version.stream_end,
                    expected_compressed_size=version.record.compressed_size,
                )
                if not version.record.is_instruction_stream:
                    version_path = version.record.path
                    if lower:
                        version_path = version_path.lower()
                    write_record_payload(target_dir, version_path, stream.payload)
                    expected_output_checksum = calc_expected_output_checksum(version)
                    is_new = True
                    if expected_output_checksum is not None:
                        verify_checksum(
                            stream.payload,
                            expected_output_checksum,
                            context=f"output file for {version.record.path!r}",
                        )
                    continue

                entry = (
                    version.record.type_5000.secondary_entry
                    if version.version_index == 0
                    else version.record.type_5000.primary_entry
                )
                PatchApplier(
                    stream.payload,
                    target_dir,
                    record=version.record,
                    output_size=entry.size_hint,
                    stream_offset=0,
                    expected_input_checksum=expected_input_checksum(version),
                    expected_output_checksum=calc_expected_output_checksum(version),
                ).apply()
            except Exception as e:
                if isinstance(e, PatchError):
                    logging.warning(f"{path}: patch failed {e}")
                else:
                    logging.exception(f"{path}: patch failed")
                failed = True
                break
        if applied_any:
            status = "failed" if failed else ("new" if is_new else "patched")
            result.append((path, status))
            if not quiet:
                print(f"{path}: {status}")
    return result


def apply_package(
    package: Package,
    package_bytes: bytes,
    target_dir: Path,
    filters: tuple[str, ...] = (),
    quiet: bool = False,
    lower: bool = False
) -> dict[str, int]:
    return apply_record_payloads(
        package, package_bytes, target_dir, filters, quiet, lower
    )


def build_target_file_lookup(target_dir: Path) -> dict[str, Path]:
    if not target_dir.is_dir():
        return {}
    return {
        normalize_rel_path(str(path.relative_to(target_dir))).lower(): path
        for path in target_dir.rglob("*")
        if path.is_file()
    }


def compute_file_checksums(file_path: Path) -> tuple[bytes, bytes]:
    """Compute both checksum variants used by  metadata."""
    data = file_path.read_bytes()
    return (
        update_checksum_state_bytes(data),
        update_cyclic_checksum_state_bytes(data),
    )


def calculate_status(
    file_versions: RecordFileVersions, target_dir: Path, target_files
):
    record = file_versions.record
    file_path = target_files.get(normalize_rel_path(record.path).lower())
    status,  = detect_file_version_state(file_versions, file_path)
    return status


def check_package(
    package: Package,
    data: bytes,
    target_dir: Path,
    verbose: bool = False,
    filters: tuple[str, ...] = (),
) -> dict[str, int]:
    """Check every file in the package against the target directory.

    Returns a dictionary with counts for each status.
    """
    statuses = {
        "missing": 0,
        "already_updated": 0,
        "ok": 0,
        "unknown": 0,
    }

    target_files = build_target_file_lookup(target_dir)

    for file_versions in iter_record_payloads(package, data):
        if not matches_file_filters(file_versions.record.path, filters):
            continue
        status = calculate_status(file_versions, target_dir, target_files)
        if verbose:
            record = file_versions.record
            print(f"{record.path}: {status.replace('', ' ')}")
        statuses[status] += 1

    return statuses


def list_package(
    package: Package,
    data: bytes,
    verbose: bool = False,
    filters: tuple[str, ...] = (),
) -> None:
    """List all recordfile entries in a format like `cmd.exe /c dir`.

    When combined with verbose mode (-v), also show version entries
    with the version filename suffixed by `@` and the version number.
    """
    files = tuple(
        file_versions
        for file_versions in iter_record_payloads(package, data)
        if matches_file_filters(file_versions.record.path, filters)
    )

    # First pass: determine max width for size column
    max_size = 0
    for file_versions in files:
        size = record_version_output_size(file_versions.versions[0])
        if size is not None and size > max_size:
            max_size = size
        if verbose:
            for version in file_versions.versions:
                vsize = record_version_output_size(version)
                if vsize is not None and vsize > max_size:
                    max_size = vsize

    size_width = len(f"{max_size:,}") if max_size > 0 else 1

    # Second pass: print with formatted sizes
    for file_versions in files:
        path = file_versions.record.path
        size = record_version_output_size(file_versions.versions[0])
        size_str = f"{size:,}" if size is not None else "0"
        print(f"{size_str:>{size_width}} {path}")
        if verbose:
            for version in file_versions.versions:
                vsize = record_version_output_size(version)
                vsize_str = f"{vsize:,}" if vsize is not None else "0"
                print(f"{vsize_str:>{size_width}} {path}@{version.version_index}")


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Standalone -style patch applier"
    )
    parser.add_argument(
        "-d",
        "--target-dir",
        help="Directory to write patched files into",
    )
    parser.add_argument("-v", "--verbose", help="Enable logging", action="store_true")
    parser.add_argument(
        "-l", "--list", help="List all recordfile entries", action="store_true"
    )
    parser.add_argument(
        "-c",
        "--check",
        help="Check if files in target directory match package versions",
        action="store_true",
    )
    parser.add_argument(
        "-q",
        "--quiet",
        help="Suppress summary output",
        action="store_true",
    )
    parser.add_argument("input", help="Patch/package file, e.g. D3_US_1.4_Patch.exe")
    parser.add_argument(
        "filters",
        nargs="*",
        default=(),
        help="Optional filename filters using fnmatch-like wildcards",
    )
    if hasattr(parser, "parse_intermixed_args"):
        args = parser.parse_intermixed_args()
    else:
        args = parser.parse_args()

    if not args.list and not args.check and args.target_dir is None:
        parser.error("-d/--target-dir is required unless using --list or --check")

    data = load_input_package_bytes(Path(args.input))
    filters = tuple(args.filters)

    if args.verbose:
        logging.basicConfig()
        logging.getLogger().setLevel(logging.INFO)

    try:
        package = parse_package(data)
        if args.list:
            list_package(package, data, verbose=args.verbose, filters=filters)
        elif args.check:
            if args.target_dir is None:
                parser.error("-d/--target-dir is required when using --check")
            target_dir = Path(args.target_dir)
            statuses = check_package(
                package,
                data,
                target_dir,
                args.verbose,
                filters,
            )
            # Print summary
            if not args.quiet:
                print(f"\nSummary:")
                print(f"  missing: {statuses['missing']}")
                print(f"  already updated: {statuses['already_updated']}")
                print(f"  ok: {statuses['ok']}")
                print(f"  unknown: {statuses['unknown']}")
        else:
            target_dir = Path(args.target_dir)
            result = apply_package(
                package=package,
                package_bytes=data,
                target_dir=target_dir,
                filters=filters,
                quiet=args.quiet,
            )
            if not args.quiet:
                summary = {}
                for res in result:
                  summary[res[1]] = summary.get(res[1], 0) + 1
                print("\nSummary:")
                print(f"  new: {apply_statuses['new']}")
                print(f"  patched: {apply_statuses['patched']}")
                print(f"  already patched: {apply_statuses['already_patched']}")
                print(f"  failed: {apply_statuses['failed']}")
    except PatchError as e:
        raise SystemExit(f"apply: {e}")
    return 0


class RTPatch:
  def __init__(self, input):
    self.input = input
  def __enter__(self) -> object:
    return self
  def __exit__(self, *args: object) -> None:
    return None
  def patch(self, dir, filters = [], lower = False):
    data = load_input_package_bytes(Path(self.input))
    package = parse_package(data)
    print("rtpatch input " + str(self.input))
    print("rtpatch dir " + str(dir))
    print("rtpatch filters " + repr(filters))
    result = apply_package(
        package=package,
        package_bytes=data,
        target_dir=Path(dir),
        filters=filters,
        quiet=False,
        lower=lower
    )
    return result


if __name__ == "__main__":
    raise SystemExit(main())
