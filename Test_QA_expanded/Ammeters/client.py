import math
from socket import AF_INET, SOCK_STREAM, socket
from typing import Optional


def request_current_from_ammeter(
    port: int,
    command: bytes,
    host: str = "localhost",
    timeout: Optional[float] = 5.0,
) -> float:
    with socket(AF_INET, SOCK_STREAM) as s:
        s.settimeout(timeout)
        s.connect((host, port))
        s.sendall(command)
        data = s.recv(1024)
    return parse_measurement(port, data)


def parse_measurement(port: int, data: bytes) -> float:
    """Turn an ammeter reply into a finite float, or raise an explicit error."""
    if not data:
        raise ConnectionError(f"Ammeter on port {port} returned no data")

    try:
        current = float(data.decode("utf-8").strip())
    except (UnicodeDecodeError, ValueError) as exc:
        raise ValueError(
            f"Ammeter on port {port} returned an invalid measurement: {data!r}"
        ) from exc

    if not math.isfinite(current):
        raise ValueError(f"Ammeter on port {port} returned a non-finite measurement")

    return current

