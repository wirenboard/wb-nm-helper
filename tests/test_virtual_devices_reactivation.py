# pylint: disable=protected-access
"""
Reactivation of a connection in place (ActivateConnection for an already active connection, e.g.
nmcli connection up): for a while NetworkManager has two active connections of it, the old one going
down and the new one coming up. The virtual device must follow the new one and never show the
connection as down.
"""

import copy
import unittest
from unittest.mock import MagicMock, patch

from wb.nm_helper import virtual_devices
from wb.nm_helper.virtual_devices import ConnectionState, MqttConnectionState

CONNECTION = "/settings/1"


class FakeActiveConnection:
    def __init__(self, state=ConnectionState.ACTIVATING, connection_path=CONNECTION):
        self.connection_path = connection_path
        self.state = MqttConnectionState(active=True, connection_state=state)

    def run(self):
        pass

    def update(self, properties):
        if "State" in properties:
            self.state.connection_state = ConnectionState(properties["State"])

    def update_connectivity(self, connectivity):
        self.state.connectivity = connectivity

    def stop(self):
        self.state = MqttConnectionState()


class ReactivationTest(unittest.TestCase):
    def setUp(self):
        self.mediator = virtual_devices.ConnectionsMediator.__new__(virtual_devices.ConnectionsMediator)
        self.mediator._bus = MagicMock()
        self.mediator._connectivity_updater = MagicMock()
        self.mediator._active_connections = {}
        self.shown = []  # states the virtual device got, copied: the objects change later
        common = MagicMock()
        common.update.side_effect = lambda state: self.shown.append(copy.deepcopy(state))
        self.mediator._common_connections = {CONNECTION: common}

    def list_update(self, paths, new=None):
        with patch.object(virtual_devices, "ActiveConnection", return_value=new):
            self.mediator._active_connections_list_update(paths)

    def properties_update(self, path, state):
        self.mediator._active_connection_properties_updated(path, {"State": state.value})

    def shown_states(self):
        return [(state.active, state.connection_state) for state in self.shown]

    def activate_old(self):
        self.list_update(["/active/1"], FakeActiveConnection())
        self.properties_update("/active/1", ConnectionState.ACTIVATED)
        self.shown.clear()

    def test_reactivation_never_shows_the_connection_down(self):
        """The order seen on a WB7: the old one goes down after the new one is already up."""
        self.activate_old()

        self.properties_update("/active/1", ConnectionState.DEACTIVATING)
        self.list_update(["/active/1", "/active/2"], FakeActiveConnection())
        self.properties_update("/active/2", ConnectionState.ACTIVATED)
        self.properties_update("/active/1", ConnectionState.DEACTIVATING)  # late signal of the old one
        self.properties_update("/active/1", ConnectionState.DEACTIVATED)
        self.list_update(["/active/2"])

        self.assertEqual(
            [
                (True, ConnectionState.DEACTIVATING),  # nothing else is there yet: that is the truth
                (True, ConnectionState.ACTIVATING),
                (True, ConnectionState.ACTIVATED),
                (True, ConnectionState.ACTIVATED),
                (True, ConnectionState.ACTIVATED),
                (True, ConnectionState.ACTIVATED),
            ],
            self.shown_states(),
        )

    def test_new_one_coming_up_while_the_old_one_is_still_active(self):
        self.activate_old()

        self.list_update(["/active/1", "/active/2"], FakeActiveConnection())

        self.assertEqual([(True, ConnectionState.ACTIVATING)], self.shown_states())

    def test_connectivity_of_the_old_one_does_not_override_the_new_one(self):
        self.activate_old()
        self.list_update(["/active/1", "/active/2"], FakeActiveConnection(ConnectionState.ACTIVATED))
        self.mediator._active_connections["/active/2"].state.connectivity = True
        self.properties_update("/active/1", ConnectionState.DEACTIVATING)
        self.shown.clear()

        self.mediator._active_connection_connectivity_updated("/active/1", False)

        self.assertTrue(self.shown[-1].connectivity)

    def test_deactivation_is_shown(self):
        self.activate_old()

        self.properties_update("/active/1", ConnectionState.DEACTIVATING)
        self.properties_update("/active/1", ConnectionState.DEACTIVATED)
        self.list_update([])

        self.assertEqual(
            [
                (True, ConnectionState.DEACTIVATING),
                (True, ConnectionState.DEACTIVATED),
                (False, ConnectionState.DEACTIVATED),
            ],
            self.shown_states(),
        )

    def test_failed_reactivation_is_shown(self):
        """The new one fails and is gone, the old one is gone too: the connection is down."""
        self.activate_old()
        self.list_update(["/active/1", "/active/2"], FakeActiveConnection())

        self.properties_update("/active/2", ConnectionState.DEACTIVATED)
        self.list_update([])

        self.assertEqual((False, ConnectionState.DEACTIVATED), self.shown_states()[-1])

    def test_other_connections_are_not_affected(self):
        self.mediator._common_connections["/settings/2"] = MagicMock()
        self.activate_old()

        self.list_update(["/active/1", "/active/3"], FakeActiveConnection(connection_path="/settings/2"))

        self.assertEqual([], self.shown)
        state = self.mediator._common_connections["/settings/2"].update.call_args.args[0]
        self.assertEqual(ConnectionState.ACTIVATING, state.connection_state)
