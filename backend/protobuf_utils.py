# -*- coding: utf-8 -*-
"""纯 Python Protobuf Wire Format 解析器，用于解码 Antigravity SQLite Blob。"""

from __future__ import annotations


def parse_pb(buf: bytes | bytearray | memoryview) -> list[tuple[int, int, int | bytes]]:
    """按 Protobuf wire format 解析二进制块为 (field_num, wire_type, value) 列表。"""
    if not isinstance(buf, (bytes, bytearray, memoryview)):
        return []
    data = bytes(buf)
    i = 0
    n = len(data)
    fields: list[tuple[int, int, int | bytes]] = []
    while i < n:
        tag = 0
        shift = 0
        while i < n:
            b = data[i]
            i += 1
            tag |= (b & 0x7F) << shift
            if not (b & 0x80):
                break
            shift += 7
            if shift > 63:
                return fields
        fnum = tag >> 3
        wtype = tag & 7
        if wtype == 0:
            val = 0
            shift = 0
            while i < n:
                b = data[i]
                i += 1
                val |= (b & 0x7F) << shift
                if not (b & 0x80):
                    break
                shift += 7
                if shift > 63:
                    return fields
            fields.append((fnum, 0, val))
        elif wtype == 1:
            if i + 8 > n:
                break
            fields.append((fnum, 1, data[i : i + 8]))
            i += 8
        elif wtype == 2:
            ln = 0
            shift = 0
            while i < n:
                b = data[i]
                i += 1
                ln |= (b & 0x7F) << shift
                if not (b & 0x80):
                    break
                shift += 7
                if shift > 63:
                    return fields
            if i + ln > n:
                break
            fields.append((fnum, 2, data[i : i + ln]))
            i += ln
        elif wtype == 5:
            if i + 4 > n:
                break
            fields.append((fnum, 5, data[i : i + 4]))
            i += 4
        else:
            break
    return fields


def get_sub(fields: list[tuple[int, int, int | bytes]], fnum: int) -> list[int | bytes]:
    """提取指定字段编号的所有值。"""
    return [v for fn, _, v in fields if fn == fnum]


def decode_gen_meta(blob: bytes | bytearray) -> tuple[list[int], str, str, dict[int, int]] | None:
    """
    解码 Antigravity `gen_metadata.data`：
    返回 (step_idxs, model_disp, model_raw, usage_dict)。
    其中 usage_dict[2]=input_tokens, [3]=output_tokens, [5]=cache_read_tokens。
    """
    top = parse_pb(blob)
    m1_list = get_sub(top, 1)
    if not m1_list or not isinstance(m1_list[0], bytes):
        return None
    m1 = parse_pb(m1_list[0])
    usage: dict[int, int] = {}
    for ul in get_sub(m1, 4):
        if isinstance(ul, bytes):
            for fn, wt, val in parse_pb(ul):
                if wt == 0 and isinstance(val, int):
                    usage[fn] = val
    m19 = get_sub(m1, 19)
    m21 = get_sub(m1, 21)
    model_raw = m19[0].decode("utf-8", errors="ignore") if m19 and isinstance(m19[0], bytes) else ""
    model_disp = m21[0].decode("utf-8", errors="ignore") if m21 and isinstance(m21[0], bytes) else ""
    step_idxs: list[int] = []
    for s2 in get_sub(top, 2):
        if isinstance(s2, bytes):
            b = s2
            idx = 0
            while idx < len(b):
                val = 0
                shift = 0
                while idx < len(b):
                    byte = b[idx]
                    idx += 1
                    val |= (byte & 0x7F) << shift
                    if not (byte & 0x80):
                        break
                    shift += 7
                step_idxs.append(val)
        elif isinstance(s2, int):
            step_idxs.append(s2)
    return step_idxs, model_disp, model_raw, usage


def decode_step_timestamp(blob: bytes | bytearray) -> int | None:
    """解码 Antigravity `steps.metadata` 中的 field 1.1（Unix 秒时间戳）。"""
    if not blob:
        return None
    mp = parse_pb(blob)
    t1 = get_sub(mp, 1)
    if t1 and isinstance(t1[0], bytes):
        secs = get_sub(parse_pb(t1[0]), 1)
        if secs and isinstance(secs[0], int):
            return secs[0]
    return None
