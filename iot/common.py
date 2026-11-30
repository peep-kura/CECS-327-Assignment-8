"""Shared protocol helpers and the three supported queries."""
import json
import re
import struct

SUPPORTED_QUERIES = {
    1: "What is the average moisture inside our kitchen fridges in the past hours, week and month?",
    2: "What is the average water consumption per cycle across our smart dishwashers in the past hour, week and month?",
    3: "Which house consumed more electricity in the past 24 hours, and by how much?",
}
REJECT_MESSAGE = "Sorry, this query cannot be processed. Please try one of the supported queries."


def normalize(text: str) -> str:
    return re.sub(r"\s+", " ", text.strip().lower()).rstrip("?!. ")


_BY_TEXT = {normalize(q): qid for qid, q in SUPPORTED_QUERIES.items()}


def match_query(text: str):
    """Return the query id (1-3) for an exact supported query, else None."""
    return _BY_TEXT.get(normalize(text))


# --- length-prefixed JSON framing over TCP -------------------------------
def send_msg(sock, obj) -> None:
    data = json.dumps(obj).encode("utf-8")
    sock.sendall(struct.pack("!I", len(data)) + data)


def _recv_exact(sock, n: int) -> bytes:
    buf = b""
    while len(buf) < n:
        chunk = sock.recv(n - len(buf))
        if not chunk:
            raise ConnectionError("connection closed")
        buf += chunk
    return buf


def recv_msg(sock):
    (n,) = struct.unpack("!I", _recv_exact(sock, 4))
    return json.loads(_recv_exact(sock, n).decode("utf-8"))
