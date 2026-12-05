"""Tessellate the ALCT layout into reusable, local-space viewport meshes."""

from itertools import pairwise
from math import cos, pi, sin, tau

from alct.blockout import digest, outline_area
from .model import compile_layout, geometry


ANCHOR_PREVIEW_BOUNDS = [[-18, -18, -18], [18, 18, 18]]


class Mesh:
    def __init__(self):
        self.vertices = []
        self.triangles = []
        self.indices = {}

    def face(self, *points):
        indices = []
        for point in points:
            point = tuple(round(v, 6) for v in point)
            if point not in self.indices:
                self.indices[point] = len(self.vertices)
                self.vertices.append(point)
            indices.append(self.indices[point])
        for a, b in pairwise(indices[1:]):
            if len({indices[0], a, b}) == 3:
                self.triangles.append((indices[0], a, b))

    def bridge(self, low, high):
        for i in range(len(low)):
            j = (i + 1) % len(low)
            self.face(low[i], low[j], high[j])
            self.face(low[i], high[j], high[i])

    def cap(self, loops, z, upward):
        # Split the planar cap into horizontal trapezoids. Even/odd crossing
        # pairs account for concavity, interior holes and the mouths of recesses.
        stations = sorted({point[1] for loop in loops for point in loop})
        edges = [(a, b) if a[1] < b[1] else (b, a) for loop in loops
                 for a, b in zip(loop, loop[1:] + loop[:1]) if a[1] != b[1]]

        def x_at(edge, y):
            (x0, y0), (x1, y1) = edge
            return x0 + (x1-x0)*(y-y0)/(y1-y0)

        for y0, y1 in pairwise(stations):
            mid = (y0 + y1)/2
            active = sorted((edge for edge in edges if edge[0][1] < mid < edge[1][1]),
                            key=lambda edge: x_at(edge, mid))
            for left, right in zip(active[::2], active[1::2]):
                points = [(x_at(left, y0), y0, z), (x_at(right, y0), y0, z),
                          (x_at(right, y1), y1, z), (x_at(left, y1), y1, z)]
                self.face(*(points if upward else points[::-1]))

    def data(self):
        return {"vertices": self.vertices, "triangles": self.triangles}


def ring(loop, z, outer=True):
    return [(x, y, z) for x, y in (loop if (outline_area(loop) > 0) == outer else loop[::-1])]


def profile(mesh, shape):
    sections = shape["sections"] if shape["kind"] == "profile_loft" else [
        {"outline_cm": shape["outline_cm"], "z_cm": z} for z in (0, shape["height_cm"])
    ]
    for a, b in pairwise(sections):
        mesh.bridge(ring(a["outline_cm"], a["z_cm"]), ring(b["outline_cm"], b["z_cm"]))
    height = sections[-1]["z_cm"]
    front, back = [sections[0]["outline_cm"]], [sections[-1]["outline_cm"]]
    for hole in shape.get("holes_cm", []):
        front.append(hole)
        back.append(hole)
        mesh.bridge(ring(hole, 0, False), ring(hole, height, False))
    for recess in shape.get("recesses", []):
        opening, depth = recess["outline_cm"], recess["depth_cm"]
        if recess["side"] == "start":
            front.append(opening)
            mesh.bridge(ring(opening, 0, False), ring(opening, depth, False))
            mesh.cap([opening], depth, False)
        else:
            back.append(opening)
            mesh.bridge(ring(opening, height-depth, False), ring(opening, height, False))
            mesh.cap([opening], height-depth, True)
    mesh.cap(front, 0, False)
    mesh.cap(back, height, True)


def rectangular(mesh, low, high):
    x0, y0, z0 = low
    x1, y1, z1 = high
    loop = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
    bottom, top = ring(loop, z0), ring(loop, z1)
    mesh.bridge(bottom, top)
    mesh.face(*bottom[::-1])
    mesh.face(*top)


def stairs(mesh, shape):
    depth, width, height = shape["size_cm"]
    count = shape["steps"]
    x0, x1 = -depth/2, depth/2
    outline = [(x0, 0), (x1, 0), (x1, height)]
    for i in range(count, 0, -1):
        x = x0 + (i-1)*depth/count
        outline.extend(((x, i*height/count), (x, (i-1)*height/count)))
    outline.pop()  # The first point already closes the profile.
    section = Mesh()
    profile(section, {"kind": "extrusion", "outline_cm": outline, "height_cm": width})
    for face in section.triangles:
        mesh.face(*[(x, width/2-y, z) for x, z, y in (section.vertices[i] for i in face)])


def sphere(mesh, radius):
    longitude, latitude = 32, 16
    rings = [[(radius*sin(pi*i/latitude)*cos(tau*j/longitude),
               radius*sin(pi*i/latitude)*sin(tau*j/longitude), radius*cos(pi*i/latitude))
              for j in range(longitude)] for i in range(latitude+1)]
    for high, low in pairwise(rings):
        mesh.bridge(low, high)


def torus(mesh, major, minor):
    rings = []
    for i in range(32):
        theta = tau*i/32
        rings.append([((major+minor*cos(phi))*cos(theta), (major+minor*cos(phi))*sin(theta), minor*sin(phi))
                      for phi in (tau*j/16 for j in range(16))])
    for current, following in zip(rings, rings[1:] + rings[:1]):
        mesh.bridge(current, following)


def preview_mesh(shape, limits):
    kind = shape["kind"]
    if kind == "mesh":
        return {"vertices": shape["vertices_cm"], "triangles": shape["triangles"]}
    mesh = Mesh()
    if kind in {"box", "asset"}:
        rectangular(mesh, *limits)
    elif kind == "stairs":
        stairs(mesh, shape)
    elif kind in {"extrusion", "profile_loft"}:
        profile(mesh, shape)
    elif kind == "sphere":
        sphere(mesh, shape["radius_cm"])
    elif kind == "torus":
        torus(mesh, shape["major_radius_cm"], shape["minor_radius_cm"])
    elif kind == "anchor":
        radius = ANCHOR_PREVIEW_BOUNDS[1][0]
        loop = [(radius, 0, 0), (0, radius, 0), (-radius, 0, 0), (0, -radius, 0)]
        for a, b in zip(loop, loop[1:] + loop[:1]):
            mesh.face(a, b, (0, 0, radius))
            mesh.face(b, a, (0, 0, -radius))
    return mesh.data()


def scene(layout):
    _, plan = compile_layout(layout)
    shapes = {row["label"]: row["shape"] for row in plan["objects"]}
    meshes, instances = {}, []
    for part in geometry(layout, plan):
        shape = shapes[part["alias"]]
        key = digest([shape, part["bounds"]])[:24]
        if key not in meshes:
            meshes[key] = preview_mesh(shape, part["bounds"])
        instance = {k: part[k] for k in ("alias", "structure", "component", "region", "role", "position", "basis")}
        instances.append({**instance, **({"color_hex": part["color_hex"]} if "color_hex" in part else {}),
                          "mesh": key, "proxy": shape["kind"] == "asset",
                          "bounds": ANCHOR_PREVIEW_BOUNDS if shape["kind"] == "anchor" else part["bounds"]})
    return {"meshes": meshes, "instances": instances}
