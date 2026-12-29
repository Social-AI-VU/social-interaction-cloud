"""
NAO expression catalog and playback for MCP servers.
"""

from __future__ import annotations

from typing import Any

from sic_framework.devices.common_naoqi.naoqi_motion import NaoPostureRequest
from sic_framework.mcp.naoqi.naoqi_expressions import (
    NaoqiExpressions,
    animation_entries,
    posture_entry,
)

# Catalog version bumps when the JSON schema or expression list changes.
CATALOG_VERSION = 3
ROBOT_TYPE = "nao"

# If a name fits several entries, the first one is used. So sitting animations come last.
NAO_EXPRESSIONS: list[dict[str, Any]] = [
    posture_entry(
        "posture_stand", "Stand", "Go to the standard standing posture.", speed=0.5
    ),
    posture_entry("posture_stand_init", "StandInit", "Go to the initial stand posture."),
    posture_entry("posture_sit", "Sit", "Sit down."),
    posture_entry("posture_sit_relax", "SitRelax", "Sit in a relaxed pose."),
    posture_entry("posture_crouch", "Crouch", "Crouch posture."),
    {
        "id": "gesture_hey",
        "name": "Hey wave",
        "description": "Wave hello (Stand gesture).",
        "kind": "animation",
        "default_args": {"animation_path": "animations/Stand/Gestures/Hey_1"},
    },
    {
        "id": "gesture_show_sky",
        "name": "Show sky",
        "description": "Point or gesture toward the sky.",
        "kind": "animation",
        "default_args": {"animation_path": "animations/Stand/Gestures/ShowSky_5"},
    },
    {
        "id": "gesture_enthusiastic",
        "name": "Enthusiastic",
        "description": "Enthusiastic standing gesture.",
        "kind": "animation",
        "default_args": {"animation_path": "animations/Stand/Gestures/Enthusiastic_4"},
    },
    *animation_entries(
        "Stand/Gestures",
        """
        BowShort_1
        Enthusiastic_5
        Explain_1 Explain_2 Explain_3 Explain_4 Explain_5 Explain_6 Explain_7 Explain_8
        Explain_10 Explain_11
        Hey_6
        IDontKnow_1 IDontKnow_2
        Me_1 Me_2
        No_3 No_8 No_9
        Please_1
        Yes_1 Yes_2 Yes_3
        You_1 You_4
        YouKnowWhat_1 YouKnowWhat_5
        """,
    ),
    *animation_entries(
        "Stand/BodyTalk",
        """
        BodyTalk_1 BodyTalk_2 BodyTalk_3 BodyTalk_4 BodyTalk_5 BodyTalk_6 BodyTalk_7
        BodyTalk_8 BodyTalk_9 BodyTalk_10 BodyTalk_11 BodyTalk_12 BodyTalk_13
        BodyTalk_14 BodyTalk_15 BodyTalk_16 BodyTalk_17 BodyTalk_18 BodyTalk_19
        BodyTalk_20 BodyTalk_21 BodyTalk_22
        """,
    ),
    {
        "id": "gesture_bodytalk",
        "name": "Body talk",
        "description": "Seated body-language animation.",
        "kind": "animation",
        "default_args": {"animation_path": "animations/Sit/BodyTalk/BodyTalk_1"},
    },
    *animation_entries(
        "Sit/BodyTalk",
        """
        BodyTalk_2 BodyTalk_3 BodyTalk_4 BodyTalk_5 BodyTalk_6 BodyTalk_7 BodyTalk_8
        BodyTalk_9 BodyTalk_10 BodyTalk_11 BodyTalk_12
        """,
    ),
]

EXPRESSIONS = NaoqiExpressions(
    robot_type=ROBOT_TYPE,
    robot_name="NAO",
    catalog_version=CATALOG_VERSION,
    expressions=NAO_EXPRESSIONS,
    posture_request=NaoPostureRequest,
    notes=[
        "Full NAO animation list: "
        "http://doc.aldebaran.com/2-4/naoqi/motion/alanimationplayer-advanced.html",
        "Postures: http://doc.aldebaran.com/2-4/family/robots/postures_robot.html",
    ],
)

get_expressions_catalog = EXPRESSIONS.get_catalog
get_expressions_json = EXPRESSIONS.get_json
resolve_expression = EXPRESSIONS.resolve
play_nao_expression = EXPRESSIONS.play
