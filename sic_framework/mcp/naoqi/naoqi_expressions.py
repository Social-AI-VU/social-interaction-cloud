"""
Expression catalog and playback for robots that run NAOqi (NAO and Pepper).

The lists of expressions are in ``nao_expressions.py`` and ``pepper_expressions.py``.
"""

from __future__ import annotations

from typing import Any, Callable, Optional

from sic_framework.devices.common_naoqi.naoqi_motion import NaoqiAnimationRequest
from sic_framework.mcp.expression_catalog import build_catalog, catalog_to_json


def posture_entry(
    expression_id: str, target_posture: str, description: str, speed: float = 0.4
) -> dict[str, Any]:
    """Return the catalog entry of a posture."""
    return {
        "id": expression_id,
        "name": target_posture,
        "description": description,
        "kind": "posture",
        "default_args": {"target_posture": target_posture, "speed": speed},
    }


def animation_entries(folder: str, names: str) -> list[dict[str, Any]]:
    """
    Return catalog entries for animations in one folder of the robot.

    The same animation name can exist in several folders. So the name of an entry says when
    the animation is for sitting or waiting.

    :param folder: Folder below ``animations/``, for example ``Stand/Gestures``.
    :param names: Names of the animations, with spaces in between.
    """
    label = ""
    if folder.startswith("Sit/"):
        label = " (sitting)"
    elif folder.endswith("/Waiting"):
        label = " (waiting)"
    return [
        {
            "id": "anim_{}_{}".format(folder.replace("/", "_"), name).lower(),
            "name": name.replace("_", " ") + label,
            "description": "Play {} animation{}.".format(name, label),
            "kind": "animation",
            "default_args": {"animation_path": "animations/{}/{}".format(folder, name)},
        }
        for name in names.split()
    ]


class NaoqiExpressions:
    """
    The expressions of one robot: the catalog for agents, and playback.

    An expression can be found by its id, its name, its posture or the last part of its animation
    path. If a name fits several expressions, the first one in the list is used. So put standing
    gestures before the other animations.

    :param robot_type: Type of the robot in the catalog, for example ``nao``.
    :param robot_name: Name of the robot in messages, for example ``NAO``.
    :param catalog_version: Raise it when the list of expressions changes.
    :param expressions: The catalog entries.
    :param posture_request: Request class for postures. Takes the posture and the speed.
    :param notes: Remarks for the reader of the catalog.
    """

    def __init__(
        self,
        *,
        robot_type: str,
        robot_name: str,
        catalog_version: int,
        expressions: list[dict[str, Any]],
        posture_request: Callable[[str, float], Any],
        notes: list[str],
    ):
        self.robot_type = robot_type
        self.robot_name = robot_name
        self.catalog_version = catalog_version
        self.expressions = expressions
        self.posture_request = posture_request
        self.notes = notes
        self._by_id = {entry["id"]: entry for entry in expressions}
        self._aliases = self._build_aliases()

    def _build_aliases(self) -> dict[str, str]:
        """Map common agent/user labels, in lower case, to catalog id values."""
        aliases = {expression_id.lower(): expression_id for expression_id in self._by_id}
        for entry in self.expressions:
            args = entry["default_args"]
            labels = [
                entry["name"],
                args.get("target_posture", ""),
                args.get("animation_path", "").split("/")[-1],
            ]
            for label in labels:
                if label:
                    aliases.setdefault(label.strip().lower(), entry["id"])
        return aliases

    def get_catalog(self) -> dict[str, Any]:
        """
        Return the full expression catalog for agents and other MCP clients.

        play_expression contract:

        - Required: expression_id, one of the id values in expressions.
        - Optional: speed (float), overrides posture transition speed for kind=posture only.
        """
        return build_catalog(
            robot_type=self.robot_type,
            catalog_version=self.catalog_version,
            expressions=list(self.expressions),
            play_expression={
                "description": (
                    "Play a catalogued expression on the robot. Pass expression_id; "
                    "for postures you may override speed (0.0-1.0)."
                ),
                "parameters": {
                    "expression_id": {
                        "type": "string",
                        "required": True,
                        "description": "Catalog entry id (see expressions[].id).",
                    },
                    "speed": {
                        "type": "number",
                        "required": False,
                        "description": "Only for kind=posture. Transition speed; default from catalog.",
                    },
                },
            },
            expression_kinds={
                "posture": {
                    "sic_request": self.posture_request.__name__,
                    "args": ["target_posture", "speed"],
                },
                "animation": {
                    "sic_request": "NaoqiAnimationRequest",
                    "args": ["animation_path"],
                },
            },
            notes=self.notes,
        )

    def get_json(self, *, indent: int = 2) -> str:
        """Serialize the catalog for MCP tool responses."""
        return catalog_to_json(self.get_catalog(), indent=indent)

    def resolve(self, expression_id: str) -> dict[str, Any]:
        """Look up a catalog entry or raise KeyError."""
        key = (expression_id or "").strip()
        found = self._aliases.get(key.lower())
        if found is None:
            known = ", ".join(sorted(self._by_id))
            raise KeyError(f"Unknown expression_id {key!r}. Known ids: {known}")
        return self._by_id[found]

    def play(
        self,
        robot: Any,
        expression_id: str,
        *,
        speed: Optional[float] = None,
        stub: bool = False,
        logger: Any = None,
    ) -> str:
        """
        Play one catalogued expression via ``robot.motion``.

        :param robot: Connected Nao or Pepper device (ignored when stub is True).
        :returns: Human-readable result message.
        """
        entry = self.resolve(expression_id)
        kind = entry["kind"]
        args = dict(entry["default_args"])

        if kind == "posture" and speed is not None:
            args["speed"] = float(speed)

        if stub:
            return (
                f"STUB: Would play expression {expression_id!r} ({entry['name']}, kind={kind}) "
                f"with args={args!r}."
            )

        if robot is None:
            raise RuntimeError(f"{self.robot_name} device is not connected.")

        if kind == "posture":
            target, posture_speed = args["target_posture"], args["speed"]
            robot.motion.request(self.posture_request(target, posture_speed))
            msg = f"{self.robot_name} posture {target!r} (speed={posture_speed:.2f})."
        elif kind == "animation":
            path = args["animation_path"]
            try:
                # Block so NAOqi errors (e.g. invalid BodyTalk paths) reach the MCP client.
                robot.motion.request(
                    NaoqiAnimationRequest(path), block=True, timeout=60.0
                )
            except Exception as exc:
                return f"ERROR: Failed to play animation {path!r}: {exc!r}"
            msg = f"{self.robot_name} animation {path!r} (played)."
        else:
            raise ValueError(
                f"Unsupported expression kind {kind!r} for {self.robot_name}."
            )

        if logger is not None:
            logger.info("Expression %s: %s", expression_id, msg)
        return msg
