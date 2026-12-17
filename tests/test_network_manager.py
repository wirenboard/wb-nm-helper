from unittest import TestCase
from unittest.mock import MagicMock, call, patch

import dbus

from wb.nm_helper.network_manager import DbusObject, NMActiveConnection, NMIP4Config


class DbusObjectTests(TestCase):
    def test_get_object_follows_name_owner_changes(self):
        # A proxy bound to a well-known name (e.g. org.freedesktop.NetworkManager) must track
        # its current owner: without follow_name_owner_changes it stays bound to whoever owned
        # the name when the proxy was first created, so a NetworkManager restart (as happens on
        # a package upgrade) leaves every later call hitting a dead, now-unowned unique name.
        bus = MagicMock()
        obj = DbusObject("/some/path", bus, "some.interface", "some.dbus.name")

        obj.get_object()

        self.assertEqual(
            [call("some.dbus.name", "/some/path", follow_name_owner_changes=True)],
            bus.get_object.mock_calls,
        )

    def test_get_object_is_cached(self):
        bus = MagicMock()
        obj = DbusObject("/some/path", bus, "some.interface", "some.dbus.name")

        first = obj.get_object()
        second = obj.get_object()

        self.assertIs(first, second)
        bus.get_object.assert_called_once()


class NMIP4ConfigTests(TestCase):
    def test_get_dns_servers_from_nameserver_data(self):
        ip4_config = NMIP4Config("/ip4", MagicMock())
        nameserver_data = [{"address": "217.76.5.14"}, {"address": "217.76.0.54"}]
        with patch.object(ip4_config, "get_property", return_value=nameserver_data) as get_property:
            self.assertEqual(["217.76.5.14", "217.76.0.54"], ip4_config.get_dns_servers())
        get_property.assert_called_once_with("NameserverData")

    def test_get_dns_servers_empty_when_config_is_gone(self):
        ip4_config = NMIP4Config("/ip4", MagicMock())
        with patch.object(
            ip4_config, "get_property", side_effect=dbus.exceptions.DBusException("object is gone")
        ):
            self.assertEqual([], ip4_config.get_dns_servers())


class NMActiveConnectionDnsTests(TestCase):
    @staticmethod
    def make_active_connection(static_dns, dhcp_dns, applied_dns):
        active_cn = NMActiveConnection("/active", MagicMock())
        active_cn.get_connection = MagicMock()
        active_cn.get_connection.return_value.get_dns_servers.return_value = static_dns
        device = MagicMock()
        if dhcp_dns is None:
            device.get_dhcp4_config.return_value = None
        else:
            device.get_dhcp4_config.return_value.get_dns_servers.return_value = dhcp_dns
        active_cn.get_devices = MagicMock(return_value=[device])
        if applied_dns is None:
            active_cn.get_ip4_config = MagicMock(return_value=None)
        else:
            active_cn.get_ip4_config = MagicMock()
            active_cn.get_ip4_config.return_value.get_dns_servers.return_value = applied_dns
        return active_cn

    def test_ppp_connection_gets_dns_servers_from_ip4_config(self):
        # GSM: no static DNS, no DHCP, the servers come from PPP and live only in Ip4Config
        active_cn = self.make_active_connection([], None, ["217.76.5.14", "217.76.0.54"])
        self.assertEqual(["217.76.5.14", "217.76.0.54"], active_cn.get_dns_servers())

    def test_dns_servers_are_not_duplicated(self):
        # Ip4Config repeats the static and DHCP servers it applied
        active_cn = self.make_active_connection(["8.8.8.8"], ["192.168.1.1"], ["8.8.8.8", "192.168.1.1"])
        self.assertEqual(["8.8.8.8", "192.168.1.1"], active_cn.get_dns_servers())

    def test_no_ip4_config(self):
        active_cn = self.make_active_connection(["8.8.8.8"], ["192.168.1.1"], None)
        self.assertEqual(["8.8.8.8", "192.168.1.1"], active_cn.get_dns_servers())

    def test_get_ip4_config_none_for_root_path(self):
        active_cn = NMActiveConnection("/active", MagicMock())
        with patch.object(active_cn, "get_property", return_value="/"):
            self.assertIsNone(active_cn.get_ip4_config())

    def test_get_ip4_config(self):
        active_cn = NMActiveConnection("/active", MagicMock())
        with patch.object(
            active_cn, "get_property", return_value="/org/freedesktop/NetworkManager/IP4Config/5"
        ):
            ip4_config = active_cn.get_ip4_config()
        self.assertIsInstance(ip4_config, NMIP4Config)
        self.assertEqual("/org/freedesktop/NetworkManager/IP4Config/5", ip4_config.get_path())
