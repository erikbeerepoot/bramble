import { useState } from 'react';
import type { Zone } from '../types';
import { createZone, updateZone } from '../api/client';
import { ZONE_COLORS, DEFAULT_ZONE_COLOR } from '../utils/zoneColors';

interface ZoneModalProps {
  /** Zone to edit. When omitted, the modal creates a new zone. */
  zone?: Zone;
  onClose: () => void;
  onSaved: (zone: Zone) => void;
}

function ZoneModal({ zone, onClose, onSaved }: ZoneModalProps) {
  const isEditing: boolean = zone !== undefined;
  const [name, setName] = useState(zone?.name ?? '');
  const [color, setColor] = useState(zone?.color ?? DEFAULT_ZONE_COLOR);
  const [description, setDescription] = useState(zone?.description ?? '');
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // A zone created before the curated palette may use a colour outside it.
  // Show it as an extra swatch so editing doesn't silently change it.
  const isLegacyColor: boolean =
    zone !== undefined &&
    !ZONE_COLORS.some((option) => option.hex.toLowerCase() === zone.color.toLowerCase());

  const handleSave = async () => {
    if (!name.trim()) {
      setError('Name is required');
      return;
    }

    setSaving(true);
    setError(null);
    try {
      const trimmedName: string = name.trim();
      const trimmedDescription: string = description.trim();
      // On update, an empty string clears the description; on create, omit it.
      const saved: Zone = zone
        ? await updateZone(zone.id, { name: trimmedName, color, description: trimmedDescription })
        : await createZone({
            name: trimmedName,
            color,
            description: trimmedDescription || undefined,
          });
      onSaved(saved);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to save zone');
    } finally {
      setSaving(false);
    }
  };

  const renderSwatch = (hex: string, label: string) => (
    <button
      key={hex}
      type="button"
      onClick={() => setColor(hex)}
      className={`w-8 h-8 rounded-full border-2 transition-all ${
        color.toLowerCase() === hex.toLowerCase()
          ? 'border-gray-800 scale-110'
          : 'border-transparent hover:scale-105'
      }`}
      style={{ backgroundColor: hex }}
      title={label}
      aria-label={label}
    />
  );

  return (
    <div className="fixed inset-0 bg-black bg-opacity-50 flex items-center justify-center z-50">
      <div className="bg-surface-card rounded-lg shadow-xl max-w-md w-full mx-4">
        <div className="px-6 py-4 border-b border-gray-200">
          <h3 className="text-lg font-medium text-gray-900">
            {isEditing ? 'Edit Zone' : 'Create New Zone'}
          </h3>
        </div>

        <div className="px-6 py-4 space-y-4">
          {error && (
            <div className="p-3 bg-red-50 border border-red-200 rounded-md text-red-700 text-sm">
              {error}
            </div>
          )}

          <div>
            <label htmlFor="zone-name" className="block text-sm font-medium text-gray-700 mb-1">
              Name *
            </label>
            <input
              id="zone-name"
              type="text"
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder="e.g., Greenhouse"
              className="input w-full"
              autoFocus
            />
          </div>

          <div>
            <label className="block text-sm font-medium text-gray-700 mb-2">Color</label>
            <div className="flex flex-wrap gap-2">
              {ZONE_COLORS.map((option) => renderSwatch(option.hex, option.name))}
              {isLegacyColor && zone && renderSwatch(zone.color, `Current (${zone.color})`)}
            </div>
          </div>

          <div>
            <label
              htmlFor="zone-description"
              className="block text-sm font-medium text-gray-700 mb-1"
            >
              Description
            </label>
            <textarea
              id="zone-description"
              value={description}
              onChange={(e) => setDescription(e.target.value)}
              placeholder="Optional description..."
              rows={2}
              className="input w-full"
            />
          </div>
        </div>

        <div className="px-6 py-4 border-t border-gray-200 flex justify-end space-x-3">
          <button onClick={onClose} disabled={saving} className="btn btn-secondary">
            Cancel
          </button>
          <button
            onClick={handleSave}
            disabled={saving || !name.trim()}
            className="btn btn-primary"
          >
            {saving ? 'Saving...' : isEditing ? 'Save' : 'Create Zone'}
          </button>
        </div>
      </div>
    </div>
  );
}

export default ZoneModal;
