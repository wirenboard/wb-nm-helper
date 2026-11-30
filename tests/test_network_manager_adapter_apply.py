"""
Saving a connection from the web UI. A running connection gets the new settings without being taken
down when NetworkManager can apply them live (Device.Reapply), otherwise it is reactivated in place:
never DeactivateConnection, so it never looks inactive.
"""

import copy
import unittest
from unittest.mock import MagicMock, patch

import dbus

from wb.nm_helper import network_manager_adapter
from wb.nm_helper.network_manager import (
    NM_ACTIVE_CONNECTION_STATE_ACTIVATED,
    NM_ACTIVE_CONNECTION_STATE_DEACTIVATED,
    NM_ACTIVE_CONNECTION_STATE_DEACTIVATING,
    NetworkManager,
    NMActiveConnection,
)
from wb.nm_helper.network_manager_adapter import (
    EthernetConnection,
    ModemConnection,
    WiFiConnection,
)

ETHERNET = {
    "connection": {
        "id": "wb-eth1",
        "uuid": "uuid-1",
        "type": "802-3-ethernet",
        "interface-name": "eth1",
        "autoconnect": True,
    },
    "ipv4": {"method": "auto"},
}

WIFI = {
    "connection": {"id": "wifi", "uuid": "uuid-1", "type": "802-11-wireless", "autoconnect": True},
    "802-11-wireless": {"ssid": dbus.Array([dbus.Byte(ord(c)) for c in "net"]), "mode": "infrastructure"},
    "802-11-wireless-security": {"key-mgmt": "wpa-psk"},
    "ipv4": {"method": "auto"},
}


class SaveConnectionTest(unittest.TestCase):
    def setUp(self):
        self.network_manager = MagicMock()
        self.device = MagicMock()
        self.applied = {"connection": {"id": "wb-eth1"}, "ipv4": {"method": "auto", "route-metric": -1}}
        self.device.get_applied_connection.return_value = (self.applied, 7)
        self.active_connection = MagicMock()
        self.active_connection.get_devices.return_value = [self.device]
        self.active_connection.get_property.return_value = NM_ACTIVE_CONNECTION_STATE_ACTIVATED

    def make_connection(self, settings, secrets=None):
        con = MagicMock()
        stored = {"settings": copy.deepcopy(settings)}
        con.get_settings.side_effect = lambda: copy.deepcopy(stored["settings"])
        con.update_settings.side_effect = lambda new: stored.update(settings=copy.deepcopy(dict(new)))
        con.get_path.return_value = "/org/freedesktop/NetworkManager/Settings/1"
        con.get_iface.return_value.GetSecrets.return_value = {"802-11-wireless-security": secrets or {}}
        self.network_manager.get_connections.return_value = [con]
        return con

    def save(self, handler, con, change, active=True):
        self.network_manager.find_active_connections.return_value = [self.active_connection] if active else []
        iface = copy.deepcopy(handler.get_connection(con))
        change(iface)
        network_manager_adapter.apply(iface, handler, self.network_manager, dry_run=False)

    def reapplied_ipv4(self):
        settings, version_id = self.device.reapply.call_args.args
        self.assertEqual(7, version_id)
        return settings["ipv4"]

    def test_dns_change_is_reapplied_without_taking_the_connection_down(self):
        con = self.make_connection(ETHERNET)

        self.save(EthernetConnection(), con, lambda iface: iface["ipv4"].update(dns="8.8.8.8"))

        con.update_settings.assert_called_once()
        self.assertIn("dns", self.reapplied_ipv4())
        self.network_manager.deactivate_connection.assert_not_called()
        self.network_manager.activate_connection.assert_not_called()

    def test_reapply_keeps_settings_applied_to_the_running_connection(self):
        con = self.make_connection(ETHERNET)

        self.save(EthernetConnection(), con, lambda iface: iface["ipv4"].update(dns="8.8.8.8"))

        settings, _ = self.device.reapply.call_args.args
        self.assertEqual({"id": "wb-eth1"}, settings["connection"])

    def test_metric_set_by_connection_manager_is_kept(self):
        """wb-connection-manager sets the metric on the running connection only, and only on its changes."""
        con = self.make_connection(ETHERNET)
        self.applied["ipv4"]["route-metric"] = 55

        self.save(EthernetConnection(), con, lambda iface: iface["ipv4"].update(dns="8.8.8.8"))

        self.assertEqual(55, self.reapplied_ipv4()["route-metric"])

    def test_metric_changed_by_the_user_is_applied(self):
        con = self.make_connection(ETHERNET)
        self.applied["ipv4"]["route-metric"] = 55

        self.save(EthernetConnection(), con, lambda iface: iface["ipv4"].update({"route-metric": 700}))

        self.assertEqual(700, self.reapplied_ipv4()["route-metric"])

    def test_refused_reapply_reactivates_in_place(self):
        con = self.make_connection(ETHERNET)
        self.device.reapply.side_effect = dbus.exceptions.DBusException("IncompatibleConnection")

        self.save(EthernetConnection(), con, lambda iface: iface["ipv4"].update(dns="8.8.8.8"))

        self.network_manager.activate_connection.assert_called_once_with(con, None)
        self.network_manager.deactivate_connection.assert_not_called()

    def test_changed_applied_settings_reactivate_in_place(self):
        """Another reapply (wb-connection-manager's metric) came in between: the version is stale."""
        con = self.make_connection(ETHERNET)
        self.device.reapply.side_effect = dbus.exceptions.DBusException("VersionIdMismatch")

        self.save(EthernetConnection(), con, lambda iface: iface["ipv4"].update(dns="8.8.8.8"))

        self.network_manager.activate_connection.assert_called_once_with(con, None)

    def test_other_changes_reactivate_in_place(self):
        con = self.make_connection(ETHERNET)

        self.save(EthernetConnection(), con, lambda iface: iface.update({"802-3-ethernet_mtu": 1400}))

        self.device.reapply.assert_not_called()
        self.network_manager.activate_connection.assert_called_once_with(con, None)
        self.network_manager.deactivate_connection.assert_not_called()

    def test_wifi_password_change_reactivates_in_place(self):
        con = self.make_connection(WIFI, secrets={"psk": "old-password"})

        self.save(
            WiFiConnection(), con, lambda iface: iface["802-11-wireless-security"].update(psk="new-one")
        )

        self.device.reapply.assert_not_called()
        self.network_manager.activate_connection.assert_called_once_with(con, None)

    def test_wifi_dns_change_is_reapplied(self):
        """The password is saved again with any change, but it is the same: still only ipv4 changed."""
        con = self.make_connection(WIFI, secrets={"psk": "password"})

        self.save(WiFiConnection(), con, lambda iface: iface["ipv4"].update(dns="8.8.8.8"))

        self.device.reapply.assert_called_once()
        self.network_manager.activate_connection.assert_not_called()

    def test_inactive_connection_is_only_saved(self):
        con = self.make_connection(ETHERNET)

        self.save(EthernetConnection(), con, lambda iface: iface["ipv4"].update(dns="8.8.8.8"), active=False)

        con.update_settings.assert_called_once()
        self.device.reapply.assert_not_called()
        self.network_manager.activate_connection.assert_not_called()

    def test_failed_save_leaves_the_running_connection_alone(self):
        con = self.make_connection(ETHERNET)
        con.update_settings.side_effect = dbus.exceptions.DBusException("InvalidProperty")

        with self.assertRaises(dbus.exceptions.DBusException):
            self.save(EthernetConnection(), con, lambda iface: iface["ipv4"].update(dns="8.8.8.8"))

        self.device.reapply.assert_not_called()
        self.network_manager.activate_connection.assert_not_called()
        self.network_manager.deactivate_connection.assert_not_called()

    def test_refused_reactivation_takes_the_connection_down(self):
        """It must not keep running with the old settings, e.g. on an interface it isn't bound to any more."""
        con = self.make_connection(ETHERNET)
        self.network_manager.activate_connection.side_effect = dbus.exceptions.DBusException(
            "NoSuitableDevice"
        )

        with self.assertLogs(level="ERROR"):
            self.save(EthernetConnection(), con, lambda iface: iface.update({"802-3-ethernet_mtu": 1400}))

        self.network_manager.deactivate_connection.assert_called_once_with(self.active_connection)

    def test_dbus_error_during_reapply_reactivates_in_place(self):
        """The saved settings can't be read back (NM is restarting): don't abort the whole save."""
        con = self.make_connection(ETHERNET)
        read_settings = con.get_settings.side_effect

        def get_settings():
            if con.update_settings.called:
                raise dbus.exceptions.DBusException("gone")
            return read_settings()

        con.get_settings.side_effect = get_settings

        self.save(EthernetConnection(), con, lambda iface: iface["ipv4"].update(dns="8.8.8.8"))

        self.device.reapply.assert_not_called()
        self.network_manager.activate_connection.assert_called_once_with(con, None)

    def test_deactivating_connection_of_an_in_place_reactivation_is_skipped(self):
        con = self.make_connection(ETHERNET)
        old = MagicMock()
        old.get_property.return_value = NM_ACTIVE_CONNECTION_STATE_DEACTIVATING
        self.network_manager.find_active_connections.return_value = [old, self.active_connection]

        self.assertIs(
            self.active_connection, network_manager_adapter.find_active_connection(self.network_manager, con)
        )

    def test_connection_already_down_is_not_brought_back_up(self):
        """NetworkManager still lists it for a moment after Down or after wb-connection-manager dropped it."""
        con = self.make_connection(ETHERNET)
        self.active_connection.get_property.return_value = NM_ACTIVE_CONNECTION_STATE_DEACTIVATED

        self.save(EthernetConnection(), con, lambda iface: iface.update({"802-3-ethernet_mtu": 1400}))

        con.update_settings.assert_called_once()
        self.device.reapply.assert_not_called()
        self.network_manager.activate_connection.assert_not_called()

    def test_failed_lookup_is_logged(self):
        con = self.make_connection(ETHERNET)
        self.network_manager.find_active_connections.side_effect = dbus.exceptions.DBusException("busy")

        with self.assertLogs(level="WARNING"):
            self.assertIsNone(network_manager_adapter.find_active_connection(self.network_manager, con))

    def test_unchanged_connection_is_not_touched(self):
        con = self.make_connection(ETHERNET)

        self.save(EthernetConnection(), con, lambda iface: None)

        con.update_settings.assert_not_called()
        self.device.reapply.assert_not_called()
        self.network_manager.activate_connection.assert_not_called()


class FindActiveConnectionsTest(unittest.TestCase):
    """Matched by the profile's object path: another profile can have the same id."""

    def test_matched_by_object_path(self):
        bus = MagicMock()
        network_manager = NetworkManager(bus)
        network_manager.get_property = MagicMock(return_value=["/active/1", "/active/2", "/active/3"])
        connections = {
            "/active/1": "/Settings/other-with-the-same-id",
            "/active/2": dbus.exceptions.DBusException("gone"),
            "/active/3": "/Settings/1",
        }

        def get_property(active_connection, name):
            value = connections[active_connection.get_path()]
            if isinstance(value, Exception):
                raise value
            return value

        con = MagicMock()
        con.get_path.return_value = "/Settings/1"
        with patch.object(NMActiveConnection, "get_property", autospec=True, side_effect=get_property):
            found = network_manager.find_active_connections(con)

        self.assertEqual(["/active/3"], [active_connection.get_path() for active_connection in found])


class ReapplyTest(unittest.TestCase):
    def test_modem_is_never_reapplied(self):
        """wb-connection-manager sets modem metrics with ifmetric, a reapply would reset them."""
        con = MagicMock()
        con.get_settings.return_value = {"connection": {"type": "gsm"}}
        active_connection = MagicMock()

        self.assertFalse(network_manager_adapter.reapply(con, active_connection, -1))

        active_connection.get_devices.assert_not_called()

    def test_modem_handler_type_is_gsm(self):
        self.assertEqual("gsm", ModemConnection().dbus_type)

    def test_profile_without_ipv4_is_reactivated(self):
        con = MagicMock()
        con.get_settings.return_value = {"connection": {"type": "802-3-ethernet"}}
        active_connection = MagicMock()
        active_connection.get_devices.return_value = [MagicMock()]

        self.assertFalse(network_manager_adapter.reapply(con, active_connection, -1))

    def test_connection_without_a_single_device_is_reactivated(self):
        con = MagicMock()
        con.get_settings.return_value = {"connection": {"type": "802-3-ethernet"}, "ipv4": {}}
        active_connection = MagicMock()
        active_connection.get_devices.return_value = []

        self.assertFalse(network_manager_adapter.reapply(con, active_connection, -1))


class ChangedSettingsTest(unittest.TestCase):
    def test_only_differing_keys(self):
        self.assertEqual(
            {"ipv4", "added", "removed"},
            network_manager_adapter.changed_settings(
                {"ipv4": {"dns": "8.8.8.8"}, "same": 1, "added": 2},
                {"ipv4": {}, "same": 1, "removed": 3},
            ),
        )
