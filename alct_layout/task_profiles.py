"""Versioned Paper authoring policies, independent of project measurements."""

from alct.blockout import BlockoutError


DEFAULT_TASK_PROFILE = "general@1"
TASK_PROFILES = {
    DEFAULT_TASK_PROFILE: {
        "label": "通用关卡",
        "guidance": "Shape the spaces, circulation, and editable geometry around the brief.",
    },
    "interior@1": {
        "label": "室内关卡",
        "guidance": """Use one spatial datum for the shell, partitions and floors. Verify real openings,
ceiling clearances, stairs and landings. Fit each playable room for its purpose and keep its connections clear.""",
    },
    "urban-block@1": {
        "label": "城市街区",
        "city_planning": True,
        "guidance": """Give streets, pedestrian approaches and courtyards distinct supported surfaces where the brief calls for them.
Check pavement at junctions, road shoulders and pad corners. Match grades and thresholds at approach edges.
Parking bays and maneuvering aisles need a continuous level surface or a designed drainage grade.
For each playable apartment block, register
building_access [{id,label,entry,rooms,levels:[{label,z_cm,structures,regions}]}] with at least two playable
rooms, actual floors and walls, and a public entry connection. Design the overall public paths, planting,
and gathering spaces from the brief.""",
    },
}


def get_task_profile(key):
    if not isinstance(key, str) or key not in TASK_PROFILES:
        raise BlockoutError("INVALID_TASK_PROFILE", "请选择工作台支持的任务配置和版本。")
    return TASK_PROFILES[key]


def task_profile_options():
    return {"default_task_profile": DEFAULT_TASK_PROFILE,
            "task_profiles": {key: {"label": profile["label"], "detail_kits": [],
                                    **({"city_planning": True} if profile.get("city_planning") else {})}
                              for key, profile in TASK_PROFILES.items()}}
