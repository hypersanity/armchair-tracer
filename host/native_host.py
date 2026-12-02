#!/usr/bin/env python3
"""Chrome native-messaging host for Armchair Tracer (the bridge; harnesses are chosen in host/harnesses.json).

Protocol (Chrome docs, "Native messaging"): each message is a 32-bit length in native byte order followed by
UTF-8 JSON, over stdin/stdout. Chrome starts this program; only extension IDs listed in the manifest's
allowed_origins may connect. Messages and replies are documented in host/bridge.py. Jobs run detached
(host/bridge.py as a worker), so a long run never depends on this process or the extension's service worker
staying alive; the extension polls "status".
"""
import json
import pathlib
import struct
import sys

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import bridge  # noqa: E402

MAX_IN = 1024 * 1024          # our own requests are small; Chrome allows far more, we refuse more than this
MAX_OUT = 1024 * 1024         # Chrome's limit for one message from the host


def read_msg(stream):
    """The next message: a JSON value, an error reply for a bad frame, or None at the end of input."""
    raw = stream.read(4)
    if len(raw) < 4:
        return None
    (n,) = struct.unpack('=I', raw)
    if n > MAX_IN:
        return {'type': 'error', 'error': f'message rule: {n} bytes is more than {MAX_IN}'}, True
    body = stream.read(n)
    if len(body) < n:
        return None
    try:
        return json.loads(body.decode('utf-8')), False
    except Exception:          # bad UTF-8, bad JSON, or nesting too deep for the decoder (RecursionError)
        return {'type': 'error', 'error': 'message rule: not UTF-8 JSON'}, True


def encode(obj):
    try:
        b = json.dumps(obj, ensure_ascii=False, allow_nan=False).encode('utf-8')
    except Exception:          # e.g. a lone surrogate echoed from the request, NaN, or nesting too deep
        b = json.dumps({'type': 'error', 'error': 'reply rule: the reply cannot be sent as UTF-8 JSON'}).encode()
    if len(b) > MAX_OUT:
        b = json.dumps({'type': 'error', 'error': f'reply rule: {len(b)} bytes is more than {MAX_OUT}'}).encode()
    return struct.pack('=I', len(b)) + b


def main(stdin, stdout):
    while True:
        got = read_msg(stdin)
        if got is None:
            break
        msg, bad = got
        if bad:
            reply = msg
        else:
            try:
                reply = bridge.handle(msg)
            except Exception as e:   # never a traceback instead of a reply
                reply = {'type': 'error', 'error': f'internal error: {type(e).__name__}'}
        stdout.write(encode(reply)); stdout.flush()
        if bad and reply['error'].endswith(f'more than {MAX_IN}'):
            break                    # the oversized body was not read, so the stream cannot continue


if __name__ == '__main__':
    main(sys.stdin.buffer, sys.stdout.buffer)
