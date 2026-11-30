"""Wrap generated PNG renditions in the standard macOS ICNS container."""
import struct
import sys
from pathlib import Path

root = Path(sys.argv[1])
chunks = []
for kind, name in [(b'ic07', 'icon_128x128.png'), (b'ic08', 'icon_256x256.png'),
                   (b'ic09', 'icon_512x512.png'), (b'ic10', 'icon_512x512@2x.png')]:
    png = (root / name).read_bytes()
    chunks.append(kind + struct.pack('>I', len(png) + 8) + png)
payload = b''.join(chunks)
Path(sys.argv[2]).write_bytes(b'icns' + struct.pack('>I', len(payload) + 8) + payload)
