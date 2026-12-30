import os
import shutil
import subprocess
import threading
import time
import sys

from sic_framework import SICComponentManager, utils
from sic_framework.devices.common_reachy_mini.reachy_mini_camera import (
    ReachyMiniCamera,
    ReachyMiniCameraSensor,
)
from sic_framework.devices.common_reachy_mini.reachy_mini_daemon import wait_for_daemon
from sic_framework.devices.common_reachy_mini.reachy_mini_microphone import (
    ReachyMiniMicrophone,
    ReachyMiniMicrophoneSensor,
)
from sic_framework.devices.common_reachy_mini.reachy_mini_speakers import (
    ReachyMiniSpeakers,
    ReachyMiniSpeakersActuator,
)
from sic_framework.devices.common_reachy_mini.reachy_mini_motion import (
    ReachyMiniMotion,
    ReachyMiniMotionActuator,
)
from sic_framework.devices.common_reachy_mini.reachy_mini_imu import (
    ReachyMiniIMU,
    ReachyMiniIMUSensor,
)
from sic_framework.devices.common_reachy_mini.reachy_mini_autonomous import (
    ReachyMiniAutonomous,
    ReachyMiniAutonomousActuator,
)
from sic_framework.devices.common_reachy_mini.reachy_mini_eyes import (
    ReachyMiniEyes,
    ReachyMiniEyesActuator,
    ReachyMiniEyesConf,
)
from sic_framework.devices.device import SICDeviceManager

reachy_mini_active = False


class ReachyMiniDevice(SICDeviceManager):
    """Device manager for the Reachy Mini robot.

    Runs all SIC components locally and connects to the Reachy Mini daemon
    via the SDK over HTTP, following the same pattern as :class:`Desktop`.

    For ``"local"``, ``"sim"``, and ``"mockup-sim"`` modes the daemon is
    spawned automatically with its output silenced.  For ``"wireless"``
    the daemon is already running on the robot.

    The daemon can need more than a minute to start. The maximum is
    ``DAEMON_START_TIMEOUT`` seconds. To wait longer, change it before you
    create the device: ``ReachyMiniDevice.DAEMON_START_TIMEOUT = 300``.

    :param mode: ``"local"`` (USB-connected Lite), ``"sim"`` (MuJoCo
        simulation), ``"mockup-sim"`` (simulation without MuJoCo), or
        ``"wireless"`` (robot on the network).
    :type mode: str
    :param headless: Run daemon without GUI (sim/mockup-sim only).
    :type headless: bool
    :param wake_up_on_start: Wake up the robot when the daemon starts.
    :type wake_up_on_start: bool
    :param robot_ip: IP or hostname of the robot (wireless only). If None,
        the SDK falls back to ``reachy-mini.local``.
    :type robot_ip: str or None
    :param camera_conf: Configuration for the camera sensor.
    :param mic_conf: Configuration for the microphone sensor.
    :param speakers_conf: Configuration for the speaker actuator.
    :param motion_conf: Configuration for the motion actuator.
    :param imu_conf: Configuration for the IMU sensor (wireless only).
    :param autonomous_conf: Configuration for the autonomous movements:
        speaking movement and breathing (enabled by default) and head
        tracking (disabled by default). Pass
        ``ReachyMiniAutonomousConf(speaking_movement=False, breathing=False)``
        to start without them.
    :param eyes_conf: Configuration for the LED eyes (wireless only). The
        eyes are controlled through ``eyes_server.py`` running on the robot;
        by default the server is expected on ``robot_ip``.
    """

    _MODE_TO_CONNECTION = {
        "sim": "localhost_only",
        "mockup-sim": "localhost_only",
        "local": "localhost_only",
        "wireless": "network",
    }

    _SPAWN_MODES = ("local", "sim", "mockup-sim")

    #: How many seconds to wait for a daemon that SIC starts itself.
    DAEMON_START_TIMEOUT = 120

    _mini_instance = None
    _daemon_proc = None

    def __init__(self, mode="sim", headless=False, wake_up_on_start=True,
                 robot_ip=None,
                 camera_conf=None, mic_conf=None, speakers_conf=None,
                 motion_conf=None, imu_conf=None, autonomous_conf=None,
                 eyes_conf=None):
        super(ReachyMiniDevice, self).__init__(ip="127.0.0.1")

        self.mode = mode
        self.robot_ip = robot_ip
        self.manager = None

        self.configs[ReachyMiniCamera] = camera_conf
        self.configs[ReachyMiniMicrophone] = mic_conf
        self.configs[ReachyMiniSpeakers] = speakers_conf
        self.configs[ReachyMiniMotion] = motion_conf
        self.configs[ReachyMiniIMU] = imu_conf
        self.configs[ReachyMiniAutonomous] = autonomous_conf

        if eyes_conf is None:
            eyes_conf = ReachyMiniEyesConf()
        if eyes_conf.host is None:
            eyes_conf.host = robot_ip
        self.configs[ReachyMiniEyes] = eyes_conf

        global reachy_mini_active

        if not reachy_mini_active:
            try:
                if self.mode in self._SPAWN_MODES:
                    self._start_daemon(
                        sim=(self.mode == "sim"),
                        mockup_sim=(self.mode == "mockup-sim"),
                        headless=headless,
                        wake_up_on_start=wake_up_on_start,
                    )
                    wait_for_daemon(ReachyMiniDevice._daemon_proc, self.DAEMON_START_TIMEOUT, self.logger)

                self._connect_sdk()
            except Exception:
                # Do not leave a daemon running that nobody uses
                self.stop_device()
                raise

            if self.mode == "wireless" and wake_up_on_start:
                self.wake_up()

            # Build component list; IMU and eyes only for wireless
            components = [
                ReachyMiniCameraSensor,
                ReachyMiniMicrophoneSensor,
                ReachyMiniSpeakersActuator,
                ReachyMiniMotionActuator,
                ReachyMiniAutonomousActuator,
            ]
            if self.mode == "wireless":
                components.append(ReachyMiniIMUSensor)
                components.append(ReachyMiniEyesActuator)

            # SICApplication stops this manager with stop_device(). Hosted, so that the manager
            # does not stop earlier by itself and does not end the process.
            self.manager = SICComponentManager(
                components,
                client_id=utils.get_ip_adress(),
                auto_serve=False,
                component_group="ReachyMini",
                hosted=True,
            )

            # SICApplication only has a weak reference to the device. The use of self in this thread keeps the
            # device alive, so that it is also stopped when the program no longer uses it.
            def managed_serve():
                try:
                    self.manager.serve()
                finally:
                    self.manager.stop_component_manager()

            self.thread = threading.Thread(
                target=managed_serve,
                name="ReachyMiniComponentManager-singleton",
                daemon=True,
            )
            self.thread.start()

            reachy_mini_active = True

            # Start the autonomous movements right away so the robot comes
            # alive without the user having to touch reachy.autonomous.
            self.autonomous

    def _start_daemon(self, sim=False, mockup_sim=False, headless=False,
                      wake_up_on_start=True):
        """Spawn the reachy-mini daemon with its output silenced."""
        if sim and sys.platform == "darwin":
            mjpython = shutil.which("mjpython")
            daemon_bin = shutil.which("reachy-mini-daemon")
            if mjpython is None:
                raise RuntimeError(
                    "mjpython not found on PATH. "
                    "MuJoCo simulation on macOS requires mjpython: pip install mujoco"
                )
            if daemon_bin is None:
                raise RuntimeError(
                    "reachy-mini-daemon not found on PATH. "
                    "Install the reachy-mini package: pip install 'reachy-mini>=1.9.0'"
                )
            cmd = [mjpython, daemon_bin]
        else:
            daemon_bin = shutil.which("reachy-mini-daemon")
            if daemon_bin is None:
                raise RuntimeError(
                    "reachy-mini-daemon not found on PATH. "
                    "Install the reachy-mini package: pip install 'reachy-mini>=1.9.0'"
                )
            cmd = [daemon_bin]

        # Silence GStreamer WebRTC signalling logs in the daemon subprocess
        os.environ["RUST_LOG"] = "error,gst_plugin_webrtc_signalling=off"
        os.environ["WEBRTCSINK_SIGNALLING_SERVER_LOG"] = "error"

        cmd.extend(["--log-level", "CRITICAL"])
        if sim:
            cmd.append("--sim")
        elif mockup_sim:
            cmd.append("--mockup-sim")
        if headless:
            cmd.append("--headless")
        if not wake_up_on_start:
            cmd.append("--no-wake-up-on-start")

        self.logger.info("Starting Reachy Mini daemon: {}".format(" ".join(cmd)))
        ReachyMiniDevice._daemon_proc = subprocess.Popen(
            cmd,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )

    @staticmethod
    def _patch_mujoco_set_resolution():
        """Patch CameraBase.set_resolution to allow MuJoCo sim cameras.

        The SDK unconditionally calls set_resolution() during camera init,
        but raises RuntimeError for MujocoCameraSpecs. This is an SDK bug:
        the guard blocks initialization, not just runtime changes. The
        patch bypasses the guard for MuJoCo only; all other cameras
        delegate to the original method.
        """
        from reachy_mini.media.camera_base import CameraBase
        from reachy_mini.media.camera_constants import MujocoCameraSpecs

        original = CameraBase.set_resolution

        def patched_set_resolution(self, resolution):
            if isinstance(self.camera_specs, MujocoCameraSpecs):
                self._resolution = resolution
                self._apply_resolution(resolution)
                return
            original(self, resolution)

        CameraBase.set_resolution = patched_set_resolution

    @staticmethod
    def _patch_glib_mainloop_context():
        """Patch GLib.MainLoop to use the thread-default context.

        The SDK's GStreamer camera and audio classes create GLib.MainLoop()
        with no context, which claims the global default GLib main context.
        When run in background threads, this conflicts with OpenCV's Qt
        backend which also needs the default context for cv2.imshow().

        This patches MainLoop.__new__ so that a bare MainLoop() picks up
        the thread-default context instead of the global default. Combined
        with pushing a custom context as thread-default during the SDK
        constructor, all GStreamer loops and bus watches share a private
        context, leaving the global default free for Qt/OpenCV.
        """
        import gi
        gi.require_version("GLib", "2.0")
        from gi.repository import GLib

        _original_new = GLib.MainLoop.__new__

        def _patched_new(cls, context=None):
            if context is None:
                context = GLib.MainContext.get_thread_default()
            return _original_new(cls, context=context)

        GLib.MainLoop.__new__ = _patched_new

    def _create_sdk_instance(self, connection_mode):
        """Create a ReachyMini instance with GStreamer on a private context.

        Pushes a dedicated GLib.MainContext as the thread-default so that
        all GLib.MainLoop and bus.add_watch calls inside the SDK constructor
        attach to it instead of the global default context.
        """
        import gi
        gi.require_version("GLib", "2.0")
        from gi.repository import GLib
        from reachy_mini import ReachyMini

        kwargs = dict(
            connection_mode=connection_mode,
            spawn_daemon=False,
            log_level="ERROR",
        )
        if self.mode == "wireless" and self.robot_ip:
            kwargs["host"] = self.robot_ip

        ctx = GLib.MainContext.new()
        ctx.push_thread_default()
        try:
            return ReachyMini(**kwargs)
        finally:
            ctx.pop_thread_default()

    def _connect_sdk(self):
        """Create the shared ReachyMini SDK connection.

        A daemon that SIC started is already running here. Retries a few
        times, because it can still be busy right after its start.
        If media init fails due to the MuJoCo set_resolution SDK bug,
        patches the SDK and retries.
        """
        self._patch_glib_mainloop_context()

        connection_mode = self._MODE_TO_CONNECTION.get(self.mode, "auto")
        max_attempts = 3 if self.mode in self._SPAWN_MODES else 1

        self.logger.info("Connecting to Reachy Mini SDK (mode={}, connection_mode={}, host={})".format(
            self.mode, connection_mode, self.robot_ip or "reachy-mini.local"))

        for attempt in range(max_attempts):
            try:
                ReachyMiniDevice._mini_instance = self._create_sdk_instance(connection_mode)
                return
            except ConnectionError:
                if attempt < max_attempts - 1:
                    self.logger.info("Daemon not ready, retrying ({}/{})...".format(
                        attempt + 1, max_attempts))
                    time.sleep(2)
                else:
                    self.logger.error("Failed to connect to Reachy Mini daemon after {} attempts".format(
                        max_attempts))
                    raise
            except RuntimeError as e:
                if "Mujoco simulated camera" not in str(e):
                    raise
                self.logger.warning(
                    "MuJoCo camera set_resolution SDK bug hit; applying workaround")
                self._patch_mujoco_set_resolution()
                ReachyMiniDevice._mini_instance = self._create_sdk_instance(connection_mode)
                return

    def wake_up(self):
        """Enable the motors and play the wake-up motion."""
        if ReachyMiniDevice._mini_instance is None:
            raise RuntimeError("Reachy Mini SDK is not connected")
        autonomous = ReachyMiniAutonomousActuator.get_instance()
        if autonomous is None:
            ReachyMiniDevice._mini_instance.enable_motors()
            ReachyMiniDevice._mini_instance.wake_up()
            return
        from reachy_mini.reachy_mini import INIT_ANTENNAS_JOINT_POSITIONS, INIT_HEAD_POSE

        # The wake-up motion ends in the neutral pose
        with autonomous.paused(head=INIT_HEAD_POSE, antennas=INIT_ANTENNAS_JOINT_POSITIONS):
            ReachyMiniDevice._mini_instance.enable_motors()
            ReachyMiniDevice._mini_instance.wake_up()

    def rest(self, disable_motors=True):
        """Play the go-to-sleep motion and optionally disable the motors.

        Counterpart of :meth:`wake_up`, similar to NAOqi's rest.

        :param disable_motors: Disable the motors once the robot is in its sleep pose.
        :type disable_motors: bool
        """
        if ReachyMiniDevice._mini_instance is None:
            raise RuntimeError("Reachy Mini SDK is not connected")
        mini = ReachyMiniDevice._mini_instance
        autonomous = ReachyMiniAutonomousActuator.get_instance()
        if autonomous is None:
            mini.goto_sleep()
            if disable_motors:
                mini.disable_motors()
            return
        from reachy_mini.reachy_mini import SLEEP_ANTENNAS_JOINT_POSITIONS, SLEEP_HEAD_POSE

        # The sleep motion ends in the sleep pose; breathing waits for a wake-up
        with autonomous.paused(head=SLEEP_HEAD_POSE, antennas=SLEEP_ANTENNAS_JOINT_POSITIONS,
                               asleep=True):
            mini.goto_sleep()
            if disable_motors:
                mini.disable_motors()

    def stop_device(self):
        """Stop the Reachy Mini device and all its components."""
        global reachy_mini_active

        # The connection and the daemon belong to the device that has the running manager. Without a running manager,
        # the start failed and they must still be closed.
        if not self._stop_hosted_manager() and reachy_mini_active:
            return

        if ReachyMiniDevice._mini_instance is not None:
            self.logger.info("Closing Reachy Mini SDK connection")
            try:
                ReachyMiniDevice._mini_instance.__exit__(None, None, None)
            except Exception:
                pass
            ReachyMiniDevice._mini_instance = None

        if ReachyMiniDevice._daemon_proc is not None:
            self.logger.info("Stopping Reachy Mini daemon")
            ReachyMiniDevice._daemon_proc.terminate()
            try:
                ReachyMiniDevice._daemon_proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                ReachyMiniDevice._daemon_proc.kill()
            ReachyMiniDevice._daemon_proc = None

        reachy_mini_active = False

    @property
    def camera(self):
        return self._get_connector(ReachyMiniCamera)

    @property
    def mic(self):
        return self._get_connector(ReachyMiniMicrophone)

    @property
    def speakers(self):
        return self._get_connector(ReachyMiniSpeakers)

    @property
    def motion(self):
        return self._get_connector(ReachyMiniMotion)

    @property
    def imu(self):
        return self._get_connector(ReachyMiniIMU)

    @property
    def autonomous(self):
        return self._get_connector(ReachyMiniAutonomous)

    @property
    def eyes(self):
        if self.mode != "wireless":
            raise RuntimeError("The LED eyes are only available in wireless mode")
        return self._get_connector(ReachyMiniEyes)


reachy_mini_component_list = [
    ReachyMiniCameraSensor,
    ReachyMiniMicrophoneSensor,
    ReachyMiniSpeakersActuator,
    ReachyMiniMotionActuator,
    ReachyMiniIMUSensor,
    ReachyMiniAutonomousActuator,
    ReachyMiniEyesActuator,
]


if __name__ == "__main__":
    SICComponentManager(reachy_mini_component_list, component_group="ReachyMini")
