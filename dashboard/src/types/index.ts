export interface Zone {
  id: number;
  name: string;
  color: string;
  description: string | null;
}

export interface ZonesResponse {
  count: number;
  zones: Zone[];
}

export interface ValveGroupMember {
  zone_device_id: string; // String to preserve 64-bit precision
  zone_valve: number;
}

export interface ValveGroup {
  id: number;
  name: string;
  master_device_id: string; // String to preserve 64-bit precision
  master_valve: number;
  members: ValveGroupMember[];
  created_at: number;
  updated_at: number;
}

export interface ValveGroupsResponse {
  count: number;
  groups: ValveGroup[];
}

export interface NodeMetadata {
  device_id: string; // String to preserve 64-bit precision
  name: string | null;
  notes: string | null;
  zone_id: number | null;
  updated_at: number | null;
}

export interface NodeStatus {
  device_id: string; // String to preserve 64-bit precision
  address: number | null;
  battery_level: number | null;
  error_flags: number | null;
  signal_strength: number | null;
  uptime_seconds: number | null;
  pending_records: number | null;
  updated_at: number | null;
}

// Node type constants (match firmware/API values)
export const NodeType = {
  SENSOR: 'SENSOR',
  IRRIGATION: 'IRRIGATION',
  GREENHOUSE: 'GREENHOUSE',
  DUCK_DOOR: 'DUCK_DOOR',
  CONTROLLER: 'CONTROLLER',
  HUB: 'HUB',
  GENERIC: 'GENERIC',
} as const;

export type NodeTypeValue = (typeof NodeType)[keyof typeof NodeType];

/**
 * Node types that report temperature/humidity into sensor_readings.
 *
 * Door nodes take an optional CHT832X on their I2C header (duck house
 * temperature), so they report readings like a sensor node when one is fitted.
 * Listed once because several places hardcoded the same pair, and each had to
 * be found separately when the door node started reporting.
 */
export const REPORTS_READINGS: NodeTypeValue[] = [
  NodeType.SENSOR,
  NodeType.GREENHOUSE,
  NodeType.DUCK_DOOR,
];

export interface Node {
  device_id: string; // Primary identifier (string to preserve 64-bit precision)
  address: number; // LoRa address (for routing)
  type: NodeTypeValue;
  online: boolean;
  last_seen_seconds: number;
  firmware_version: string | null;
  valve_count?: number | null; // Number of valves; absent/null if unknown (old firmware)
  metadata?: NodeMetadata;
  status?: NodeStatus;
  hub_queue_count?: number | null;
  valves?: Record<string, string>;  // Friendly names keyed by valve index, e.g. { "0": "North Bed" }
}

// Per-valve friendly name (server is the source of truth).
export interface ValveMetadata {
  device_id: string;
  valve: number;
  name: string | null;
  updated_at: number | null;
}

// Error flag constants (match firmware ERR_FLAG_* in message.h)
export const ERR_FLAG_NONE = 0x00;
export const ERR_FLAG_SENSOR_FAILURE = 0x01;
export const ERR_FLAG_FLASH_FAILURE = 0x02;
export const ERR_FLAG_FLASH_FULL = 0x04;
export const ERR_FLAG_PMU_FAILURE = 0x08;
export const ERR_FLAG_BATTERY_LOW = 0x10;
export const ERR_FLAG_BATTERY_CRITICAL = 0x20;
export const ERR_FLAG_RTC_NOT_SYNCED = 0x40;
export const ERR_FLAG_RADIO_ISSUE = 0x80;

// Error flag descriptions for display
export const ERROR_FLAG_INFO: Record<number, { label: string; severity: 'warning' | 'error' }> = {
  [ERR_FLAG_SENSOR_FAILURE]: { label: 'Sensor Failure', severity: 'error' },
  [ERR_FLAG_FLASH_FAILURE]: { label: 'Flash Failure', severity: 'error' },
  [ERR_FLAG_FLASH_FULL]: { label: 'Flash Full', severity: 'warning' },
  [ERR_FLAG_PMU_FAILURE]: { label: 'PMU Failure', severity: 'error' },
  [ERR_FLAG_BATTERY_LOW]: { label: 'Low Battery', severity: 'warning' },
  [ERR_FLAG_BATTERY_CRITICAL]: { label: 'Critical Battery', severity: 'error' },
  [ERR_FLAG_RTC_NOT_SYNCED]: { label: 'RTC Not Synced', severity: 'warning' },
  [ERR_FLAG_RADIO_ISSUE]: { label: 'Radio Issue', severity: 'warning' },
};

/**
 * Parse error flags into an array of active errors
 */
export function parseErrorFlags(
  flags: number | null
): Array<{ flag: number; label: string; severity: 'warning' | 'error' }> {
  if (flags === null || flags === 0) return [];

  const errors: Array<{ flag: number; label: string; severity: 'warning' | 'error' }> = [];

  for (const [flagStr, info] of Object.entries(ERROR_FLAG_INFO)) {
    const flag = parseInt(flagStr, 10);
    if (flags & flag) {
      errors.push({ flag, ...info });
    }
  }

  return errors;
}

/**
 * Get the highest severity from error flags
 */
export function getHealthStatus(flags: number | null): 'healthy' | 'warning' | 'error' {
  if (flags === null || flags === 0) return 'healthy';

  const errors = parseErrorFlags(flags);
  if (errors.some((e) => e.severity === 'error')) return 'error';
  if (errors.some((e) => e.severity === 'warning')) return 'warning';
  return 'healthy';
}

/**
 * Signal quality thresholds based on LoRa research
 *
 * RSSI thresholds (dBm):
 * - Excellent: > -65 dBm (strong signal)
 * - Good: > -85 dBm (suitable for most applications)
 * - Fair: > -100 dBm (may work but less reliable)
 * - Poor: <= -100 dBm (near receiver sensitivity limit)
 *
 * SNR thresholds (dB):
 * - When SNR >= 7 dB: use RSSI as quality indicator
 * - When SNR < 7 dB: use SNR as quality indicator (more meaningful near noise floor)
 */
const RSSI_EXCELLENT = -65;
const RSSI_GOOD = -85;
const RSSI_FAIR = -100;

const SNR_USE_RSSI_THRESHOLD = 7; // Above this, RSSI is more meaningful
const SNR_GOOD = 0;
const SNR_FAIR = -10;

/**
 * Get signal quality label from RSSI and optionally SNR
 *
 * When SNR is provided and < 7 dB, it's used as the primary quality indicator
 * since it becomes more meaningful near the noise floor.
 */
export function getSignalQuality(
  rssi: number | null,
  snr?: number | null
): { label: string; bars: number; color: string } {
  if (rssi === null) return { label: 'Unknown', bars: 0, color: 'gray' };

  // RSSI is typically negative (dBm)
  // Convert to absolute if positive (some systems report absolute)
  const absRssi = rssi > 0 ? -rssi : rssi;

  // When SNR is available and low, use it as the quality indicator
  if (snr !== null && snr !== undefined && snr < SNR_USE_RSSI_THRESHOLD) {
    if (snr >= SNR_GOOD) return { label: 'Good', bars: 3, color: 'green' };
    if (snr >= SNR_FAIR) return { label: 'Fair', bars: 2, color: 'yellow' };
    return { label: 'Poor', bars: 1, color: 'red' };
  }

  // Use RSSI when SNR is good or unavailable
  if (absRssi > RSSI_EXCELLENT) return { label: 'Excellent', bars: 4, color: 'green' };
  if (absRssi > RSSI_GOOD) return { label: 'Good', bars: 3, color: 'green' };
  if (absRssi > RSSI_FAIR) return { label: 'Fair', bars: 2, color: 'yellow' };
  return { label: 'Poor', bars: 1, color: 'red' };
}

/**
 * Get battery status from level
 */
export function getBatteryStatus(level: number | null): {
  label: string;
  color: string;
  isExternal: boolean;
} {
  if (level === null) return { label: 'Unknown', color: 'gray', isExternal: false };
  if (level === 255) return { label: 'External', color: 'blue', isExternal: true };
  if (level > 60) return { label: `${level}%`, color: 'green', isExternal: false };
  if (level > 20) return { label: `${level}%`, color: 'yellow', isExternal: false };
  return { label: `${level}%`, color: 'red', isExternal: false };
}

/**
 * Format uptime duration
 */
export function formatUptime(seconds: number | null): string {
  if (seconds === null) return 'Unknown';

  const days = Math.floor(seconds / 86400);
  const hours = Math.floor((seconds % 86400) / 3600);
  const minutes = Math.floor((seconds % 3600) / 60);

  if (days > 0) return `${days}d ${hours}h ${minutes}m`;
  if (hours > 0) return `${hours}h ${minutes}m`;
  return `${minutes}m`;
}

export interface NodesResponse {
  count: number;
  nodes: Node[];
}

export interface SensorReading {
  timestamp: number;
  temperature_celsius: number;
  humidity_percent: number;
  // Optional fields (not included in compact/downsampled responses)
  device_id?: string; // String to preserve 64-bit precision
  address?: number | null;
  temperature_raw?: number;
  humidity_raw?: number;
  flags?: number;
  received_at?: number;
  sample_count?: number; // Present in downsampled responses
}

export interface SensorDataResponse {
  device_id: string; // String to preserve 64-bit precision
  count: number;
  downsampled?: boolean;
  readings: SensorReading[];
}

export interface NodeStatistics {
  device_id: string; // String to preserve 64-bit precision
  address: number | null;
  node_type: string;
  first_seen_at: number;
  last_seen_at: number;
  total_readings: number;
  reading_count?: number; // Count of readings in the queried time range
  temperature: {
    min_celsius: number | null;
    max_celsius: number | null;
    avg_celsius: number | null;
  };
  humidity: {
    min_percent: number | null;
    max_percent: number | null;
    avg_percent: number | null;
  };
}

// Node event types
export interface NodeEvent {
  device_id: string;
  timestamp: number; // unix milliseconds
  event_code: number;
  data_hex: string;
  received_at: number;
}

export interface NodeEventsResponse {
  device_id: string;
  count: number;
  events: NodeEvent[];
}

// Duck door node (api/door.py mirrors src/util/door_controller.h).
export type DoorAction = 'open' | 'close' | 'stop';
export type DoorState = 'unknown' | 'open' | 'closed' | 'opening' | 'closing' | 'stopped' | 'fault';
export type DoorFaultReason = 'none' | 'stall' | 'timeout' | 'both_limits' | 'wrong_limit';
export type DoorLimitPolarity = 'normally_open' | 'normally_closed';
export type DoorOpenDirection = 'forward' | 'reverse';

// Decoded from the node's most recent door event, so every field reflects the
// last move rather than live telemetry.
export interface DoorStatus {
  state: DoorState;
  fault_reason: DoorFaultReason;
  travel_ms: number;
  peak_current_ma: number;
  supply_mv: number;
  limit_polarity: DoorLimitPolarity;
  open_direction: DoorOpenDirection;
  event_code: number;
  timestamp: number; // unix milliseconds
}

// One decoded door event in the power history. Every event carries a freshly
// sampled supply voltage; only is_move events carry a real motor current, since
// the driver's current mirror reads zero while the motor coasts.
export interface DoorPowerSample {
  timestamp: number; // unix milliseconds
  event_code: number;
  state: DoorState;
  fault_reason: DoorFaultReason;
  supply_mv: number;
  peak_current_ma: number;
  travel_ms: number;
  is_move: boolean;
}

export interface DoorHistory {
  address: number;
  count: number;
  samples: DoorPowerSample[];
}

// Settings persisted on the node. Any subset may be sent.
export interface DoorSettings {
  limit_polarity?: DoorLimitPolarity;
  open_direction?: DoorOpenDirection;
  travel_timeout_s?: number;
  stall_current_ma?: number;
  stall_time_ms?: number;
  inrush_blanking_ms?: number;
}

// Audit log entry for an ad-hoc dashboard command. Schedules are tracked in
// the schedules table; this is for valve-run/stop, curtain, wake-interval.
export type NodeCommandStatus = 'pending' | 'confirmed' | 'failed' | 'expired' | 'cancelled';

export type NodeCommandType =
  | 'valve_open'
  | 'valve_close'
  | 'curtain'
  | 'door'
  | 'wake_interval'
  | 'schedule_set'
  | 'schedule_remove';

export interface NodeCommand {
  id: number;
  device_id: string;
  command_type: NodeCommandType;
  params: Record<string, unknown>;
  status: NodeCommandStatus;
  created_at: number;
  confirmed_at: number | null;
  expires_at: number;
  huey_task_id: string | null;
  confirming_event_code: number | null;
  confirming_event_detail: number | null;
}

export interface NodeCommandsResponse {
  device_id: string;
  count: number;
  commands: NodeCommand[];
}

// Event code display names are generated from C++ headers.
// Regenerate with `python3 tools/gen_event_types.py`.
import { EVENT_CODE_NAMES, EventType } from '../generated/eventTypes';
export { EVENT_CODE_NAMES, EventType, EventCode } from '../generated/eventTypes';

export function getEventName(code: number): string {
  return EVENT_CODE_NAMES[code] || `Event 0x${code.toString(16).padStart(4, '0')}`;
}

// Decode the `detail` byte of an event payload (lower 16 bits of data_hex,
// after the severity byte). Returns null if data_hex is missing/malformed.
export function parseEventDetail(dataHex: string | null | undefined): number | null {
  if (!dataHex || dataHex.length < 6) return null;
  const parsed = parseInt(dataHex.slice(2, 6), 16);
  return Number.isNaN(parsed) ? null : parsed;
}

// PMU error codes — must match enum class ErrorCode in src/hal/pmu_protocol.h
// and pmu-stm32/Core/Inc/pmu_protocol.h.
export const PMU_ERROR_NAMES: Record<number, string> = {
  0x00: 'NoError',
  0x01: 'InvalidParam',
  0x02: 'ScheduleFull',
  0x03: 'InvalidIndex',
  0x04: 'Overlap',
  0x05: 'ChecksumError',
};

export function getPmuErrorName(code: number): string {
  return PMU_ERROR_NAMES[code] ?? `Error 0x${code.toString(16).padStart(2, '0')}`;
}

// Schedule events pack `(pmu_error_code << 8) | index` into the 16-bit detail.
// For APPLIED/REMOVED, error_code is always 0; for FAILED it carries the
// reason the PMU rejected the schedule.
export function parseScheduleDetail(detail: number): { index: number; errorCode: number } {
  return { index: detail & 0xff, errorCode: (detail >> 8) & 0xff };
}

// Human-readable suffix for the event row (e.g. "Valve 1", "#3").
// Returns null when there's nothing useful to show.
export function getEventDetail(code: number, dataHex: string | null | undefined): string | null {
  const detail = parseEventDetail(dataHex);
  if (detail === null) return null;
  switch (code) {
    case EventType.VALVE_OPEN:
    case EventType.VALVE_CLOSE:
    case EventType.VALVE_TIMER_SET:
    case EventType.VALVE_TIMER_CLOSE:
      return `Valve ${detail + 1}`;
    case EventType.SCHEDULE_APPLIED:
    case EventType.SCHEDULE_REMOVED:
      return `#${detail & 0xff}`;
    case EventType.SCHEDULE_FAILED: {
      const { index, errorCode } = parseScheduleDetail(detail);
      return errorCode !== 0 ? `#${index} · ${getPmuErrorName(errorCode)}` : `#${index}`;
    }
    default:
      return null;
  }
}

// Irrigation schedule types
export interface IrrigationSchedule {
  index: number;
  hour: number;
  minute: number;
  duration: number; // seconds
  days: number; // bitmask (127 = all days)
  valve: number;
  created_at: number;
  status?: 'pending' | 'confirmed' | 'failed';
  confirmed_at?: number;
}

export interface IrrigationSchedulesResponse {
  device_id: string;
  count: number;
  schedules: IrrigationSchedule[];
}

export const DAY_LABELS = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'] as const;

export function formatDays(daysMask: number): string {
  if (daysMask === 127) return 'Every day';
  if (daysMask === 62) return 'Weekdays';
  if (daysMask === 65) return 'Weekends';
  const days: string[] = [];
  for (let i = 0; i < 7; i++) {
    if (daysMask & (1 << i)) {
      days.push(DAY_LABELS[i]);
    }
  }
  return days.join(', ');
}

export function formatDuration(seconds: number): string {
  if (seconds < 60) return `${seconds}s`;
  const minutes = Math.floor(seconds / 60);
  if (seconds % 60 === 0) return `${minutes}min`;
  return `${minutes}m ${seconds % 60}s`;
}

export type TimeRange = '1h' | '6h' | '24h' | '7d' | '30d' | 'custom';

export interface TimeRangeConfig {
  label: string;
  seconds: number;
}

export interface CustomTimeRange {
  startTime: number;
  endTime: number;
}

export const TIME_RANGES: Record<Exclude<TimeRange, 'custom'>, TimeRangeConfig> = {
  '1h': { label: 'Last Hour', seconds: 3600 },
  '6h': { label: 'Last 6 Hours', seconds: 21600 },
  '24h': { label: 'Last 24 Hours', seconds: 86400 },
  '7d': { label: 'Last 7 Days', seconds: 604800 },
  '30d': { label: 'Last 30 Days', seconds: 2592000 },
};

/**
 * Get backlog status color based on count
 */
export function getBacklogStatus(count: number | null | undefined): {
  color: string;
  label: string;
} {
  if (count === null || count === undefined) return { color: 'gray', label: 'Unknown' };
  if (count === 0) return { color: 'green', label: 'Clear' };
  if (count < 50) return { color: 'yellow', label: 'Pending' };
  return { color: 'red', label: 'Backlogged' };
}

/**
 * Overall node health for dashboard display.
 * Returns a single color representing the worst condition across
 * error flags, battery, and signal strength.
 *
 * red    = error-level issue (sensor/flash/PMU failure, critical battery, offline)
 * orange = degraded (poor signal, high backlog)
 * yellow = warning (low battery, flash full, RTC not synced, radio issue)
 * green  = healthy
 * gray   = unknown (no status data)
 */
export type OverallHealth = 'red' | 'orange' | 'yellow' | 'green' | 'gray';

export function getOverallNodeHealth(node: Node): OverallHealth {
  if (!node.online) return 'red';
  if (!node.status) return 'gray';

  const { error_flags, battery_level, signal_strength, pending_records } = node.status;

  // Check error flags for error-level issues
  const health = getHealthStatus(error_flags);
  if (health === 'error') return 'red';

  // Poor signal is a degraded (orange) condition
  if (signal_strength !== null) {
    const absRssi = signal_strength > 0 ? -signal_strength : signal_strength;
    if (absRssi <= RSSI_FAIR) return 'orange';
  }

  // High backlog is degraded
  if (pending_records !== null && pending_records >= 50) return 'orange';

  // Warning-level error flags
  if (health === 'warning') return 'yellow';

  // Low battery (not critical, that's caught by error flags) is a warning
  if (battery_level !== null && battery_level !== 255 && battery_level <= 20) return 'yellow';

  return 'green';
}

// Rachio zone → Bramble valve mapping. When a mapped Rachio zone starts, the
// Bramble valve runs; when it stops, the valve closes. bramble_device_id is a
// stringified 64-bit id to preserve precision. duration_seconds is the fallback
// run length used when the Rachio event omits its own duration.
export interface RachioMapping {
  rachio_device_id: string;
  rachio_zone_number: number;
  bramble_device_id: string;
  bramble_valve: number;
  duration_seconds: number;
  enabled: boolean;
  created_at: number;
  updated_at: number;
}

export interface RachioMappingsResponse {
  mappings: RachioMapping[];
}
