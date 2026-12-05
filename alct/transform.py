"""Composition helpers using Unreal Rotator axes."""

import math


def axes(row):
    y, p, r = (math.radians(row.get(key, 0)) for key in ("yaw_deg", "pitch_deg", "roll_deg"))
    cy, sy, cp, sp, cr, sr = math.cos(y), math.sin(y), math.cos(p), math.sin(p), math.cos(r), math.sin(r)
    return ((cp*cy, cp*sy, sp), (sr*sp*cy-cr*sy, sr*sp*sy+cr*cy, -sr*cp),
            (-cr*sp*cy-sr*sy, sr*cy-cr*sp*sy, cr*cp))


def transform(p, rotation, shift):
    return [t + sum(v*a for v, a in zip(p, col)) for t, col in zip(shift, zip(*rotation))]


def inverse(p, rotation, shift):
    return [sum((v-t)*a for v, t, a in zip(p, shift, axis)) for axis in rotation]
