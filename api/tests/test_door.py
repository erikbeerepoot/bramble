"""Tests for the duck door API: protocol helpers, endpoints and reconciliation."""
import struct
import sys
import time
import types

import pytest

from door import decode_door_event, encode_door_settings
from event_types import EventCode

DEVICE_ID = 0x1122334455667788
ADDRESS = 7


def _door_event_hex(state=2, fault=0, travel_ms=12345, peak_ma=900, supply_mv=12100,
                    polarity=1, direction=0) -> str:
    return struct.pack('<BBIHHBB', state, fault, travel_ms, peak_ma, supply_mv,
                       polarity, direction).hex().upper()


class TestProtocolHelpers:
    def test_decode_door_event(self):
        status = decode_door_event(_door_event_hex())
        assert status == {
            'state': 'closed',
            'fault_reason': 'none',
            'travel_ms': 12345,
            'peak_current_ma': 900,
            'supply_mv': 12100,
            'limit_polarity': 'normally_closed',
            'open_direction': 'forward',
        }

    def test_decode_rejects_short_or_bad_hex(self):
        assert decode_door_event('0102') is None
        assert decode_door_event('zz') is None
        assert decode_door_event('') is None

    def test_encode_settings(self):
        pairs = encode_door_settings({
            'limit_polarity': 'normally_closed',
            'open_direction': 'forward',
            'travel_timeout_s': 45,
        })
        assert pairs == [(0x01, 1), (0x02, 0), (0x03, 45)]

    @pytest.mark.parametrize('settings', [
        {'bogus': 1},
        {'limit_polarity': 'sideways'},
        {'travel_timeout_s': 0},
        {'stall_current_ma': 99999},
        {'stall_time_ms': '300'},
        {'inrush_blanking_ms': True},
    ])
    def test_encode_rejects_invalid(self, settings):
        with pytest.raises(ValueError):
            encode_door_settings(settings)


@pytest.fixture
def door_client(app_client, temp_db, monkeypatch):
    """App client with a registered door node and a recording hub queue."""
    with temp_db._get_connection() as conn:
        now = int(time.time())
        conn.execute("""
            INSERT INTO nodes (device_id, address, node_type, first_seen_at, last_seen_at,
                               total_readings)
            VALUES (?, ?, 'DUCK_DOOR', ?, ?, 0)
        """, (DEVICE_ID, ADDRESS, now, now))

    sent = []

    class FakeResult:
        id = 'task-1'

    def fake_queue(node_address, actuator_type, command, param=0, duration_seconds=0):
        sent.append((node_address, actuator_type, command, param, duration_seconds))
        return FakeResult()

    # The endpoints import command_queue at call time; a stand-in module keeps
    # huey (and its sqlite store) out of the test
    fake_command_queue = types.ModuleType('command_queue')
    fake_command_queue.queue_send_actuator = fake_queue
    fake_command_queue.COMMAND_TTL_DEFAULTS = {'door': 600}
    monkeypatch.setitem(sys.modules, 'command_queue', fake_command_queue)
    app_client.sent = sent
    return app_client


class TestDoorEndpoints:
    def test_open_queues_actuator_and_audit_row(self, door_client, temp_db):
        resp = door_client.post(f'/api/nodes/{ADDRESS}/door', json={'action': 'open'})
        assert resp.status_code == 202
        assert door_client.sent == [(ADDRESS, 5, 1, 0, 0)]
        assert temp_db.find_pending_command(DEVICE_ID, 'door',
                                            param_filter={'action': 'open'})

    def test_invalid_action(self, door_client):
        resp = door_client.post(f'/api/nodes/{ADDRESS}/door', json={'action': 'calibrate'})
        assert resp.status_code == 400
        assert door_client.sent == []

    def test_config_queues_one_command_per_setting(self, door_client):
        resp = door_client.post(f'/api/nodes/{ADDRESS}/door/config', json={
            'limit_polarity': 'normally_open', 'stall_current_ma': 1200,
        })
        assert resp.status_code == 202
        assert door_client.sent == [(ADDRESS, 5, 6, 0x01, 0), (ADDRESS, 5, 6, 0x04, 1200)]

    def test_config_rejects_invalid(self, door_client):
        resp = door_client.post(f'/api/nodes/{ADDRESS}/door/config',
                                json={'travel_timeout_s': -1})
        assert resp.status_code == 400
        assert door_client.sent == []

    def test_status_404_before_any_event(self, door_client):
        assert door_client.get(f'/api/nodes/{ADDRESS}/door').status_code == 404

    def test_status_returns_latest_door_event(self, door_client, temp_db):
        now_ms = int(time.time()) * 1000
        temp_db.insert_event(DEVICE_ID, now_ms - 5000, int(EventCode.EVENT_DOOR_OPENING),
                             _door_event_hex(state=3))
        temp_db.insert_event(DEVICE_ID, now_ms, int(EventCode.EVENT_DOOR_FAULT),
                             _door_event_hex(state=6, fault=1, peak_ma=1500))
        # A newer non-door event must not hide the door status
        temp_db.insert_event(DEVICE_ID, now_ms + 1000, int(EventCode.EVENT_CURTAIN_STOPPED), '')

        resp = door_client.get(f'/api/nodes/{ADDRESS}/door')
        assert resp.status_code == 200
        body = resp.get_json()
        assert body['state'] == 'fault'
        assert body['fault_reason'] == 'stall'
        assert body['peak_current_ma'] == 1500
        assert body['event_code'] == int(EventCode.EVENT_DOOR_FAULT)

    def test_status_ignores_retired_node_on_same_address(self, door_client, temp_db):
        """A stale node holding the same address must not shadow the live one.

        Addresses are reassigned whenever the hub registry is rebuilt, so the
        nodes table accumulates retired rows pointing at an address someone
        else now owns. The lookup has to pick the most recently seen row.
        """
        retired_id = 0x99887766554433
        with temp_db._get_connection() as conn:
            old = int(time.time()) - 86400 * 90
            conn.execute("""
                INSERT INTO nodes (device_id, address, node_type, first_seen_at,
                                   last_seen_at, total_readings)
                VALUES (?, ?, 'SENSOR', ?, ?, 0)
            """, (retired_id, ADDRESS, old, old))

        now_ms = int(time.time()) * 1000
        temp_db.insert_event(DEVICE_ID, now_ms, int(EventCode.EVENT_DOOR_CLOSED),
                             _door_event_hex(state=2, travel_ms=9681, peak_ma=245))

        resp = door_client.get(f'/api/nodes/{ADDRESS}/door')
        assert resp.status_code == 200
        body = resp.get_json()
        assert body['state'] == 'closed'
        assert body['travel_ms'] == 9681


class TestDoorHistoryEndpoint:
    def test_history_empty_before_any_event(self, door_client):
        resp = door_client.get(f'/api/nodes/{ADDRESS}/door/history')
        assert resp.status_code == 200
        assert resp.get_json()['samples'] == []

    def test_history_returns_samples_oldest_first(self, door_client, temp_db):
        now_ms = int(time.time()) * 1000
        temp_db.insert_event(DEVICE_ID, now_ms - 600_000,
                             int(EventCode.EVENT_DOOR_TELEMETRY),
                             _door_event_hex(supply_mv=12400))
        temp_db.insert_event(DEVICE_ID, now_ms - 300_000,
                             int(EventCode.EVENT_DOOR_CLOSED),
                             _door_event_hex(state=2, peak_ma=1100, supply_mv=11800))
        temp_db.insert_event(DEVICE_ID, now_ms,
                             int(EventCode.EVENT_DOOR_TELEMETRY),
                             _door_event_hex(supply_mv=12350))

        body = door_client.get(f'/api/nodes/{ADDRESS}/door/history').get_json()
        assert [s['supply_mv'] for s in body['samples']] == [12400, 11800, 12350]
        # Only the completed move carries a real motor current
        assert [s['is_move'] for s in body['samples']] == [False, True, False]
        assert body['count'] == 3

    def test_history_windows_by_hours(self, door_client, temp_db):
        now_ms = int(time.time()) * 1000
        temp_db.insert_event(DEVICE_ID, now_ms - 10 * 3600 * 1000,
                             int(EventCode.EVENT_DOOR_TELEMETRY),
                             _door_event_hex(supply_mv=12000))
        temp_db.insert_event(DEVICE_ID, now_ms, int(EventCode.EVENT_DOOR_TELEMETRY),
                             _door_event_hex(supply_mv=12300))

        body = door_client.get(f'/api/nodes/{ADDRESS}/door/history?hours=6').get_json()
        assert [s['supply_mv'] for s in body['samples']] == [12300]

    def test_history_tolerates_second_precision_rows(self, door_client, temp_db):
        """Rows written before the millisecond rollout are still in seconds."""
        now_s = int(time.time())
        temp_db.insert_event(DEVICE_ID, now_s, int(EventCode.EVENT_DOOR_CLOSED),
                             _door_event_hex(state=2, peak_ma=800))

        body = door_client.get(f'/api/nodes/{ADDRESS}/door/history').get_json()
        assert len(body['samples']) == 1
        assert body['samples'][0]['timestamp'] == now_s * 1000

    def test_history_rejects_bad_hours(self, door_client):
        assert door_client.get(f'/api/nodes/{ADDRESS}/door/history?hours=0').status_code == 400
        assert door_client.get(f'/api/nodes/{ADDRESS}/door/history?hours=400').status_code == 400

    def test_history_404_for_unknown_address(self, door_client):
        assert door_client.get('/api/nodes/99/door/history').status_code == 404


class TestAddressLookup:
    """Address -> device_id resolution behind the door status and command endpoints."""

    def _fake_hub(self, monkeypatch, nodes: list[str]):
        """Point get_serial() at a stub whose LIST_NODES returns these NODE lines."""
        import app as flask_app

        class FakeSerial:
            def send_command(self, command, timeout=None):
                assert command == 'LIST_NODES'
                return [f'NODE_LIST {len(nodes)}'] + nodes

        monkeypatch.setattr(flask_app, 'serial_interface', FakeSerial())

    def test_hub_registry_wins_over_stale_nodes_row(self, door_client, temp_db, monkeypatch):
        """The hub registry is the only authority on who owns an address now.

        nodes.last_seen_at only advances on sensor readings, so a door node
        looks stale there however recently it reported — ordering the table by
        it still picks the retired node and the status poll 404s forever.
        """
        retired_id = 0x99887766554433
        with temp_db._get_connection() as conn:
            conn.execute("""
                INSERT INTO nodes (device_id, address, node_type, first_seen_at,
                                   last_seen_at, total_readings)
                VALUES (?, ?, 'SENSOR', ?, ?, 0)
            """, (retired_id, ADDRESS, int(time.time()), int(time.time())))

        self._fake_hub(monkeypatch, [f'NODE {ADDRESS} {DEVICE_ID} DUCK_DOOR 1 4 196625 0'])

        now_ms = int(time.time()) * 1000
        temp_db.insert_event(DEVICE_ID, now_ms, int(EventCode.EVENT_DOOR_CLOSED),
                             _door_event_hex(state=2, travel_ms=9681))

        resp = door_client.get(f'/api/nodes/{ADDRESS}/door')
        assert resp.status_code == 200
        assert resp.get_json()['travel_ms'] == 9681

    def test_falls_back_to_database_when_hub_unreachable(self, door_client, temp_db,
                                                         monkeypatch):
        import app as flask_app

        class DeadSerial:
            def send_command(self, command, timeout=None):
                raise TimeoutError('hub did not answer')

        monkeypatch.setattr(flask_app, 'serial_interface', DeadSerial())

        now_ms = int(time.time()) * 1000
        temp_db.insert_event(DEVICE_ID, now_ms, int(EventCode.EVENT_DOOR_CLOSED),
                             _door_event_hex(state=2, travel_ms=7001))

        resp = door_client.get(f'/api/nodes/{ADDRESS}/door')
        assert resp.status_code == 200
        assert resp.get_json()['travel_ms'] == 7001


class TestReconciliation:
    def _serial(self, temp_db):
        from serial_interface import SerialInterface
        serial = SerialInterface.__new__(SerialInterface)
        serial.database = temp_db
        return serial

    def test_closed_event_confirms_close(self, temp_db):
        command_id = temp_db.insert_command(DEVICE_ID, 'door', {'action': 'close'}, 600)
        self._serial(temp_db)._reconcile_door_event(
            DEVICE_ID, int(EventCode.EVENT_DOOR_CLOSED), int(time.time()))
        assert temp_db.find_pending_command(DEVICE_ID, 'door') is None
        assert command_id is not None

    def test_fault_fails_pending_command(self, temp_db):
        temp_db.insert_command(DEVICE_ID, 'door', {'action': 'open'}, 600)
        self._serial(temp_db)._reconcile_door_event(
            DEVICE_ID, int(EventCode.EVENT_DOOR_FAULT), int(time.time()))
        assert temp_db.find_pending_command(DEVICE_ID, 'door') is None

    def test_unrelated_action_left_pending(self, temp_db):
        temp_db.insert_command(DEVICE_ID, 'door', {'action': 'open'}, 600)
        self._serial(temp_db)._reconcile_door_event(
            DEVICE_ID, int(EventCode.EVENT_DOOR_STOPPED), int(time.time()))
        assert temp_db.find_pending_command(DEVICE_ID, 'door') is not None
