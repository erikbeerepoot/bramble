import { useState, useEffect, useCallback } from 'react';
import {
  Zap,
  ChevronUp,
  ChevronDown,
  Square,
  Check,
  X,
  AlertTriangle,
  Settings2,
} from 'lucide-react';
import { motion, AnimatePresence } from 'motion/react';
import { controlDoor, configureDoor, getDoorStatus, getDoorHistory } from '../api/client';
import type {
  DoorAction,
  DoorFaultReason,
  DoorPowerSample,
  DoorSettings,
  DoorState,
  DoorStatus,
  SensorReading,
} from '../types';
import { REFRESH_INTERVAL_MS } from '../config';
import DoorPowerChart from './DoorPowerChart';
import Sparkline from './Sparkline';

type DoorActionState = 'idle' | 'sending' | 'queued' | 'error';

interface ButtonState {
  state: DoorActionState;
  action?: DoorAction;
  errorMessage?: string;
}

interface DoorControlProps {
  address: number;
  onCommandQueued?: (action: DoorAction) => void;
  // Duck house readings, when a sensor is fitted to the node's I2C header. The
  // node page already fetches these, so the card borrows them rather than
  // issuing a second request.
  readings?: SensorReading[];
}

const STATE_LABELS: Record<DoorState, string> = {
  unknown: 'Unknown',
  open: 'Open',
  closed: 'Closed',
  opening: 'Opening',
  closing: 'Closing',
  stopped: 'Stopped',
  fault: 'Fault',
};

const STATE_BADGE_CLASS: Record<DoorState, string> = {
  unknown: 'bg-gray-100 text-gray-600',
  open: 'bg-emerald-50 text-emerald-700',
  closed: 'bg-gray-100 text-gray-700',
  opening: 'bg-emerald-50 text-emerald-700',
  closing: 'bg-amber-50 text-amber-700',
  stopped: 'bg-amber-50 text-amber-700',
  fault: 'bg-red-50 text-red-700',
};

// Why the controller stopped mid-travel, in the words the door would use.
const FAULT_LABELS: Record<DoorFaultReason, string> = {
  none: 'No fault',
  stall: 'Motor stalled — something is blocking the door',
  timeout: 'Travel timed out before reaching a limit switch',
  both_limits: 'Both limit switches active — check wiring and polarity',
  wrong_limit: 'Reached the opposite limit — open direction may be reversed',
};

// Numeric settings, with the ranges api/door.py enforces.
const NUMERIC_SETTINGS = [
  { key: 'travel_timeout_s', label: 'Travel timeout', unit: 's', min: 1, max: 600 },
  { key: 'stall_current_ma', label: 'Stall current', unit: 'mA', min: 100, max: 3000 },
  { key: 'stall_time_ms', label: 'Stall time', unit: 'ms', min: 10, max: 5000 },
  { key: 'inrush_blanking_ms', label: 'Inrush blanking', unit: 'ms', min: 0, max: 5000 },
] as const;

type NumericSettingKey = (typeof NUMERIC_SETTINGS)[number]['key'];

interface SettingsForm {
  limit_polarity: string;
  open_direction: string;
  travel_timeout_s: string;
  stall_current_ma: string;
  stall_time_ms: string;
  inrush_blanking_ms: string;
}

const EMPTY_SETTINGS_FORM: SettingsForm = {
  limit_polarity: '',
  open_direction: '',
  travel_timeout_s: '',
  stall_current_ma: '',
  stall_time_ms: '',
  inrush_blanking_ms: '',
};

// The history endpoint reads at most 1000 events, which is ~3.5 days at the
// node's 5-minute telemetry cadence.
const HISTORY_WINDOWS = [
  { hours: 6, label: '6h' },
  { hours: 24, label: '24h' },
  { hours: 72, label: '3d' },
] as const;

// Match the colours the full temperature/humidity charts use further down the
// node page, so the card and the chart read as the same series.
const TEMPERATURE_COLOR = '#f97316';
const HUMIDITY_COLOR = '#3b82f6';

const CLIMATE_WINDOW_SECONDS = 24 * 3600;

/** Readings from the last day — the node page's range may hold a fortnight */
function recentReadings(readings: SensorReading[]): SensorReading[] {
  const cutoff = Date.now() / 1000 - CLIMATE_WINDOW_SECONDS;
  return readings.filter((reading) => reading.timestamp >= cutoff);
}

function latestValue(
  readings: SensorReading[],
  key: 'temperature_celsius' | 'humidity_percent'
): number | null {
  if (readings.length === 0) return null;
  const newest = readings.reduce((a, b) => (a.timestamp > b.timestamp ? a : b));
  const value = newest[key];
  return value === null || value === undefined ? null : value;
}

function formatTravel(milliseconds: number): string {
  if (milliseconds < 1000) return `${milliseconds} ms`;
  return `${(milliseconds / 1000).toFixed(1)} s`;
}

function DoorControl({ address, onCommandQueued, readings }: DoorControlProps) {
  const [buttonState, setButtonState] = useState<ButtonState>({ state: 'idle' });
  const [status, setStatus] = useState<DoorStatus | null>(null);
  const [statusError, setStatusError] = useState<string | null>(null);
  const [loadingStatus, setLoadingStatus] = useState(true);
  const [settingsExpanded, setSettingsExpanded] = useState(false);
  const [settingsForm, setSettingsForm] = useState<SettingsForm>(EMPTY_SETTINGS_FORM);
  const [savingSettings, setSavingSettings] = useState(false);
  const [settingsStatus, setSettingsStatus] = useState<string | null>(null);
  const [historyHours, setHistoryHours] = useState(24);
  const [history, setHistory] = useState<DoorPowerSample[]>([]);

  const climateReadings = recentReadings(readings ?? []);

  const fetchStatus = useCallback(async () => {
    try {
      const doorStatus = await getDoorStatus(address);
      setStatus(doorStatus);
      setStatusError(null);
    } catch (err) {
      // A node that has not reported yet answers 404 — not an error worth shouting about.
      setStatus(null);
      setStatusError(err instanceof Error ? err.message : 'Failed to read door status');
    } finally {
      setLoadingStatus(false);
    }
  }, [address]);

  useEffect(() => {
    fetchStatus();
    const timer = setInterval(fetchStatus, REFRESH_INTERVAL_MS);
    return () => clearInterval(timer);
  }, [fetchStatus]);

  // The node only samples every few minutes, so the history refreshes on the
  // same slow timer rather than chasing REFRESH_INTERVAL_MS.
  const fetchHistory = useCallback(async () => {
    try {
      const doorHistory = await getDoorHistory(address, historyHours);
      setHistory(doorHistory.samples);
    } catch {
      // A node with no door events yet simply has nothing to chart.
      setHistory([]);
    }
  }, [address, historyHours]);

  useEffect(() => {
    fetchHistory();
    const timer = setInterval(fetchHistory, 60000);
    return () => clearInterval(timer);
  }, [fetchHistory]);

  const dismissError = useCallback(() => {
    setButtonState({ state: 'idle' });
  }, []);

  const handleAction = async (action: DoorAction) => {
    setButtonState({ state: 'sending', action });
    try {
      await controlDoor(address, action);
      setButtonState({ state: 'queued', action });
      setTimeout(() => {
        setButtonState((prev) => (prev.state === 'queued' ? { state: 'idle' } : prev));
        onCommandQueued?.(action);
        fetchStatus();
      }, 2000);
    } catch (err) {
      setButtonState({
        state: 'error',
        action,
        errorMessage: err instanceof Error ? err.message : 'Failed to send command',
      });
    }
  };

  // Only the fields the user filled in are sent; the node keeps the rest.
  const handleSaveSettings = async () => {
    const settings: DoorSettings = {};
    if (settingsForm.limit_polarity) {
      settings.limit_polarity = settingsForm.limit_polarity as DoorSettings['limit_polarity'];
    }
    if (settingsForm.open_direction) {
      settings.open_direction = settingsForm.open_direction as DoorSettings['open_direction'];
    }
    for (const setting of NUMERIC_SETTINGS) {
      const raw = settingsForm[setting.key];
      if (raw === '') continue;
      const value = Number(raw);
      if (!Number.isInteger(value) || value < setting.min || value > setting.max) {
        setSettingsStatus(`${setting.label} must be ${setting.min}-${setting.max} ${setting.unit}`);
        return;
      }
      settings[setting.key] = value;
    }

    if (Object.keys(settings).length === 0) {
      setSettingsStatus('Nothing to change');
      return;
    }

    setSavingSettings(true);
    setSettingsStatus(null);
    try {
      await configureDoor(address, settings);
      setSettingsStatus('Queued — applied on the node’s next command poll');
      setSettingsForm(EMPTY_SETTINGS_FORM);
    } catch (err) {
      setSettingsStatus(err instanceof Error ? err.message : 'Failed to queue settings');
    } finally {
      setSavingSettings(false);
    }
  };

  const isBusy = buttonState.state === 'sending' || buttonState.state === 'queued';
  const isSending = (action: DoorAction) =>
    buttonState.state === 'sending' && buttonState.action === action;
  const isQueued = (action: DoorAction) =>
    buttonState.state === 'queued' && buttonState.action === action;

  const renderActionButton = (
    action: DoorAction,
    label: string,
    Icon: typeof ChevronUp,
    baseClass: string
  ) => (
    <motion.button
      onClick={() => handleAction(action)}
      disabled={isBusy}
      className={`relative flex-1 h-11 rounded-xl font-medium transition-colors disabled:cursor-not-allowed disabled:opacity-90 ${baseClass}`}
      animate={{ scale: isQueued(action) ? [1, 1.03, 1] : 1 }}
      transition={{ duration: 0.3 }}
    >
      <AnimatePresence mode="wait" initial={false}>
        {isSending(action) ? (
          <motion.div
            key="sending"
            initial={{ opacity: 0, y: 8 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0, y: -8 }}
            transition={{ duration: 0.18 }}
            className="flex items-center justify-center gap-2"
          >
            <motion.div
              animate={{ rotate: 360 }}
              transition={{ duration: 1, repeat: Infinity, ease: 'linear' }}
            >
              <Zap className="w-4 h-4" />
            </motion.div>
            <span>Sending...</span>
          </motion.div>
        ) : isQueued(action) ? (
          <motion.div
            key="queued"
            initial={{ opacity: 0, scale: 0.85 }}
            animate={{ opacity: 1, scale: 1 }}
            exit={{ opacity: 0, scale: 0.85 }}
            transition={{ duration: 0.25, type: 'spring' }}
            className="flex items-center justify-center gap-2"
          >
            <Check className="w-5 h-5 stroke-[3]" />
            <span>Queued</span>
          </motion.div>
        ) : (
          <motion.div
            key="idle"
            initial={{ opacity: 0, y: 8 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0, y: -8 }}
            transition={{ duration: 0.18 }}
            className="flex items-center justify-center gap-2"
          >
            <Icon className="w-4 h-4" />
            <span>{label}</span>
          </motion.div>
        )}
      </AnimatePresence>
    </motion.button>
  );

  const renderNumericSetting = (
    key: NumericSettingKey,
    label: string,
    unit: string,
    min: number,
    max: number
  ) => (
    <div key={key}>
      <label className="block text-sm font-medium text-gray-700 mb-1">
        {label} <span className="text-gray-400 font-normal">({unit})</span>
      </label>
      <input
        type="number"
        min={min}
        max={max}
        value={settingsForm[key]}
        placeholder={`${min}-${max}`}
        onChange={(e) => {
          setSettingsForm({ ...settingsForm, [key]: e.target.value });
          setSettingsStatus(null);
        }}
        className="input w-full"
      />
    </div>
  );

  return (
    <div className="card">
      <div className="flex items-center justify-between gap-3 mb-4">
        <h3 className="text-lg font-medium text-gray-900">Duck Door</h3>
        {!loadingStatus && status && (
          <span
            className={`px-2.5 py-0.5 rounded-full text-xs font-medium ${STATE_BADGE_CLASS[status.state] ?? STATE_BADGE_CLASS.unknown}`}
          >
            {STATE_LABELS[status.state] ?? status.state}
          </span>
        )}
      </div>

      {/* Fault banner — a door that didn't close at night is the case that matters */}
      {status?.state === 'fault' && status.fault_reason !== 'none' && (
        <div className="mb-4 bg-red-50 border border-red-200 rounded-xl p-3 flex items-start gap-2">
          <AlertTriangle className="w-4 h-4 text-red-600 mt-0.5 flex-shrink-0" />
          <div className="min-w-0">
            <p className="text-sm font-medium text-red-700">
              {FAULT_LABELS[status.fault_reason] ?? status.fault_reason}
            </p>
            <p className="text-xs text-red-600 mt-0.5">
              Reported {new Date(status.timestamp).toLocaleString()}
            </p>
          </div>
        </div>
      )}

      <div className="flex gap-3">
        {renderActionButton(
          'open',
          'Open',
          ChevronUp,
          'bg-green-700 text-white hover:bg-green-800 active:bg-green-900'
        )}
        {renderActionButton(
          'stop',
          'Stop',
          Square,
          'bg-amber-700 text-white hover:bg-amber-800 active:bg-amber-900'
        )}
        {renderActionButton(
          'close',
          'Close',
          ChevronDown,
          'bg-red-600 text-white hover:bg-red-700 active:bg-red-800'
        )}
      </div>

      {/* Last reported move */}
      <div className="mt-4 pt-4 border-t border-gray-100">
        {loadingStatus ? (
          <div className="h-4 w-40 bg-gray-200 rounded animate-pulse" />
        ) : status ? (
          <dl className="grid grid-cols-2 gap-x-4 gap-y-2 text-sm">
            <div>
              <dt className="text-gray-500">Last report</dt>
              <dd className="text-gray-900">{new Date(status.timestamp).toLocaleString()}</dd>
            </div>
            <div>
              <dt className="text-gray-500">Travel time</dt>
              <dd className="text-gray-900">{formatTravel(status.travel_ms)}</dd>
            </div>
            <div>
              <dt className="text-gray-500">Peak current</dt>
              <dd className="text-gray-900">{status.peak_current_ma} mA</dd>
            </div>
            <div>
              <dt className="text-gray-500">Supply</dt>
              <dd className="text-gray-900">{(status.supply_mv / 1000).toFixed(2)} V</dd>
            </div>
            <div>
              <dt className="text-gray-500">Limit polarity</dt>
              <dd className="text-gray-900">{status.limit_polarity.replace('_', ' ')}</dd>
            </div>
            <div>
              <dt className="text-gray-500">Open direction</dt>
              <dd className="text-gray-900">{status.open_direction}</dd>
            </div>
          </dl>
        ) : (
          <p className="text-sm text-gray-500">{statusError ?? 'No door status reported yet'}</p>
        )}
      </div>

      {/* Duck house climate — only when a sensor is fitted to the node */}
      {climateReadings.length > 1 && (
        <div className="mt-4 pt-4 border-t border-gray-100 space-y-3">
          {(
            [
              {
                label: 'Temp',
                dataKey: 'temperature_celsius' as const,
                color: TEMPERATURE_COLOR,
                unit: '°C',
                digits: 1,
              },
              {
                label: 'Humidity',
                dataKey: 'humidity_percent' as const,
                color: HUMIDITY_COLOR,
                unit: '%',
                digits: 0,
              },
            ] as const
          ).map((metric) => {
            const value = latestValue(climateReadings, metric.dataKey);
            return (
              <div key={metric.label} className="flex items-center gap-3 text-sm">
                <span className="text-gray-500 w-20 shrink-0">{metric.label}</span>
                <span className="text-gray-900 tabular-nums w-16 shrink-0">
                  {value === null ? '—' : `${value.toFixed(metric.digits)}${metric.unit}`}
                </span>
                <div className="flex-1 min-w-0">
                  <Sparkline
                    readings={climateReadings}
                    dataKey={metric.dataKey}
                    color={metric.color}
                    height={28}
                    interactive
                    unit={metric.unit}
                  />
                </div>
              </div>
            );
          })}
        </div>
      )}

      {/* Power history — supply voltage between moves, peak current per move */}
      <div className="mt-4 pt-4 border-t border-gray-100">
        <div className="flex items-center justify-between mb-3">
          <h3 className="text-sm font-medium text-gray-700">Power</h3>
          <div className="flex gap-1">
            {HISTORY_WINDOWS.map((window) => (
              <button
                key={window.hours}
                onClick={() => setHistoryHours(window.hours)}
                className={`px-2 py-1 text-xs rounded transition-colors ${
                  historyHours === window.hours
                    ? 'bg-gray-900 text-white'
                    : 'text-gray-600 hover:bg-gray-100'
                }`}
              >
                {window.label}
              </button>
            ))}
          </div>
        </div>
        {history.length > 0 ? (
          <DoorPowerChart samples={history} />
        ) : (
          <p className="text-sm text-gray-500">No telemetry reported in this window</p>
        )}
      </div>

      {/* Settings — written to the node's flash, so only send what changed */}
      <div className="mt-4 pt-4 border-t border-gray-100">
        <button
          onClick={() => setSettingsExpanded(!settingsExpanded)}
          className="flex items-center gap-2 text-sm text-gray-600 hover:text-gray-900 transition-colors"
        >
          <Settings2 className="w-4 h-4" />
          <span>Settings</span>
          <ChevronDown
            className={`w-4 h-4 transition-transform ${settingsExpanded ? 'rotate-180' : ''}`}
          />
        </button>

        <AnimatePresence>
          {settingsExpanded && (
            <motion.div
              initial={{ opacity: 0, height: 0 }}
              animate={{ opacity: 1, height: 'auto' }}
              exit={{ opacity: 0, height: 0 }}
              transition={{ duration: 0.2 }}
              className="overflow-hidden"
            >
              <div className="mt-3 grid grid-cols-1 sm:grid-cols-2 gap-3">
                <div>
                  <label className="block text-sm font-medium text-gray-700 mb-1">
                    Limit polarity
                  </label>
                  <select
                    value={settingsForm.limit_polarity}
                    onChange={(e) => {
                      setSettingsForm({ ...settingsForm, limit_polarity: e.target.value });
                      setSettingsStatus(null);
                    }}
                    className="input w-full"
                  >
                    <option value="">Leave unchanged</option>
                    <option value="normally_open">Normally open</option>
                    <option value="normally_closed">Normally closed</option>
                  </select>
                </div>
                <div>
                  <label className="block text-sm font-medium text-gray-700 mb-1">
                    Open direction
                  </label>
                  <select
                    value={settingsForm.open_direction}
                    onChange={(e) => {
                      setSettingsForm({ ...settingsForm, open_direction: e.target.value });
                      setSettingsStatus(null);
                    }}
                    className="input w-full"
                  >
                    <option value="">Leave unchanged</option>
                    <option value="forward">Forward</option>
                    <option value="reverse">Reverse</option>
                  </select>
                </div>
                {NUMERIC_SETTINGS.map((setting) =>
                  renderNumericSetting(
                    setting.key,
                    setting.label,
                    setting.unit,
                    setting.min,
                    setting.max
                  )
                )}
              </div>

              <button
                onClick={handleSaveSettings}
                disabled={savingSettings}
                className="btn btn-secondary text-sm mt-3"
              >
                {savingSettings ? 'Queueing...' : 'Apply Settings'}
              </button>

              {settingsStatus && (
                <p
                  className={`text-xs mt-2 ${settingsStatus.startsWith('Queued') ? 'text-green-600' : 'text-red-600'}`}
                >
                  {settingsStatus}
                </p>
              )}
            </motion.div>
          )}
        </AnimatePresence>
      </div>

      {/* Persistent error — stays until dismissed */}
      <AnimatePresence>
        {buttonState.state === 'error' && buttonState.errorMessage && (
          <motion.div
            initial={{ opacity: 0, height: 0 }}
            animate={{ opacity: 1, height: 'auto' }}
            exit={{ opacity: 0, height: 0 }}
            transition={{ duration: 0.2 }}
            className="mt-3 bg-red-50 border border-red-200 rounded-xl p-3 flex items-start justify-between gap-3 overflow-hidden"
          >
            <div className="flex items-start gap-2 flex-1 min-w-0">
              <X className="w-4 h-4 text-red-600 mt-0.5 flex-shrink-0" />
              <p className="text-sm text-red-700 break-words">{buttonState.errorMessage}</p>
            </div>
            <button
              onClick={dismissError}
              className="text-red-400 hover:text-red-600 transition-colors flex-shrink-0"
              aria-label="Dismiss error"
            >
              <X className="w-4 h-4" />
            </button>
          </motion.div>
        )}
      </AnimatePresence>
    </div>
  );
}

export default DoorControl;
