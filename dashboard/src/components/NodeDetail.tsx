import { useState, useEffect, useCallback, useRef, useMemo } from 'react';
import type {
  Node,
  NodeEvent,
  NodeCommand,
  NodeStatistics,
  SensorReading,
  TimeRange,
  NodeMetadata,
  CustomTimeRange,
  Zone,
  DoorAction,
} from '../types';
import {
  TIME_RANGES,
  parseErrorFlags,
  formatUptime,
  getSignalQuality,
  getBatteryStatus,
  getHealthStatus,
  EventType,
} from '../types';
import {
  getNodeSensorData,
  getNodeStatistics,
  deleteNode,
  rebootNode,
  setWakeInterval,
  getNodeEvents,
  getNodeCommands,
  stopValve,
} from '../api/client';
import { NodeType } from '../types';
import CurtainControl from './CurtainControl';
import type { CurtainAction } from './CurtainControl';
import DoorControl from './DoorControl';
import IrrigationControl from './IrrigationControl';
import NodeNameEditor from './NodeNameEditor';
import SensorChart from './SensorChart';
import ErrorEventsTable from './ErrorEventsTable';
import TimeRangeSelector from './TimeRangeSelector';
import BatteryGauge from './BatteryGauge';
import SignalStrength from './SignalStrength';
import HealthStatus from './HealthStatus';
import BacklogStatus from './BacklogStatus';
import { RecentEvents } from './RecentEvents';
import type { PendingEvent } from './RecentEvents';
import { ActiveWateringCard } from './ActiveWateringCard';
import { pairValveEvents, classifyValveRuns, sortedActiveRuns, useNow } from '../utils/valveRuns';
import { REFRESH_INTERVAL_MS } from '../config';
import { EventCode } from '../types';

const ACTION_TO_EVENT_CODE: Record<CurtainAction, number> = {
  open: EventCode.EVENT_CURTAIN_OPENING,
  close: EventCode.EVENT_CURTAIN_CLOSING,
  stop: EventCode.EVENT_CURTAIN_STOPPED,
};

// The door reports OPENING/CLOSING when it starts moving, so those are what a
// queued open/close waits for.
const DOOR_ACTION_TO_EVENT_CODE: Record<DoorAction, number> = {
  open: EventCode.EVENT_DOOR_OPENING,
  close: EventCode.EVENT_DOOR_CLOSING,
  stop: EventCode.EVENT_DOOR_STOPPED,
};

const DOOR_PENDING_LABELS: Record<DoorAction, string> = {
  open: 'Door Open',
  close: 'Door Close',
  stop: 'Door Stop',
};

interface NodeDetailProps {
  node: Node;
  zones: Zone[];
  onBack: () => void;
  onUpdate: (node: Node) => void;
  onDelete: (deviceId: string) => void;
  onZoneCreated: (zone: Zone) => void;
}

function NodeDetail({ node, zones, onBack, onUpdate, onDelete, onZoneCreated }: NodeDetailProps) {
  const [readings, setReadings] = useState<SensorReading[]>([]);
  const [statistics, setStatistics] = useState<NodeStatistics | null>(null);
  const [timeRange, setTimeRange] = useState<TimeRange>('24h');
  const [customRange, setCustomRange] = useState<CustomTimeRange>(() => {
    const now = Math.floor(Date.now() / 1000);
    return {
      startTime: now - 86400,
      endTime: now,
    };
  });
  const [loadingSensorData, setLoadingSensorData] = useState(true);
  const [loadingStatistics, setLoadingStatistics] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [timeBounds, setTimeBounds] = useState<{ start: number; end: number } | null>(null);
  const [showDeleteConfirm, setShowDeleteConfirm] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const [advancedExpanded, setAdvancedExpanded] = useState(false);
  const [showRebootConfirm, setShowRebootConfirm] = useState(false);
  const [rebooting, setRebooting] = useState(false);
  const [wakeIntervalMinutes, setWakeIntervalMinutes] = useState('1');
  const [settingWakeInterval, setSettingWakeInterval] = useState(false);
  const [wakeIntervalStatus, setWakeIntervalStatus] = useState<string | null>(null);
  const [events, setEvents] = useState<NodeEvent[]>([]);
  const [loadingEvents, setLoadingEvents] = useState(true);
  const [commands, setCommands] = useState<NodeCommand[]>([]);
  const [pendingEvent, setPendingEvent] = useState<PendingEvent | null>(null);
  const pendingTimeoutRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const abortControllerRef = useRef<AbortController | null>(null);

  // Door nodes take an optional CHT832X on their I2C header (duck house
  // temperature), so they report readings like a sensor node when one is fitted.
  const hasSensorData =
    node.type === NodeType.SENSOR ||
    node.type === NodeType.GREENHOUSE ||
    node.type === NodeType.DUCK_DOOR;

  const fetchData = useCallback(async () => {
    if (!hasSensorData) {
      setLoadingSensorData(false);
      setLoadingStatistics(false);
      return;
    }

    // Abort any in-flight request before starting a new one
    if (abortControllerRef.current) {
      abortControllerRef.current.abort();
    }
    const controller = new AbortController();
    abortControllerRef.current = controller;
    const { signal } = controller;

    setLoadingSensorData(true);
    setLoadingStatistics(true);
    setError(null);

    let startTime: number | undefined;
    let endTime: number | undefined;

    const now = Math.floor(Date.now() / 1000);
    if (timeRange === 'custom') {
      startTime = customRange.startTime;
      endTime = customRange.endTime;
    } else {
      const rangeConfig = TIME_RANGES[timeRange];
      startTime = now - rangeConfig.seconds;
      endTime = now;
    }

    setTimeBounds({ start: startTime!, end: endTime! });

    // Fire both requests in parallel but update UI as each resolves
    const sensorDataPromise = getNodeSensorData(node.device_id, {
      startTime,
      endTime,
      downsample: 500,
      signal,
    }).then((sensorData) => {
      setReadings(sensorData.readings);
      setLoadingSensorData(false);
    });

    const statisticsPromise = getNodeStatistics(node.device_id, {
      startTime,
      endTime,
      signal,
    }).then((stats) => {
      setStatistics(stats);
      setLoadingStatistics(false);
    });

    // Wait for both to settle so we can surface any errors
    const results = await Promise.allSettled([sensorDataPromise, statisticsPromise]);
    if (signal.aborted) return; // Superseded by a newer request

    const failures = results.filter((r): r is PromiseRejectedResult => r.status === 'rejected');
    if (failures.length > 0) {
      const reason = failures[0].reason;
      if (reason instanceof DOMException && reason.name === 'AbortError') return;
      setError(reason instanceof Error ? reason.message : 'Failed to fetch data');
    }
  }, [node.device_id, timeRange, customRange, hasSensorData]);

  useEffect(() => {
    fetchData();
    return () => {
      abortControllerRef.current?.abort();
    };
  }, [fetchData]);

  // Recent Activity shows the last two weeks by default, extended a window at a
  // time via "Load older". WAKE/SLEEP are the duty-cycle heartbeats (a pair every
  // ~225s) — excluded server-side so they don't eat the fetch limit and hide the
  // meaningful valve/schedule activity we actually care about. Door telemetry
  // (a power sample every 5 minutes) is hidden for the same reason — it is read
  // back by the door's own charts, not by this feed.
  const ACTIVITY_WINDOW_SECONDS = 14 * 24 * 3600; // 2 weeks
  const HIDDEN_EVENT_CODES = [
    EventType.WAKE,
    EventType.SLEEP_ENTER,
    EventCode.EVENT_DOOR_TELEMETRY,
  ];
  const [hasMoreEvents, setHasMoreEvents] = useState(true);
  const [loadingMoreEvents, setLoadingMoreEvents] = useState(false);

  // node_events.timestamp is unix seconds today (the ms-precision rollout is
  // mid-flight, so tolerate either); RecentEvents renders timestamps as ms.
  const toEventMs = (ts: number): number => (ts < 1e12 ? ts * 1000 : ts);
  const normalizeEvents = (evs: NodeEvent[]): NodeEvent[] =>
    evs.map((e) => ({ ...e, timestamp: toEventMs(e.timestamp) }));

  const eventKey = (e: NodeEvent) => `${e.timestamp}-${e.event_code}-${e.data_hex ?? ''}`;

  const mergeEvents = (fresh: NodeEvent[], prev: NodeEvent[]): NodeEvent[] => {
    const seen = new Set<string>();
    const merged: NodeEvent[] = [];
    for (const e of fresh) {
      const k = eventKey(e);
      if (!seen.has(k)) {
        seen.add(k);
        merged.push(e);
      }
    }
    for (const e of prev) {
      const k = eventKey(e);
      if (!seen.has(k)) {
        seen.add(k);
        merged.push(e);
      }
    }
    merged.sort((a, b) => b.timestamp - a.timestamp);
    return merged;
  };

  // Refresh: fetch the latest window and merge with any older loaded events.
  const fetchEvents = useCallback(async () => {
    try {
      const nowSeconds = Math.floor(Date.now() / 1000);
      const response = await getNodeEvents(node.device_id, {
        startTime: nowSeconds - ACTIVITY_WINDOW_SECONDS,
        limit: 1000,
        excludeCodes: HIDDEN_EVENT_CODES,
      });
      setEvents((prev) => mergeEvents(normalizeEvents(response.events), prev));
    } catch {
      // Silently fail — events are informational
    } finally {
      setLoadingEvents(false);
    }
  }, [node.device_id]);

  // Refresh the command audit log alongside events. Server response replaces
  // local state outright — the row count is bounded by limit and the lifecycle
  // status (pending/confirmed/...) may update in place server-side.
  const fetchCommands = useCallback(async () => {
    try {
      const sinceSeconds = Math.floor(Date.now() / 1000) - ACTIVITY_WINDOW_SECONDS;
      const response = await getNodeCommands(node.device_id, {
        since: sinceSeconds,
        limit: 200,
      });
      setCommands(response.commands);
    } catch {
      // Silently fail — commands log is informational
    }
  }, [node.device_id]);

  // Load older: extend backward by one window from the oldest loaded event.
  const loadOlderEvents = useCallback(async () => {
    if (loadingMoreEvents || !hasMoreEvents || events.length === 0) return;
    setLoadingMoreEvents(true);
    try {
      // Loaded events are normalized to ms; the query window is in seconds.
      const oldestSeconds = Math.floor(events[events.length - 1].timestamp / 1000);
      const response = await getNodeEvents(node.device_id, {
        startTime: oldestSeconds - ACTIVITY_WINDOW_SECONDS,
        endTime: oldestSeconds - 1,
        limit: 1000,
        excludeCodes: HIDDEN_EVENT_CODES,
      });
      if (response.events.length === 0) {
        setHasMoreEvents(false);
      } else {
        setEvents((prev) => mergeEvents(normalizeEvents(response.events), prev));
      }
    } catch {
      // Silently fail — events are informational
    } finally {
      setLoadingMoreEvents(false);
    }
  }, [node.device_id, events, hasMoreEvents, loadingMoreEvents]);

  useEffect(() => {
    fetchEvents();
    fetchCommands();
    const interval = setInterval(() => {
      fetchEvents();
      fetchCommands();
    }, REFRESH_INTERVAL_MS);
    return () => clearInterval(interval);
  }, [fetchEvents, fetchCommands]);

  // Match incoming events against the pending event
  useEffect(() => {
    if (!pendingEvent || pendingEvent.status !== 'pending') return;
    const match = events.find(
      (e) =>
        e.event_code === pendingEvent.expectedEventCode &&
        e.timestamp >= pendingEvent.createdAt - 5000
    );
    if (match) {
      setPendingEvent((prev) => (prev ? { ...prev, status: 'confirmed' } : null));
      setTimeout(() => setPendingEvent(null), 3000);
    }
  }, [events, pendingEvent]);

  const handleCommandQueued = useCallback(
    (action: CurtainAction) => {
      // Clear any previous safety timeout
      if (pendingTimeoutRef.current) clearTimeout(pendingTimeoutRef.current);

      setPendingEvent({
        action,
        expectedEventCode: ACTION_TO_EVENT_CODE[action],
        createdAt: Date.now(),
        status: 'pending',
      });
      fetchEvents();
      fetchCommands();

      // Safety timeout — clear after 60s if never confirmed
      pendingTimeoutRef.current = setTimeout(() => setPendingEvent(null), 60000);
    },
    [fetchEvents, fetchCommands]
  );

  const handleDoorCommandQueued = useCallback(
    (action: DoorAction) => {
      if (pendingTimeoutRef.current) clearTimeout(pendingTimeoutRef.current);

      setPendingEvent({
        action,
        expectedEventCode: DOOR_ACTION_TO_EVENT_CODE[action],
        createdAt: Date.now(),
        status: 'pending',
        label: DOOR_PENDING_LABELS[action],
      });
      fetchEvents();
      fetchCommands();

      pendingTimeoutRef.current = setTimeout(() => setPendingEvent(null), 60000);
    },
    [fetchEvents, fetchCommands]
  );

  const handleMetadataUpdate = (metadata: NodeMetadata) => {
    onUpdate({
      ...node,
      metadata,
    });
  };

  const handleDelete = async () => {
    setDeleting(true);
    try {
      await deleteNode(node.device_id);
      onDelete(node.device_id);
      onBack();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to delete node');
      setShowDeleteConfirm(false);
    } finally {
      setDeleting(false);
    }
  };

  const handleReboot = async () => {
    setRebooting(true);
    try {
      await rebootNode(node.address);
      setShowRebootConfirm(false);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to queue reboot');
    } finally {
      setRebooting(false);
    }
  };

  const handleSetWakeInterval = async () => {
    const minutes = parseFloat(wakeIntervalMinutes);
    if (isNaN(minutes) || minutes < 1 || minutes > 60) {
      setWakeIntervalStatus('Invalid: enter 1-60 minutes');
      return;
    }
    setSettingWakeInterval(true);
    setWakeIntervalStatus(null);
    try {
      await setWakeInterval(node.device_id, Math.round(minutes * 60));
      setWakeIntervalStatus('Queued successfully');
    } catch (err) {
      setWakeIntervalStatus(err instanceof Error ? err.message : 'Failed to set wake interval');
    } finally {
      setSettingWakeInterval(false);
    }
  };

  const displayName =
    node.metadata?.name || `Node ${BigInt(node.device_id).toString(16).toUpperCase()}`;
  const currentZone = zones.find((z) => z.id === node.metadata?.zone_id);
  const healthStatus = useMemo(
    () => getHealthStatus(node.status?.error_flags ?? null),
    [node.status?.error_flags]
  );
  const isHealthy = healthStatus === 'healthy';
  const [statusExpanded, setStatusExpanded] = useState(!isHealthy);

  // Valve runs currently in progress, derived from the event log. Shared by the
  // status card and the per-valve LIVE badge so both agree on what's open.
  const valvePairing = useMemo(() => pairValveEvents(events), [events]);
  // Only run the 1 Hz clock while a valve could still be open.
  const now = useNow(1000, valvePairing.unpairedOpenByValve.size > 0);
  const activeRuns = useMemo(
    () => sortedActiveRuns(classifyValveRuns(valvePairing, commands, now)),
    [valvePairing, commands, now]
  );
  const runningValves = useMemo(() => new Set(activeRuns.map((run) => run.valveId)), [activeRuns]);

  const handleStopValve = async (valve: number) => {
    await stopValve(node.device_id, valve);
    // Give the node a moment to report the close before refreshing.
    setTimeout(() => {
      fetchEvents();
      fetchCommands();
    }, 3000);
  };

  return (
    <div>
      <button
        onClick={onBack}
        className="flex items-center space-x-2 text-gray-600 hover:text-gray-900 mb-4"
      >
        <svg className="w-5 h-5" fill="none" stroke="currentColor" viewBox="0 0 24 24">
          <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M15 19l-7-7 7-7" />
        </svg>
        <span>Back to nodes</span>
      </button>

      <div className="flex items-start justify-between gap-4 mb-6">
        <div className="min-w-0">
          <h2 className="text-xl sm:text-2xl font-bold text-gray-900 truncate">{displayName}</h2>
          {currentZone && (
            <span
              className="inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full text-xs font-medium mt-1 text-gray-700"
              style={{ backgroundColor: currentZone.color + '18' }}
            >
              <span
                className="w-2 h-2 rounded-full"
                style={{ backgroundColor: currentZone.color }}
              />
              {currentZone.name}
            </span>
          )}
          <div className="flex items-center space-x-3 mt-1">
            <span
              className={`inline-flex items-center px-2.5 py-0.5 rounded-full text-xs font-medium ${
                node.online ? 'bg-green-100 text-green-800' : 'bg-red-100 text-red-800'
              }`}
            >
              {node.online ? 'Online' : 'Offline'}
            </span>
            <span className="text-sm text-gray-500">{node.type}</span>
          </div>
        </div>
        <button onClick={fetchData} className="btn btn-secondary shrink-0">
          Refresh
        </button>
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
        <div className="lg:col-span-1 flex flex-col gap-4">
          {/* 1. Statistics (sensor nodes only) */}
          {hasSensorData &&
            (loadingStatistics ? (
              <div className="card animate-pulse">
                <div className="h-5 w-24 bg-gray-200 rounded mb-4" />
                <div className="space-y-3">
                  <div>
                    <div className="h-3 w-24 bg-gray-200 rounded mb-1" />
                    <div className="h-6 w-16 bg-gray-200 rounded" />
                  </div>
                  <div className="border-t pt-3">
                    <div className="h-3 w-20 bg-gray-200 rounded mb-2" />
                    <div className="grid grid-cols-3 gap-2">
                      <div>
                        <div className="h-3 w-8 bg-gray-200 rounded mb-1" />
                        <div className="h-4 w-12 bg-gray-200 rounded" />
                      </div>
                      <div>
                        <div className="h-3 w-8 bg-gray-200 rounded mb-1" />
                        <div className="h-4 w-12 bg-gray-200 rounded" />
                      </div>
                      <div>
                        <div className="h-3 w-8 bg-gray-200 rounded mb-1" />
                        <div className="h-4 w-12 bg-gray-200 rounded" />
                      </div>
                    </div>
                  </div>
                  <div className="border-t pt-3">
                    <div className="h-3 w-16 bg-gray-200 rounded mb-2" />
                    <div className="grid grid-cols-3 gap-2">
                      <div>
                        <div className="h-3 w-8 bg-gray-200 rounded mb-1" />
                        <div className="h-4 w-12 bg-gray-200 rounded" />
                      </div>
                      <div>
                        <div className="h-3 w-8 bg-gray-200 rounded mb-1" />
                        <div className="h-4 w-12 bg-gray-200 rounded" />
                      </div>
                      <div>
                        <div className="h-3 w-8 bg-gray-200 rounded mb-1" />
                        <div className="h-4 w-12 bg-gray-200 rounded" />
                      </div>
                    </div>
                  </div>
                </div>
              </div>
            ) : (
              statistics && (
                <div className="card">
                  <h3 className="text-lg font-medium text-gray-900 mb-4">Statistics</h3>
                  <dl className="space-y-3">
                    <div>
                      <dt className="text-sm text-gray-500">Total Readings</dt>
                      <dd className="text-xl font-semibold text-gray-900">
                        {statistics.total_readings.toLocaleString()}
                      </dd>
                    </div>
                    <div className="border-t pt-3">
                      <dt className="text-sm text-gray-500 mb-2">Temperature</dt>
                      <div className="grid grid-cols-3 gap-2 text-sm">
                        <div>
                          <div className="text-gray-400">Min</div>
                          <div className="font-medium">
                            {statistics.temperature.min_celsius?.toFixed(1) ?? '-'}C
                          </div>
                        </div>
                        <div>
                          <div className="text-gray-400">Avg</div>
                          <div className="font-medium">
                            {statistics.temperature.avg_celsius?.toFixed(1) ?? '-'}C
                          </div>
                        </div>
                        <div>
                          <div className="text-gray-400">Max</div>
                          <div className="font-medium">
                            {statistics.temperature.max_celsius?.toFixed(1) ?? '-'}C
                          </div>
                        </div>
                      </div>
                    </div>
                    <div className="border-t pt-3">
                      <dt className="text-sm text-gray-500 mb-2">Humidity</dt>
                      <div className="grid grid-cols-3 gap-2 text-sm">
                        <div>
                          <div className="text-gray-400">Min</div>
                          <div className="font-medium">
                            {statistics.humidity.min_percent?.toFixed(1) ?? '-'}%
                          </div>
                        </div>
                        <div>
                          <div className="text-gray-400">Avg</div>
                          <div className="font-medium">
                            {statistics.humidity.avg_percent?.toFixed(1) ?? '-'}%
                          </div>
                        </div>
                        <div>
                          <div className="text-gray-400">Max</div>
                          <div className="font-medium">
                            {statistics.humidity.max_percent?.toFixed(1) ?? '-'}%
                          </div>
                        </div>
                      </div>
                    </div>
                  </dl>
                </div>
              )
            ))}

          {/* Node Info */}
          <NodeNameEditor
            node={node}
            zones={zones}
            onUpdate={handleMetadataUpdate}
            onZoneCreated={onZoneCreated}
          />

          {/* Node Status Panel - collapsible */}
          {node.status && (
            <div className="card">
              <button
                onClick={() => setStatusExpanded(!statusExpanded)}
                className="w-full flex items-center justify-between"
              >
                <div className="flex items-center space-x-2">
                  <h3 className="text-lg font-medium text-gray-900">Node Status</h3>
                  <HealthStatus
                    errorFlags={node.status.error_flags}
                    size="sm"
                    showTooltip={false}
                  />
                </div>
                <svg
                  className={`w-5 h-5 text-gray-400 transition-transform ${statusExpanded ? 'rotate-180' : ''}`}
                  fill="none"
                  stroke="currentColor"
                  viewBox="0 0 24 24"
                >
                  <path
                    strokeLinecap="round"
                    strokeLinejoin="round"
                    strokeWidth={2}
                    d="M19 9l-7 7-7-7"
                  />
                </svg>
              </button>

              {statusExpanded && (
                <div className="space-y-4 mt-4">
                  {/* Battery */}
                  <div>
                    <dt className="text-sm text-gray-500 mb-1">Battery</dt>
                    <dd className="flex items-center space-x-2">
                      <BatteryGauge level={node.status.battery_level} size="md" />
                      <span className="text-sm text-gray-600">
                        {getBatteryStatus(node.status.battery_level).isExternal
                          ? 'External Power'
                          : node.status.battery_level !== null
                            ? `${node.status.battery_level}%`
                            : 'Unknown'}
                      </span>
                    </dd>
                  </div>

                  {/* Signal Strength */}
                  <div>
                    <dt className="text-sm text-gray-500 mb-1">Signal Strength</dt>
                    <dd className="flex items-center space-x-2">
                      <SignalStrength rssi={node.status.signal_strength} size="md" />
                      <span className="text-sm text-gray-600">
                        {getSignalQuality(node.status.signal_strength).label}
                      </span>
                    </dd>
                  </div>

                  {/* Uptime */}
                  <div>
                    <dt className="text-sm text-gray-500 mb-1">Uptime</dt>
                    <dd className="text-lg font-medium text-gray-900">
                      {formatUptime(node.status.uptime_seconds)}
                    </dd>
                  </div>

                  {/* Pending Records */}
                  {node.status.pending_records !== null &&
                    node.status.pending_records !== undefined && (
                      <div>
                        <dt className="text-sm text-gray-500 mb-1">Unsent Records</dt>
                        <dd className="flex items-center space-x-2">
                          <BacklogStatus pendingRecords={node.status.pending_records} size="md" />
                        </dd>
                      </div>
                    )}

                  {/* Active Issues */}
                  {node.status.error_flags !== null && node.status.error_flags !== 0 && (
                    <div className="pt-3 border-t">
                      <dt className="text-sm text-gray-500 mb-2">Active Issues</dt>
                      <dd className="flex flex-wrap gap-1.5">
                        {parseErrorFlags(node.status.error_flags).map((error) => (
                          <span
                            key={error.flag}
                            className={`inline-flex items-center px-2 py-0.5 rounded text-xs font-medium ${
                              error.severity === 'error'
                                ? 'bg-red-100 text-red-800'
                                : 'bg-yellow-100 text-yellow-800'
                            }`}
                          >
                            {error.label}
                          </span>
                        ))}
                      </dd>
                    </div>
                  )}

                  {/* Last Updated */}
                  {node.status.updated_at && (
                    <div className="text-xs text-gray-400 pt-2">
                      Status updated: {new Date(node.status.updated_at * 1000).toLocaleString()}
                    </div>
                  )}
                </div>
              )}
            </div>
          )}

          {/* Advanced - collapsible, collapsed by default */}
          <div className="card">
            <button
              onClick={() => setAdvancedExpanded(!advancedExpanded)}
              className="w-full flex items-center justify-between"
            >
              <h3 className="text-lg font-medium text-gray-900">Advanced</h3>
              <svg
                className={`w-5 h-5 text-gray-400 transition-transform ${advancedExpanded ? 'rotate-180' : ''}`}
                fill="none"
                stroke="currentColor"
                viewBox="0 0 24 24"
              >
                <path
                  strokeLinecap="round"
                  strokeLinejoin="round"
                  strokeWidth={2}
                  d="M19 9l-7 7-7-7"
                />
              </svg>
            </button>

            {advancedExpanded && (
              <div className="mt-4 space-y-4">
                {/* Wake Interval — battery-powered nodes only */}
                {(node.type === NodeType.SENSOR || node.type === NodeType.IRRIGATION) && (
                  <div>
                    <p className="text-sm text-gray-500 mb-2">
                      Set how often the node wakes up to report data and check for updates.
                    </p>
                    <div className="flex items-center space-x-2">
                      <input
                        type="number"
                        min="1"
                        max="60"
                        value={wakeIntervalMinutes}
                        onChange={(e) => {
                          setWakeIntervalMinutes(e.target.value);
                          setWakeIntervalStatus(null);
                        }}
                        className="w-20 px-2 py-1.5 border border-gray-300 rounded-md text-sm"
                      />
                      <span className="text-sm text-gray-500">minutes</span>
                      <button
                        onClick={handleSetWakeInterval}
                        disabled={settingWakeInterval}
                        className="btn btn-secondary text-sm"
                      >
                        {settingWakeInterval ? 'Setting...' : 'Set'}
                      </button>
                    </div>
                    {wakeIntervalStatus && (
                      <p
                        className={`text-xs mt-1 ${wakeIntervalStatus.startsWith('Queued') ? 'text-green-600' : 'text-red-600'}`}
                      >
                        {wakeIntervalStatus}
                      </p>
                    )}
                  </div>
                )}

                {/* Reboot Node */}
                <div>
                  <p className="text-sm text-gray-500 mb-2">
                    Request a remote reboot. The node will restart on its next heartbeat.
                  </p>
                  <button
                    onClick={() => setShowRebootConfirm(true)}
                    className="btn bg-amber-700 text-white hover:bg-amber-800 w-full"
                  >
                    Reboot Node
                  </button>
                </div>

                {/* Delete Node */}
                <div className="pt-4 border-t border-gray-200">
                  <p className="text-sm text-gray-500 mb-2">
                    Permanently delete this node and all its sensor data history.
                  </p>
                  <button
                    onClick={() => setShowDeleteConfirm(true)}
                    className="btn bg-red-600 text-white hover:bg-red-700 w-full"
                  >
                    Delete Node
                  </button>
                </div>
              </div>
            )}
          </div>
        </div>

        {/* Controls column — renders first on mobile */}
        <div className="lg:col-span-2 space-y-4 order-first lg:order-none">
          {node.type === NodeType.IRRIGATION && (
            <ActiveWateringCard
              runs={activeRuns}
              now={now}
              valveNames={node.valves}
              onStop={handleStopValve}
            />
          )}

          {node.type === NodeType.GREENHOUSE && (
            <CurtainControl address={node.address} onCommandQueued={handleCommandQueued} />
          )}

          {node.type === NodeType.DUCK_DOOR && (
            <DoorControl
              address={node.address}
              onCommandQueued={handleDoorCommandQueued}
              readings={readings}
            />
          )}

          {node.type === NodeType.IRRIGATION && (
            <IrrigationControl
              deviceId={node.device_id}
              valveCount={node.valve_count ?? 2}
              valveNames={node.valves}
              runningValves={runningValves}
              onEventTriggered={() => {
                fetchEvents();
                fetchCommands();
              }}
            />
          )}

          {hasSensorData && (
            <div className="card">
              <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3 mb-4">
                <h3 className="text-lg font-medium text-gray-900">Sensor Data</h3>
                <TimeRangeSelector
                  value={timeRange}
                  onChange={setTimeRange}
                  customRange={customRange}
                  onCustomRangeChange={setCustomRange}
                />
              </div>

              {loadingSensorData ? (
                <div className="space-y-6 animate-pulse">
                  {/* Temperature chart skeleton */}
                  <div>
                    <div className="h-4 w-28 bg-gray-200 rounded mb-3" />
                    <div className="h-48 bg-gray-200 rounded" />
                  </div>
                  {/* Humidity chart skeleton */}
                  <div>
                    <div className="h-4 w-20 bg-gray-200 rounded mb-3" />
                    <div className="h-48 bg-gray-200 rounded" />
                  </div>
                </div>
              ) : error && readings.length === 0 ? (
                <div className="p-4 bg-red-50 border border-red-200 rounded-md text-red-700">
                  {error}
                </div>
              ) : readings.length === 0 ? (
                <div className="text-center py-12 text-gray-500">
                  No sensor data available for this time range.
                </div>
              ) : (
                <div className="space-y-6">
                  <SensorChart
                    readings={readings}
                    dataKey="temperature_celsius"
                    title="Temperature"
                    yAxisLabel="Celsius"
                    color="#f97316"
                    startTime={timeBounds?.start}
                    endTime={timeBounds?.end}
                  />
                  <SensorChart
                    readings={readings}
                    dataKey="humidity_percent"
                    title="Humidity"
                    yAxisLabel="Percent"
                    color="#3b82f6"
                    startTime={timeBounds?.start}
                    endTime={timeBounds?.end}
                  />
                  <ErrorEventsTable readings={readings} />
                </div>
              )}
            </div>
          )}

          <RecentEvents
            events={events}
            commands={commands}
            loading={loadingEvents}
            pendingEvent={pendingEvent}
            onLoadMore={loadOlderEvents}
            hasMore={hasMoreEvents}
            loadingMore={loadingMoreEvents}
            valveNames={node.valves}
          />
        </div>
      </div>

      {/* Delete Confirmation Dialog */}
      {showRebootConfirm && (
        <div className="fixed inset-0 bg-black bg-opacity-50 flex items-center justify-center z-50">
          <div className="bg-surface-card rounded-lg p-6 max-w-md mx-4 shadow-xl">
            <h3 className="text-lg font-medium text-gray-900 mb-2">Reboot Node?</h3>
            <p className="text-sm text-gray-500 mb-4">
              This will queue a reboot command for <strong>{displayName}</strong>. The node will
              restart on its next heartbeat.
            </p>
            <div className="flex space-x-3 justify-end">
              <button
                onClick={() => setShowRebootConfirm(false)}
                disabled={rebooting}
                className="btn btn-secondary"
              >
                Cancel
              </button>
              <button
                onClick={handleReboot}
                disabled={rebooting}
                className="btn bg-amber-700 text-white hover:bg-amber-800 disabled:opacity-50"
              >
                {rebooting ? 'Queueing...' : 'Reboot'}
              </button>
            </div>
          </div>
        </div>
      )}

      {showDeleteConfirm && (
        <div className="fixed inset-0 bg-black bg-opacity-50 flex items-center justify-center z-50">
          <div className="bg-surface-card rounded-lg p-6 max-w-md mx-4 shadow-xl">
            <h3 className="text-lg font-medium text-gray-900 mb-2">Delete Node?</h3>
            <p className="text-sm text-gray-500 mb-4">
              This will permanently delete <strong>{displayName}</strong> and all its sensor data
              history. This action cannot be undone.
            </p>
            <div className="flex space-x-3 justify-end">
              <button
                onClick={() => setShowDeleteConfirm(false)}
                disabled={deleting}
                className="btn btn-secondary"
              >
                Cancel
              </button>
              <button
                onClick={handleDelete}
                disabled={deleting}
                className="btn bg-red-600 text-white hover:bg-red-700 disabled:opacity-50"
              >
                {deleting ? 'Deleting...' : 'Delete'}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

export default NodeDetail;
