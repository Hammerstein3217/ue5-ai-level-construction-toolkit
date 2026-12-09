import unittest

from alct.mesh_data import ue_faces


class MeshWindingTests(unittest.TestCase):
    vertices = [[0, 0, 0], [100, 0, 0], [0, 100, 0], [0, 0, 100]]
    inward = [[0, 2, 1], [0, 1, 3], [0, 3, 2], [1, 2, 3]]
    outward = [[0, 1, 2], [0, 3, 1], [0, 2, 3], [1, 3, 2]]

    def test_repairs_reversed_islands_independently(self):
        shifted = [[x+500, y, z] for x, y, z in self.vertices]
        second = [[i+4 for i in f] for f in self.outward]
        self.assertEqual(ue_faces(self.vertices + shifted, self.inward + second), self.outward + second)

    def test_preserves_enclosed_void_when_whole_mesh_is_reversed(self):
        inside = [[10+x/10, 10+y/10, 10+z/10] for x, y, z in self.vertices]
        cavity = [[i+4 for i in f] for f in self.outward]
        expected = self.outward + [[i+4 for i in f] for f in self.inward]
        self.assertEqual(ue_faces(self.vertices + inside, self.inward + cavity), expected)
        self.assertEqual(ue_faces(self.vertices + inside, expected), expected)
