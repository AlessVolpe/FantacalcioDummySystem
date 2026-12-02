# SPDX-License-Identifier: AGPL-3.0-only

"""Bounded two-part form-data profile, preserving exact metadata and file bytes.

Only plain browser-compatible CRLF multipart form-data is supported. This is
not a general MIME implementation. No nested MIME, transfer encoding, or
filename interpretation. The standard library parses bounded part headers.
"""

import re
from email import policy
from email.message import Message
from email.parser import BytesHeaderParser

from .candidate import MAX_REQUEST_BYTES, ImportParseError

MAX_PART_HEADER_BYTES = 4096
MAX_METADATA_BYTES = 64 * 1024


def parse_multipart(content_type: str, raw: bytes) -> tuple[bytes, bytes]:
    if (
        not raw
        or len(raw) > MAX_REQUEST_BYTES
        or any(ch in content_type for ch in "\r\n\x00")
        or len(content_type) > 512
    ):
        raise ImportParseError("Invalid multipart request")
    message = Message(policy=policy.default)
    message["Content-Type"] = content_type
    if message.defects or any(
        item.defects for item in message.values() if hasattr(item, "defects")
    ):
        raise ImportParseError("Invalid multipart Content-Type")
    if message.get_content_type() != "multipart/form-data":
        raise ImportParseError("Expected multipart form-data")
    boundary = message.get_boundary()
    if (
        boundary is None
        or re.fullmatch(r"[A-Za-z0-9'()+_,./:=? -]{1,70}", boundary) is None
        or boundary.endswith(" ")
    ):
        raise ImportParseError("Invalid multipart boundary")
    marker = b"--" + boundary.encode("ascii")
    beginning = marker + b"\r\n"
    ending = b"\r\n" + marker + b"--"
    if not raw.startswith(beginning):
        raise ImportParseError("Invalid multipart framing")
    if raw.endswith(ending + b"\r\n"):
        end = len(raw) - len(ending) - 2
    elif raw.endswith(ending):
        end = len(raw) - len(ending)
    else:
        raise ImportParseError("Invalid multipart framing")
    interior = raw[len(beginning) : end]
    separator = b"\r\n" + marker + b"\r\n"
    if interior.count(separator) != 1 or interior.count(b"\r\n" + marker) != 1:
        raise ImportParseError("Expected exactly two multipart members")
    parts: dict[str, bytes] = {}
    for chunk in interior.split(separator, 1):
        header, delimiter, data = chunk.partition(b"\r\n\r\n")
        if not delimiter or len(header) > MAX_PART_HEADER_BYTES or b"\x00" in header:
            raise ImportParseError("Invalid multipart headers")
        parsed = BytesHeaderParser(policy=policy.default).parsebytes(
            header + b"\r\n\r\n"
        )
        if parsed.defects or any(
            item.defects for item in parsed.values() if hasattr(item, "defects")
        ):
            raise ImportParseError("Invalid multipart headers")
        names = [name.lower() for name in parsed]
        if (
            len(set(names)) != len(names)
            or not set(names) <= {"content-disposition", "content-type"}
            or parsed.get_content_disposition() != "form-data"
        ):
            raise ImportParseError("Unsupported multipart headers")
        field = parsed.get_param("name", header="content-disposition")
        if (
            not isinstance(field, str)
            or field not in {"file", "metadata"}
            or field in parts
        ):
            raise ImportParseError("Unexpected or duplicate multipart member")
        if field == "metadata":
            if (
                parsed.get_filename() is not None
                or not 1 <= len(data) <= MAX_METADATA_BYTES
            ):
                raise ImportParseError("Invalid metadata member")
            # Decode later with errors=strict, never Django's replacement decoding.
            if parsed.get_content_type() not in {
                "text/plain",
                "application/json",
            } or parsed.get_content_charset() not in {None, "utf-8"}:
                raise ImportParseError("Invalid metadata media type")
        elif parsed.get_filename() is None:
            raise ImportParseError("Missing file member")
        parts[str(field)] = data
    if set(parts) != {"file", "metadata"}:
        raise ImportParseError("Missing multipart members")
    return parts["file"], parts["metadata"]
