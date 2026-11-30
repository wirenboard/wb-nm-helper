# pylint: disable=protected-access
import unittest
from unittest.mock import MagicMock

import dbus

from wb.nm_helper import virtual_devices


class ActiveConnectionSubscriptionTest(unittest.TestCase):
    """A connection activated while it is being read must not stay 'activating'."""

    def setUp(self):
        self.active = virtual_devices.ActiveConnection(MagicMock(), MagicMock(), "/active/1", MagicMock())
        self.calls = MagicMock()
        self.active._active_connection_properties_changed_subscription = self.calls.properties
        self.active._ipv4_config_changed_subscription = self.calls.ipv4
        self.active._read_connection_dbus_properties = self.calls.read
        self.active._read_ipv4_dbus_properties = self.calls.read_ipv4
        self.calls.read.return_value = {"State": 1, "Connection": "/settings/1"}
        self.calls.read_ipv4.return_value = {}

    def names(self):
        return [name for name, _, _ in self.calls.mock_calls]

    def test_subscribes_before_reading(self):
        self.active.run()

        self.calls.properties.subscribe.assert_called_once_with(
            "/active/1", active_connection_path="/active/1"
        )
        self.assertLess(self.names().index("properties.subscribe"), self.names().index("read"))

    def test_unreadable_connection_is_unsubscribed(self):
        self.calls.read.side_effect = dbus.exceptions.DBusException("UnknownObject")

        with self.assertRaises(dbus.exceptions.DBusException), self.assertNoLogs(level="INFO"):
            self.active.run()  # it was never created: no "Remove active connection" either

        self.calls.properties.unsubscribe.assert_called_with()
        self.calls.ipv4.unsubscribe.assert_called_with()

    def test_subscribes_to_ip4config_before_reading_addresses(self):
        self.active.update({"State": 2, "Ip4Config": "/ip4/1"})

        self.calls.ipv4.subscribe.assert_called_once_with("/ip4/1", active_connection_path="/active/1")
        self.assertLess(self.names().index("ipv4.subscribe"), self.names().index("read_ipv4"))

    def test_cleared_ip4config_is_unsubscribed(self):
        self.active.update({"State": 4, "Ip4Config": "/"})

        self.calls.ipv4.unsubscribe.assert_called_once_with()
        self.calls.read_ipv4.assert_not_called()
