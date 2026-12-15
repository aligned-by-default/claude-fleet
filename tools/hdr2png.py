"""Repack a Radiance .hdr (RLE RGBE) into an RGBA PNG holding the raw RGBE bytes (decoded in viewer.js)."""
import sys, zlib, struct
import numpy as np

def read_hdr(path):
    data = open(path, "rb").read()
    i = data.index(b"\n\n") + 2
    j = data.index(b"\n", i)
    dims = data[i:j].split()
    h, w = int(dims[1]), int(dims[3])
    p = j + 1
    img = np.zeros((h, w, 4), np.uint8)
    for y in range(h):
        assert data[p] == 2 and data[p + 1] == 2, "only new-style RLE supported"
        p += 4
        for c in range(4):
            x = 0
            while x < w:
                n = data[p]; p += 1
                if n > 128:
                    n -= 128; img[y, x:x + n, c] = data[p]; p += 1
                else:
                    img[y, x:x + n, c] = np.frombuffer(data[p:p + n], np.uint8); p += n
                x += n
    return img

def write_png(path, img):
    """Pack the RGBE byte stream into an RGB PNG (no alpha, so browsers can't premultiply it).
    Row 0 pixel 0 stores the source width/height as two 24-bit values in pixels 0 and 1."""
    sh, sw, _ = img.shape
    payload = img.tobytes()
    w = 1024
    hdr = bytes([(sw >> 16) & 255, (sw >> 8) & 255, sw & 255, (sh >> 16) & 255, (sh >> 8) & 255, sh & 255])
    data = hdr + payload
    h = -(-len(data) // (3 * w))
    data = data + b"\x00" * (h * w * 3 - len(data))
    rows = [data[y * w * 3:(y + 1) * w * 3] for y in range(h)]
    raw = b"".join(b"\x00" + r for r in rows)
    def chunk(t, d): return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xffffffff)
    open(path, "wb").write(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b""))

if __name__ == "__main__":
    img = read_hdr(sys.argv[1]); write_png(sys.argv[2], img); print(img.shape)
