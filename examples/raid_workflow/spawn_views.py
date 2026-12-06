"""Measure horizontal exposure and capsule clearance in an Unreal world."""
import math
import unreal


def measure(world, start, ignored=(), transparent=(), eye_offset_cm=48, distance_cm=800, samples=36):
    """start is a PlayerStart. eye_offset_cm is measured from the actor origin."""
    position = start.get_actor_location()
    eye = position + unreal.Vector(0, 0, eye_offset_cm)
    ignore_sight = [start, *ignored, *transparent]
    clear = 0
    for i in range(samples):
        angle = math.tau * i / samples
        end = eye + unreal.Vector(math.cos(angle)*distance_cm, math.sin(angle)*distance_cm, 0)
        hit = unreal.SystemLibrary.line_trace_single(world, eye, end, unreal.TraceTypeQuery.ECC_VISIBILITY,
                                                     True, ignore_sight, unreal.DrawDebugTrace.NONE)
        clear += not (hit and hit.to_tuple()[0])
    return {"rays": samples, "distance_cm": distance_cm, "open_directions": clear}


def can_step_forward(world, start, radius_cm, half_height_cm, distance_cm, ignored=(), center_offset_cm=-5):
    center = start.get_actor_location() + unreal.Vector(0, 0, center_offset_cm)
    end = center + start.get_actor_forward_vector() * distance_cm
    hit = unreal.SystemLibrary.capsule_trace_single(world, center, end, radius_cm, half_height_cm,
                                                    unreal.TraceTypeQuery.ECC_VISIBILITY, True,
                                                    [start, *ignored], unreal.DrawDebugTrace.NONE)
    return not (hit and hit.to_tuple()[0])
