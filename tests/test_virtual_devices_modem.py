# pylint: disable=protected-access
import unittest
from unittest.mock import MagicMock, patch

import dbus

from wb.nm_helper import virtual_devices


class ModemLookupTest(unittest.TestCase):
    def setUp(self):
        self.active = virtual_devices.ActiveConnection(MagicMock(), MagicMock(), "/active/1", MagicMock())
        self.active._read_device_dbus_properties = MagicMock(return_value={"Interface": "ttyUSB1"})
        self.active._read_modem_dbus_properties = MagicMock(return_value={"m3gpp-operator-name": "Op"})

    def test_modem_manager_failure_does_not_break_the_connection(self):
        self.active._bus.get_object.side_effect = dbus.exceptions.DBusException("ServiceUnknown")

        self.assertIsNone(self.active._find_modem_dbus_path_by_device("ttyUSB1"))

    def test_disappeared_modem_does_not_break_the_connection(self):
        """A modem removed between GetManagedObjects and reading its port."""
        manager = MagicMock()
        manager.GetManagedObjects.return_value = {"/modem/0": {}}
        modem = MagicMock()
        modem.Get.side_effect = dbus.exceptions.DBusException("UnknownObject")
        self.active._bus.get_object.side_effect = [MagicMock(), MagicMock()]
        with patch.object(virtual_devices.dbus, "Interface", side_effect=[manager, modem]):
            self.assertIsNone(self.active._find_modem_dbus_path_by_device("ttyUSB1"))

    def test_modem_is_found_by_primary_port(self):
        manager = MagicMock()
        manager.GetManagedObjects.return_value = {"/modem/0": {}, "/modem/1": {}}
        modem0, modem1 = MagicMock(), MagicMock()
        modem0.Get.return_value = "ttyUSB4"
        modem1.Get.return_value = "ttyUSB1"
        with patch.object(virtual_devices.dbus, "Interface", side_effect=[manager, modem0, modem1]):
            self.assertEqual("/modem/1", self.active._find_modem_dbus_path_by_device("ttyUSB1"))

    def test_lookup_error_while_reading_keeps_the_connection_state(self):
        self.active._bus.get_object.side_effect = dbus.exceptions.DBusException("AccessDenied")

        self.active.update({"Type": "gsm", "State": 2, "Devices": ["/devices/1"]})

        self.assertEqual(virtual_devices.ConnectionState.ACTIVATED, self.active.state.connection_state)
        self.assertEqual("ttyUSB1", self.active.state.device)
        self.assertIsNone(self.active._modem_path)

    def test_modem_is_looked_up_again_on_state_change(self):
        """ModemManager restarting when the connection was read: operator and signal must come later."""
        self.active._find_modem_dbus_path_by_device = MagicMock(side_effect=[None, "/modem/0"])

        self.active.update({"Type": "gsm", "State": 1, "Devices": ["/devices/1"]})
        self.active.update({"Type": "gsm", "Ip4Config": "/"})  # no state change: no lookup
        self.assertEqual(1, self.active._find_modem_dbus_path_by_device.call_count)
        self.active.update({"State": 2})

        self.assertEqual("/modem/0", self.active._modem_path)
        self.assertEqual("Op", self.active.state.operator_name)
        self.assertEqual(2, self.active._find_modem_dbus_path_by_device.call_count)

    def test_found_modem_is_not_looked_up_again(self):
        self.active._find_modem_dbus_path_by_device = MagicMock(return_value="/modem/0")

        self.active.update({"Type": "gsm", "State": 1, "Devices": ["/devices/1"]})
        self.active.update({"State": 2})

        self.assertEqual(1, self.active._find_modem_dbus_path_by_device.call_count)

    def test_modem_is_forgotten_without_a_device(self):
        self.active._find_modem_dbus_path_by_device = MagicMock(return_value="/modem/0")

        self.active.update({"Type": "gsm", "State": 2, "Devices": ["/devices/1"]})
        self.active.update({"State": 4, "Devices": []})

        self.assertIsNone(self.active._modem_path)
