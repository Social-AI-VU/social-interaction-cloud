import json
import urllib.error
import urllib.parse
import urllib.request

from sic_framework.core.component_manager_python2 import SICComponentManager
from sic_framework.core.connector import SICConnector
from sic_framework.core.message_python2 import SICConfMessage, SICMessage, SICRequest
from sic_framework.core.actuator_python2 import SICActuator
from sic_framework.core.utils import is_sic_instance


EYE_COLORS = ("WHITE", "RED", "GREEN", "BLUE", "AMBER", "CYAN", "MAGENTA")
EYE_SIDES = ("LEFT", "RIGHT")


def _name(value):
    """Accept Color.RED / Eye.LEFT style enums as well as plain strings."""
    return getattr(value, "name", str(value)).upper()


class ReachyMiniEyesConf(SICConfMessage):
    """Configuration for Reachy Mini's LED eyes.

    The eyes (brainwavecollective/reachy-eyes) are plugged into the robot over
    USB, so they are controlled through ``eyes_server.py`` running on the
    robot. This component sends its commands to that server over HTTP.

    :param host: IP or hostname of the robot running the eyes server. If None,
        the device's ``robot_ip`` is used (or ``reachy-mini.local``).
    :param port: Port of the eyes server.
    :param timeout: Seconds to wait for the eyes server before giving up.
    :param token: Token the eyes server expects, if it was started with
        ``EYES_TOKEN`` set.
    """

    def __init__(self, host=None, port=8100, timeout=2.0, token=None):
        super(ReachyMiniEyesConf, self).__init__()
        self.host = host
        self.port = port
        self.timeout = timeout
        self.token = token


class ReachyMiniEyesColorRequest(SICRequest):
    """Set the color of the eyes.

    :param color: One of WHITE, RED, GREEN, BLUE, AMBER, CYAN, MAGENTA.
    :param eye: ``"LEFT"`` or ``"RIGHT"``; None sets both eyes.
    :param duration: Seconds to fade to the color, which then stays on.
        0 changes it instantly; None uses the eyes' default fade.
    """

    def __init__(self, color, eye=None, duration=None):
        super(ReachyMiniEyesColorRequest, self).__init__()
        self.color = _name(color)
        self.eye = None if eye is None else _name(eye)
        self.duration = duration


class ReachyMiniEyesBlinkRequest(SICRequest):
    """Blink the eyes once."""


class ReachyMiniEyesAckRequest(SICRequest):
    """Play the eyes' acknowledge effect."""


class ReachyMiniEyesStartleRequest(SICRequest):
    """Play the eyes' startle effect."""


class ReachyMiniEyesOffRequest(SICRequest):
    """Turn the eyes off."""


class ReachyMiniEyesIntensityRequest(SICRequest):
    """Set the brightness of the eyes.

    :param value: Brightness from 0.0 to 1.0.
    """

    def __init__(self, value):
        super(ReachyMiniEyesIntensityRequest, self).__init__()
        self.value = value


class ReachyMiniEyesEnergyRequest(SICRequest):
    """Set how strongly the eyes "breathe" (a gentle pulsing of the light).

    :param value: Strength from 0.0 (steady light) to 1.0.
    """

    def __init__(self, value):
        super(ReachyMiniEyesEnergyRequest, self).__init__()
        self.value = value


class ReachyMiniEyesBlinkingRequest(SICRequest):
    """Turn automatic blinking on or off.

    :param value: True to blink on their own, False to stop.
    """

    def __init__(self, value):
        super(ReachyMiniEyesBlinkingRequest, self).__init__()
        self.value = value


class ReachyMiniEyesStatusRequest(SICRequest):
    """Ask whether the eyes server is reachable and has the eyes connected."""


class ReachyMiniEyesStatusMessage(SICMessage):
    """Reply to :class:`ReachyMiniEyesStatusRequest`.

    :param reachable: The eyes server answered.
    :param connected: The eyes server has the eyes connected.
    """

    def __init__(self, reachable, connected):
        super(ReachyMiniEyesStatusMessage, self).__init__()
        self.reachable = reachable
        self.connected = connected


class ReachyMiniEyesActuator(SICActuator):
    """Controls Reachy Mini's LED eyes through the eyes server on the robot."""

    def __init__(self, *args, **kwargs):
        super(ReachyMiniEyesActuator, self).__init__(*args, **kwargs)
        host = self.params.host or "reachy-mini.local"
        self._base_url = "http://{}:{}".format(host, self.params.port)

    @staticmethod
    def get_conf():
        return ReachyMiniEyesConf()

    @staticmethod
    def get_inputs():
        return [
            ReachyMiniEyesColorRequest,
            ReachyMiniEyesBlinkRequest,
            ReachyMiniEyesAckRequest,
            ReachyMiniEyesStartleRequest,
            ReachyMiniEyesOffRequest,
            ReachyMiniEyesIntensityRequest,
            ReachyMiniEyesEnergyRequest,
            ReachyMiniEyesBlinkingRequest,
            ReachyMiniEyesStatusRequest,
        ]

    @staticmethod
    def get_output():
        return SICMessage

    def execute(self, request):
        if is_sic_instance(request, ReachyMiniEyesStatusRequest):
            return self._status()

        try:
            if is_sic_instance(request, ReachyMiniEyesColorRequest):
                self._set_color(request)
            elif is_sic_instance(request, ReachyMiniEyesBlinkRequest):
                self._call("blink")
            elif is_sic_instance(request, ReachyMiniEyesAckRequest):
                self._call("ack")
            elif is_sic_instance(request, ReachyMiniEyesStartleRequest):
                self._call("startle")
            elif is_sic_instance(request, ReachyMiniEyesOffRequest):
                self._call("off")
            elif is_sic_instance(request, ReachyMiniEyesIntensityRequest):
                self._call("intensity", v=self._unit(request.value, "intensity"))
            elif is_sic_instance(request, ReachyMiniEyesEnergyRequest):
                self._call("energy", v=self._unit(request.value, "energy"))
            elif is_sic_instance(request, ReachyMiniEyesBlinkingRequest):
                self._call("blinking", on=1 if request.value else 0)
        except Exception as e:
            self.logger.warning("Eyes command failed: {}".format(e))

        return SICMessage()

    def _set_color(self, request):
        if request.color not in EYE_COLORS:
            raise ValueError("unknown color '{}', expected one of {}".format(
                request.color, ", ".join(EYE_COLORS)))
        params = {"c": request.color}
        if request.eye is not None:
            if request.eye not in EYE_SIDES:
                raise ValueError("unknown eye '{}', expected LEFT or RIGHT".format(request.eye))
            params["eye"] = request.eye
        if request.duration is not None:
            params["duration"] = request.duration
        self._call("color", **params)

    @staticmethod
    def _unit(value, name):
        value = float(value)
        if not 0.0 <= value <= 1.0:
            raise ValueError("{} must be between 0.0 and 1.0".format(name))
        return value

    def _status(self):
        try:
            body = self._call("status")
        except Exception as e:
            self.logger.warning("Eyes server not reachable: {}".format(e))
            return ReachyMiniEyesStatusMessage(reachable=False, connected=False)
        return ReachyMiniEyesStatusMessage(reachable=True, connected=bool(body.get("connected")))

    def _call(self, command, **params):
        """Send a command to the eyes server and return its JSON reply."""
        url = "{}/{}".format(self._base_url, command)
        if params:
            url += "?" + urllib.parse.urlencode(params)
        headers = {}
        if self.params.token:
            headers["X-Eyes-Token"] = self.params.token

        try:
            with urllib.request.urlopen(
                urllib.request.Request(url, headers=headers), timeout=self.params.timeout
            ) as response:
                return json.loads(response.read().decode() or "{}")
        except urllib.error.HTTPError as e:
            try:
                message = json.loads(e.read().decode()).get("error", e.reason)
            except Exception:
                message = e.reason
            raise RuntimeError("eyes server replied {}: {}".format(e.code, message))
        except urllib.error.URLError as e:
            raise RuntimeError("cannot reach the eyes server at {} ({}); is eyes_server.py "
                               "running on the robot?".format(self._base_url, e.reason))

    def _cleanup(self):
        pass


class ReachyMiniEyes(SICConnector):
    component_class = ReachyMiniEyesActuator
    component_group = "ReachyMini"


if __name__ == "__main__":
    SICComponentManager([ReachyMiniEyesActuator], component_group="ReachyMini")
