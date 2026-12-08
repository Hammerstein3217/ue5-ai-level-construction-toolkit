import struct
import unittest
import zlib

from alct_layout.asset_card import rasterize


class CatalogueDepthTest(unittest.TestCase):
    def test_intersecting_faces_change_visibility_inside_one_triangle(self):
        points = ((0, 0), (10, 0), (0, 10))
        red = (220, 32, 12)
        blue = (15, 50, 180)
        a = ([(x, y, 5-x) for x, y in points], red)
        b = ([(x, y, 0) for x, y in points], blue)
        image = rasterize([a,b], 64,64)
        self.assertEqual(image, rasterize([b,a], 64,64))
        self.assertEqual(image[:8], bytes.fromhex("89504e470d0a1a0a"))
        start = image.index(b"IDAT")
        size = struct.unpack(">I",image[start-4:start])[0]
        rows = zlib.decompress(image[start+4:start+4+size])
        def pixel(x,y):
            i = y*(64*4+1)+1+x*4
            return tuple(rows[i:i+4])
        self.assertEqual(pixel(15,13), red+(255,))
        self.assertEqual(pixel(42,13), blue+(255,))
        self.assertEqual(pixel(63,63)[3], 0)
