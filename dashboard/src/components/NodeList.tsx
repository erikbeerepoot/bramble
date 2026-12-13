import { useState, useMemo } from 'react';
import { useNavigate } from 'react-router-dom';
import { ChevronDown, ChevronRight, Pencil, RefreshCw } from 'lucide-react';
import type { Node, Zone } from '../types';
import { useAppContext } from '../App';
import NodeCard from './NodeCard';
import ZoneModal from './ZoneModal';

interface ZoneGroup {
  zone: Zone | null;
  nodes: Node[];
}

function NodeList() {
  const { nodes, zones, loading, refreshing, error, fetchNodes, saveZone } = useAppContext();
  const navigate = useNavigate();
  const [collapsedZones, setCollapsedZones] = useState<Set<number | 'unzoned'>>(new Set());
  const [hideOffline, setHideOffline] = useState(false);
  const [editingZone, setEditingZone] = useState<Zone | null>(null);

  const onlineNodes = nodes.filter((n) => n.online);
  const offlineNodes = nodes.filter((n) => !n.online);
  const visibleNodes = hideOffline ? onlineNodes : nodes;

  // Create a map of zone_id to Zone for quick lookup
  const zoneMap = useMemo(() => {
    const map = new Map<number, Zone>();
    zones.forEach((z) => map.set(z.id, z));
    return map;
  }, [zones]);

  // Group nodes by zone
  const groupedNodes = useMemo(() => {
    const groups: ZoneGroup[] = [];
    const nodesByZone = new Map<number | null, Node[]>();

    // Group nodes by zone_id
    visibleNodes.forEach((node) => {
      const zoneId = node.metadata?.zone_id ?? null;
      if (!nodesByZone.has(zoneId)) {
        nodesByZone.set(zoneId, []);
      }
      nodesByZone.get(zoneId)!.push(node);
    });

    // Add zoned groups first (sorted by zone name)
    const zonedEntries: [number, Node[]][] = [];
    nodesByZone.forEach((nodeList, zoneId) => {
      if (zoneId !== null) {
        zonedEntries.push([zoneId, nodeList]);
      }
    });

    zonedEntries
      .sort((a, b) => {
        const zoneA = zoneMap.get(a[0]);
        const zoneB = zoneMap.get(b[0]);
        return (zoneA?.name || '').localeCompare(zoneB?.name || '');
      })
      .forEach(([zoneId, nodeList]) => {
        const zone = zoneMap.get(zoneId);
        if (zone) {
          groups.push({ zone, nodes: nodeList });
        }
      });

    // Add unzoned nodes at the end
    const unzonedNodes = nodesByZone.get(null);
    if (unzonedNodes && unzonedNodes.length > 0) {
      groups.push({ zone: null, nodes: unzonedNodes });
    }

    return groups;
  }, [visibleNodes, zoneMap]);

  const toggleZone = (zoneKey: number | 'unzoned') => {
    setCollapsedZones((prev) => {
      const next = new Set(prev);
      if (next.has(zoneKey)) {
        next.delete(zoneKey);
      } else {
        next.add(zoneKey);
      }
      return next;
    });
  };

  const getZoneKey = (zone: Zone | null): number | 'unzoned' => {
    return zone?.id ?? 'unzoned';
  };

  const handleNodeSelect = (node: Node) => {
    navigate(`/nodes/${node.device_id}`);
  };

  if (loading) {
    return (
      <div className="text-center py-12">
        <div className="inline-block animate-spin rounded-full h-8 w-8 border-4 border-bramble-600 border-t-transparent"></div>
        <p className="mt-2 text-gray-600">Loading nodes...</p>
      </div>
    );
  }

  if (error) {
    return (
      <div className="card bg-red-50 border border-red-200">
        <p className="text-red-700">Error: {error}</p>
        <button onClick={fetchNodes} className="mt-2 btn btn-primary">
          Retry
        </button>
      </div>
    );
  }

  return (
    <div>
      <div className="mb-6">
        <h2 className="text-2xl font-semibold text-gray-900 mb-1">Network Nodes</h2>
        <p className="text-sm text-gray-500">
          {onlineNodes.length} online, {offlineNodes.length} offline
        </p>
      </div>

      <div className="flex items-center justify-end gap-3 mb-6">
        <label className="flex items-center gap-2 cursor-pointer text-sm text-gray-700 select-none">
          <input
            type="checkbox"
            checked={hideOffline}
            onChange={(e) => setHideOffline(e.target.checked)}
            className="w-4 h-4 rounded border-gray-300 text-gray-600 focus:ring-2 focus:ring-gray-400 focus:ring-offset-0"
          />
          Hide offline
        </label>
        <button
          onClick={fetchNodes}
          disabled={refreshing}
          className="flex items-center gap-2 px-4 py-2 bg-surface-card border border-gray-200 rounded-lg text-sm text-gray-700 hover:bg-gray-50 hover:border-gray-300 transition-all shadow-sm"
        >
          <RefreshCw className={`w-4 h-4 ${refreshing ? 'animate-spin' : ''}`} />
          <span>{refreshing ? 'Refreshing...' : 'Refresh'}</span>
        </button>
      </div>

      {visibleNodes.length === 0 ? (
        <div className="card text-center py-12">
          <svg
            className="mx-auto h-12 w-12 text-gray-400"
            fill="none"
            stroke="currentColor"
            viewBox="0 0 24 24"
          >
            <path
              strokeLinecap="round"
              strokeLinejoin="round"
              strokeWidth={2}
              d="M9.75 17L9 20l-1 1h8l-1-1-.75-3M3 13h18M5 17h14a2 2 0 002-2V5a2 2 0 00-2-2H5a2 2 0 00-2 2v10a2 2 0 002 2z"
            />
          </svg>
          <h3 className="mt-2 text-sm font-medium text-gray-900">
            {hideOffline ? 'No online nodes' : 'No nodes found'}
          </h3>
          <p className="mt-1 text-sm text-gray-500">
            {hideOffline
              ? 'All nodes are currently offline. Uncheck "Hide offline" to see them.'
              : 'No nodes are currently registered with the hub.'}
          </p>
        </div>
      ) : (
        <div className="space-y-6">
          {groupedNodes.map((group) => {
            const zoneKey = getZoneKey(group.zone);
            const isCollapsed = collapsedZones.has(zoneKey);
            const onlineCount = group.nodes.filter((n) => n.online).length;

            return (
              <div key={zoneKey}>
                <div className="flex items-center gap-1 mb-3">
                  <button
                    onClick={() => toggleZone(zoneKey)}
                    className="flex items-center gap-2.5 text-gray-800 hover:text-gray-900 transition-colors group"
                  >
                    {isCollapsed ? (
                      <ChevronRight className="w-4 h-4 text-gray-500 group-hover:text-gray-700" />
                    ) : (
                      <ChevronDown className="w-4 h-4 text-gray-500 group-hover:text-gray-700" />
                    )}
                    {group.zone ? (
                      <>
                        <span
                          className="w-2.5 h-2.5 rounded-full shadow-sm"
                          style={{
                            backgroundColor: group.zone.color,
                            boxShadow: `0 0 6px ${group.zone.color}40`,
                          }}
                        />
                        <span className="font-medium">{group.zone.name}</span>
                      </>
                    ) : (
                      <span className="font-medium text-gray-500">Unzoned</span>
                    )}
                    <span className="text-sm text-gray-500">
                      ({group.nodes.length} node{group.nodes.length !== 1 ? 's' : ''}, {onlineCount}{' '}
                      online)
                    </span>
                  </button>
                  {group.zone && (
                    <button
                      onClick={() => setEditingZone(group.zone)}
                      className="p-1.5 rounded-md text-gray-400 hover:text-gray-700 hover:bg-gray-100 transition-colors"
                      title={`Edit ${group.zone.name}`}
                      aria-label={`Edit ${group.zone.name}`}
                    >
                      <Pencil className="w-3.5 h-3.5" />
                    </button>
                  )}
                </div>

                {!isCollapsed && (
                  <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
                    {group.nodes.map((node) => (
                      <NodeCard
                        key={node.device_id}
                        node={node}
                        zone={group.zone ?? undefined}
                        onClick={() => handleNodeSelect(node)}
                      />
                    ))}
                  </div>
                )}
              </div>
            );
          })}
        </div>
      )}

      {editingZone && (
        <ZoneModal
          zone={editingZone}
          onClose={() => setEditingZone(null)}
          onSaved={(zone) => {
            saveZone(zone);
            setEditingZone(null);
          }}
        />
      )}
    </div>
  );
}

export default NodeList;
