import Plot from 'react-plotly.js';
import type { DoorPowerSample } from '../types';
import { useChartTheme } from '../utils/chartTheme';
import type { ChartTheme } from '../utils/chartTheme';

// The node samples every 5 minutes, so anything past three missed samples is a
// gap in reporting rather than a line worth drawing through.
const GAP_THRESHOLD_MS = 15 * 60 * 1000;

// Validated against the light and dark chart surfaces (see the dataviz palette
// checks): emerald for volts, violet for amps, well separated under CVD.
const VOLTAGE_COLOR = '#059669';
const CURRENT_COLOR = '#8b5cf6';

interface DoorPowerChartProps {
  samples: DoorPowerSample[];
}

interface Segment {
  timestamps: Date[];
  values: number[];
}

/** Break the line wherever the node stopped reporting for a while */
function splitAtGaps(points: { timestamp: number; value: number }[]): Segment[] {
  const segments: Segment[] = [];
  let current: Segment = { timestamps: [], values: [] };

  points.forEach((point, index) => {
    if (index > 0 && point.timestamp - points[index - 1].timestamp > GAP_THRESHOLD_MS) {
      if (current.timestamps.length > 0) segments.push(current);
      current = { timestamps: [], values: [] };
    }
    current.timestamps.push(new Date(point.timestamp));
    current.values.push(point.value);
  });

  if (current.timestamps.length > 0) segments.push(current);
  return segments;
}

function summarize(values: number[]): { min: number; max: number; avg: number } | null {
  if (values.length === 0) return null;
  const sum = values.reduce((a, b) => a + b, 0);
  return { min: Math.min(...values), max: Math.max(...values), avg: sum / values.length };
}

/**
 * Supply voltage and motor current over time.
 *
 * Two charts, not two y-axes: volts and milliamps share no scale. Voltage is a
 * continuous line (every door event carries a fresh sample); current is one
 * marker per completed move, because the driver's current mirror reads zero
 * while the motor coasts and a periodic sample at rest says nothing.
 */
function DoorPowerChart({ samples }: DoorPowerChartProps) {
  const chartTheme: ChartTheme = useChartTheme();

  const sorted = [...samples].sort((a, b) => a.timestamp - b.timestamp);
  const voltagePoints = sorted.map((sample) => ({
    timestamp: sample.timestamp,
    value: sample.supply_mv / 1000,
  }));
  const moves = sorted.filter((sample) => sample.is_move && sample.peak_current_ma > 0);

  const voltageSegments = splitAtGaps(voltagePoints);
  const voltageStats = summarize(voltagePoints.map((point) => point.value));
  const currentStats = summarize(moves.map((move) => move.peak_current_ma));

  const sharedLayout = {
    autosize: true,
    height: 180,
    margin: { l: 52, r: 16, t: 8, b: 32 },
    paper_bgcolor: 'transparent',
    plot_bgcolor: 'transparent',
    font: { color: chartTheme.textColor },
    showlegend: false,
    hoverlabel: {
      bgcolor: chartTheme.hoverBackground,
      bordercolor: chartTheme.hoverBorder,
      font: { color: chartTheme.hoverTextColor },
    },
    xaxis: {
      type: 'date' as const,
      tickformat: '%H:%M\n%b %d',
      gridcolor: chartTheme.gridColor,
    },
  };

  const plotConfig = { responsive: true, displayModeBar: false };

  return (
    <div className="space-y-4">
      <div>
        <div className="flex flex-wrap items-center justify-between gap-1 mb-1">
          <h4 className="text-sm font-medium text-gray-700">Supply voltage</h4>
          {voltageStats && (
            <div className="flex items-center gap-3 text-xs text-gray-500">
              <span>Min: {voltageStats.min.toFixed(2)} V</span>
              <span>Avg: {voltageStats.avg.toFixed(2)} V</span>
              <span>Max: {voltageStats.max.toFixed(2)} V</span>
            </div>
          )}
        </div>
        {voltageStats ? (
          <Plot
            data={voltageSegments.map((segment) => ({
              x: segment.timestamps,
              y: segment.values,
              type: 'scatter' as const,
              mode: 'lines' as const,
              name: 'Supply',
              line: { color: VOLTAGE_COLOR, width: 2 },
              hovertemplate: '%{y:.2f} V<extra></extra>',
            }))}
            layout={{
              ...sharedLayout,
              hovermode: 'x unified',
              yaxis: {
                title: { text: 'Volts' },
                gridcolor: chartTheme.gridColor,
                // Padded around the data: a 12 V supply anchored at zero hides
                // exactly the sag we are looking for.
                range: [voltageStats.min - 0.3, voltageStats.max + 0.3],
              },
            }}
            config={plotConfig}
            style={{ width: '100%' }}
          />
        ) : (
          <p className="text-sm text-gray-500">No voltage samples in this window</p>
        )}
      </div>

      <div>
        <div className="flex flex-wrap items-center justify-between gap-1 mb-1">
          <h4 className="text-sm font-medium text-gray-700">Peak current per move</h4>
          {currentStats && (
            <div className="flex items-center gap-3 text-xs text-gray-500">
              <span>Min: {currentStats.min.toFixed(0)} mA</span>
              <span>Avg: {currentStats.avg.toFixed(0)} mA</span>
              <span>Max: {currentStats.max.toFixed(0)} mA</span>
            </div>
          )}
        </div>
        {currentStats ? (
          <Plot
            data={[
              {
                x: moves.map((move) => new Date(move.timestamp)),
                y: moves.map((move) => move.peak_current_ma),
                customdata: moves.map((move) => move.state),
                type: 'scatter' as const,
                mode: 'markers' as const,
                name: 'Peak current',
                marker: { color: CURRENT_COLOR, size: 9 },
                hovertemplate: '%{y} mA · %{customdata}<extra></extra>',
              },
            ]}
            layout={{
              ...sharedLayout,
              hovermode: 'closest',
              yaxis: {
                title: { text: 'Milliamps' },
                gridcolor: chartTheme.gridColor,
                rangemode: 'tozero' as const,
              },
            }}
            config={plotConfig}
            style={{ width: '100%' }}
          />
        ) : (
          <p className="text-sm text-gray-500">No moves in this window</p>
        )}
      </div>
    </div>
  );
}

export default DoorPowerChart;
