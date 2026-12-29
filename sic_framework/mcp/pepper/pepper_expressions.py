"""
Pepper expression catalog and playback for MCP servers.
"""

from __future__ import annotations

from typing import Any

from sic_framework.devices.common_naoqi.naoqi_motion import PepperPostureRequest
from sic_framework.mcp.naoqi.naoqi_expressions import (
    NaoqiExpressions,
    animation_entries,
    posture_entry,
)

# Catalog version bumps when the JSON schema or expression list changes.
CATALOG_VERSION = 1
ROBOT_TYPE = "pepper"

# If a name fits several entries, the first one is used. So waiting animations come last.
PEPPER_EXPRESSIONS: list[dict[str, Any]] = [
    posture_entry(
        "posture_stand", "Stand", "Go to the standard standing posture.", speed=0.5
    ),
    posture_entry("posture_stand_init", "StandInit", "Go to the initial stand posture."),
    posture_entry("posture_stand_zero", "StandZero", "Go to stand-zero posture."),
    posture_entry("posture_crouch", "Crouch", "Crouch posture."),
    *animation_entries(
        "Stand/Gestures",
        """
        BowShort_1
        But_1
        CalmDown_1 CalmDown_5 CalmDown_6
        Choice_1
        Desperate_1 Desperate_2 Desperate_4 Desperate_5
        Enthusiastic_4 Enthusiastic_5
        Everything_1 Everything_2 Everything_3 Everything_4
        Excited_1
        Explain_1 Explain_2 Explain_3 Explain_4 Explain_5 Explain_6 Explain_7 Explain_8
        Explain_10 Explain_11
        Far_1 Far_2 Far_3
        Give_3 Give_4 Give_5 Give_6
        Hey_1 Hey_3 Hey_4 Hey_6
        IDontKnow_1 IDontKnow_2 IDontKnow_3
        Me_1 Me_2 Me_4 Me_7
        No_1 No_2 No_3 No_8 No_9
        Nothing_2
        Please_1
        ShowFloor_1 ShowFloor_3 ShowFloor_4
        ShowSky_1 ShowSky_2 ShowSky_4 ShowSky_5 ShowSky_6 ShowSky_7 ShowSky_8 ShowSky_9
        ShowSky_11
        ShowTablet_2 ShowTablet_3
        Thinking_1 Thinking_3 Thinking_4 Thinking_6 Thinking_8
        Yes_1 Yes_2 Yes_3
        You_1 You_4
        YouKnowWhat_1 YouKnowWhat_2 YouKnowWhat_3 YouKnowWhat_5 YouKnowWhat_6
        """,
    ),
    *animation_entries(
        "Stand/Emotions/Positive",
        """
        Happy_4
        Hysterical_1
        Peaceful_1
        """,
    ),
    *animation_entries(
        "Stand/Emotions/Neutral",
        """
        Embarrassed_1
        """,
    ),
    *animation_entries(
        "Stand/Emotions/Negative",
        """
        Bored_1
        """,
    ),
    *animation_entries(
        "Stand/BodyTalk",
        """
        BodyTalk_1 BodyTalk_2 BodyTalk_3 BodyTalk_4 BodyTalk_5 BodyTalk_6 BodyTalk_7
        BodyTalk_8 BodyTalk_9 BodyTalk_10 BodyTalk_11 BodyTalk_12 BodyTalk_13
        BodyTalk_14 BodyTalk_15 BodyTalk_16
        """,
    ),
    *animation_entries(
        "Stand/Waiting",
        """
        ShowSky_1 ShowSky_2
        Think_1 Think_2 Think_3
        """,
    ),
]

EXPRESSIONS = NaoqiExpressions(
    robot_type=ROBOT_TYPE,
    robot_name="Pepper",
    catalog_version=CATALOG_VERSION,
    expressions=PEPPER_EXPRESSIONS,
    posture_request=PepperPostureRequest,
    notes=[
        "Pepper default animation list: "
        "http://doc.aldebaran.com/2-1/naoqi/audio/alanimatedspeech_advanced.html#juju-roboj-list-of-animations-available-by-default",
        "Pepper postures supported by SIC: Crouch, Stand, StandInit, StandZero.",
    ],
)

get_expressions_catalog = EXPRESSIONS.get_catalog
get_expressions_json = EXPRESSIONS.get_json
resolve_expression = EXPRESSIONS.resolve
play_pepper_expression = EXPRESSIONS.play
