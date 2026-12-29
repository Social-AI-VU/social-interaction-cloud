"""Check who may use a robot on a shared Redis server, without a Redis server or a robot."""

import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from sic_framework.core.exceptions import DeviceReservationError
from sic_framework.core.sic_redis import SICRedisConnection
from sic_framework.devices.device import SICDeviceManager

ROBOT = "192.168.0.50"
ME = "192.168.0.2"
OTHER = "192.168.0.1"


def to_bytes(value):
    return value if isinstance(value, bytes) else value.encode()


class FakeRedis:
    """The few Redis commands that reservations use. Like Redis, it returns bytes."""

    def __init__(self):
        self.hashes = {}
        self.channels = []

    def hget(self, name, key):
        return self.hashes.get(name, {}).get(to_bytes(key))

    def hgetall(self, name):
        return dict(self.hashes.get(name, {}))

    def hset(self, name, mapping):
        fields = self.hashes.setdefault(name, {})
        new = [key for key in mapping if to_bytes(key) not in fields]
        fields.update({to_bytes(key): to_bytes(value) for key, value in mapping.items()})
        return len(new)

    def hdel(self, name, key):
        return int(self.hashes.get(name, {}).pop(to_bytes(key), None) is not None)

    def execute_command(self, *args):
        assert args == ("PUBSUB", "CHANNELS")
        return [channel.encode() for channel in self.channels]


class DeviceReservationTests(unittest.TestCase):
    def setUp(self):
        self.redis = SICRedisConnection.__new__(SICRedisConnection)
        self.redis._running_callbacks = []
        self.redis.reservation_map = "cache:reservations"
        self.redis.data_stream_map = "cache:data_streams"
        self.redis._redis = FakeRedis()
        self.device = SimpleNamespace(device_ip=ROBOT, _client_id=ME, _redis=self.redis, logger=Mock())

    def reserve(self):
        SICDeviceManager.set_reservation(self.device)

    def test_free_robot_is_reserved_without_a_warning(self):
        self.reserve()

        self.assertEqual(self.redis.get_reservation(ROBOT), ME)
        self.device.logger.warning.assert_not_called()

    def test_own_reservation_gives_no_warning(self):
        self.redis.set_reservation(ROBOT, ME)

        self.reserve()

        self.assertEqual(self.redis.get_reservation(ROBOT), ME)
        self.device.logger.warning.assert_not_called()

    def test_connected_client_keeps_the_robot(self):
        self.redis.set_reservation(ROBOT, OTHER)
        self.redis._redis.channels = ["sic:logging:" + OTHER]

        with self.assertRaises(DeviceReservationError):
            self.reserve()

        self.assertEqual(self.redis.get_reservation(ROBOT), OTHER)

    def test_disconnected_client_loses_the_robot(self):
        self.redis.set_reservation(ROBOT, OTHER)
        self.redis.set_data_stream("stream", {"client_id": OTHER})
        # 192.168.0.10 is connected. Its address starts with that of the disconnected client
        self.redis._redis.channels = ["sic:logging:" + OTHER + "0"]

        self.reserve()

        self.assertEqual(self.redis.get_reservation(ROBOT), ME)
        self.assertEqual(self.redis.get_data_stream_map(), {})


if __name__ == "__main__":
    unittest.main()
