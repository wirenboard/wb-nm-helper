import unittest
from unittest.mock import MagicMock

from wb.nm_helper import wbmqtt

ON_TOPIC = "/devices/system__networks__uuid/controls/UpDown/on"


class DeviceRemoveTest(unittest.TestCase):
    def setUp(self):
        self.mqtt_client = MagicMock()
        self.device = wbmqtt.Device(self.mqtt_client, "system__networks__uuid", "Net", "wb-nm-helper")
        self.device.create_control("UpDown", wbmqtt.ControlMeta(), "")
        self.device.create_control("Name", wbmqtt.ControlMeta(), "")

    def test_removed_device_drops_command_callbacks(self):
        self.device.add_control_message_callback("UpDown", MagicMock())

        self.device.remove_device()

        self.mqtt_client.unsubscribe.assert_called_once_with(ON_TOPIC)
        self.mqtt_client.message_callback_remove.assert_called_once_with(ON_TOPIC)

    def test_control_without_callback_is_removed_without_unsubscribing(self):
        self.device.remove_control("Name")

        self.mqtt_client.unsubscribe.assert_not_called()
        self.mqtt_client.message_callback_remove.assert_not_called()

    def test_callback_is_removed_once(self):
        """republish() adds the callback again: removing the control must still unsubscribe once."""
        self.device.add_control_message_callback("UpDown", MagicMock())
        self.device.add_control_message_callback("UpDown", MagicMock())

        self.device.remove_control("UpDown")
        self.device.remove_control("UpDown")

        self.mqtt_client.unsubscribe.assert_called_once_with(ON_TOPIC)
        self.mqtt_client.message_callback_remove.assert_called_once_with(ON_TOPIC)
