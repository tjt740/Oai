"""Build the browser's offline country tables with Python 3.13.

Download user-country-ipv4.csv and user-country-ipv6.csv from
https://github.com/sapics/ip-location-db/releases/tag/latest (user-country,
Open Data Commons PDDL 1.0). Pass their directory as the sole argument.
"""

import csv
import gzip
import sys
from ipaddress import IPv4Address, IPv6Address
from pathlib import Path

out = Path(__file__).resolve().parents[1] / "src/lib/ip-country"


def build(source: Path, version: int) -> bytes:
    # Each record is a network-order start address and a two-letter region.
    # Explicit gaps stop the preceding region from leaking into unassigned space.
    address = IPv4Address if version == 4 else IPv6Address
    table = bytearray()
    previous_end = -1
    with (source / f"user-country-ipv{version}.csv").open(encoding="ascii") as f:
        for start, end, code in csv.reader(f):
            first, last = address(start), address(end)
            if int(first) <= previous_end or last < first or len(code) != 2 or not code.isalpha() or not code.isupper():
                raise ValueError(f"Invalid range {start}–{end} ({code})")
            if int(first) > previous_end + 1:
                table.extend(address(previous_end + 1).packed + b"--")
            table.extend(first.packed + code.encode("ascii"))
            previous_end = int(last)
    if not table:
        raise ValueError("No ranges")
    if previous_end < (1 << (32 if version == 4 else 128)) - 1:
        table.extend(address(previous_end + 1).packed + b"--")
    return gzip.compress(table, compresslevel=9, mtime=0)


if __name__ == "__main__":
    tables = {v: build(Path(sys.argv[1]), v) for v in (4, 6)}
    out.mkdir(parents=True, exist_ok=True)
    for version, blob in tables.items():
        (out / f"ipv{version}.bin").write_bytes(blob)
        print(f"IPv{version}: {len(blob):,} bytes")
