
"use client";

import { useCallback, useEffect, useState, type FormEvent } from "react";

type DeliveryZone = {
  id: number;
  name: string;
  is_active: boolean;
  sort_order: number;
  created_at: string;
  updated_at: string;
};

type DeliveryLocation = {
  id: number;
  zone: number;
  zone_name: string;
  name: string;
  delivery_fee: string;
  free_delivery_threshold: string | null;
  is_active: boolean;
  sort_order: number;
  created_at: string;
  updated_at: string;
};

type PaginatedResponse<T> = {
  count: number;
  next: string | null;
  previous: string | null;
  results: T[];
};

type ZoneForm = {
  name: string;
  sort_order: string;
};

type LocationForm = {
  zone: string;
  name: string;
  delivery_fee: string;
  free_delivery_threshold: string;
  sort_order: string;
};

const PAGE_SIZE = 24;

const EMPTY_ZONE_FORM: ZoneForm = {
  name: "",
  sort_order: "0",
};

const EMPTY_LOCATION_FORM: LocationForm = {
  zone: "",
  name: "",
  delivery_fee: "0.00",
  free_delivery_threshold: "",
  sort_order: "0",
};

async function getErrorMessage(response: Response): Promise<string> {
  const fallback = "The request could not be completed.";

  try {
    const payload: unknown = await response.json();

    if (typeof payload === "string") {
      return payload;
    }

    if (payload && typeof payload === "object") {
      const data = payload as Record<string, unknown>;

      if (typeof data.detail === "string") {
        return data.detail;
      }

      if (typeof data.error === "string") {
        return data.error;
      }

      const messages = Object.entries(data).flatMap(([field, value]) => {
        if (typeof value === "string") {
          return [`${field}: ${value}`];
        }

        if (Array.isArray(value)) {
          return value.filter(
            (item): item is string => typeof item === "string",
          ).map((item) => `${field}: ${item}`);
        }

        return [];
      });

      if (messages.length > 0) {
        return messages.join(" ");
      }
    }
  } catch {
    // Use the fallback when the response is not valid JSON.
  }

  return fallback;
}

async function apiRequest<T>(
  url: string,
  options: RequestInit = {},
): Promise<T> {
  const response = await fetch(url, {
    ...options,
    credentials: "same-origin",
    cache: "no-store",
    headers: {
      Accept: "application/json",
      ...(options.body ? { "Content-Type": "application/json" } : {}),
      ...options.headers,
    },
  });

  if (!response.ok) {
    throw new Error(await getErrorMessage(response));
  }

  return (await response.json()) as T;
}

function inputClassName() {
  return "mt-1 block w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 shadow-sm outline-none transition focus:border-emerald-600 focus:ring-2 focus:ring-emerald-100 disabled:cursor-not-allowed disabled:bg-slate-100";
}

function labelClassName() {
  return "block text-sm font-medium text-slate-700";
}

function buttonClassName(
  variant: "primary" | "secondary" | "danger" = "secondary",
) {
  const base =
    "inline-flex items-center justify-center rounded-lg px-3 py-2 text-sm font-medium transition disabled:cursor-not-allowed disabled:opacity-50";

  if (variant === "primary") {
    return `${base} bg-emerald-700 text-white hover:bg-emerald-800`;
  }

  if (variant === "danger") {
    return `${base} border border-red-200 bg-white text-red-700 hover:bg-red-50`;
  }

  return `${base} border border-slate-300 bg-white text-slate-700 hover:bg-slate-50`;
}

function StatusLabel({ active }: { active: boolean }) {
  return (
    <span
      className={`inline-flex rounded-full px-2.5 py-1 text-xs font-medium ${
        active
          ? "bg-emerald-50 text-emerald-700"
          : "bg-slate-100 text-slate-600"
      }`}
    >
      {active ? "Active" : "Inactive"}
    </span>
  );
}

function Pagination({
  page,
  count,
  onPageChange,
}: {
  page: number;
  count: number;
  onPageChange: (page: number) => void;
}) {
  const totalPages = Math.max(1, Math.ceil(count / PAGE_SIZE));

  return (
    <div className="flex flex-wrap items-center justify-between gap-3 border-t border-slate-200 pt-4">
      <p className="text-sm text-slate-500">
        {count === 0
          ? "No records"
          : `Showing ${(page - 1) * PAGE_SIZE + 1}–${Math.min(
              page * PAGE_SIZE,
              count,
            )} of ${count}`}
      </p>

      <div className="flex items-center gap-2">
        <button
          type="button"
          className={buttonClassName()}
          disabled={page <= 1}
          onClick={() => onPageChange(page - 1)}
        >
          Previous
        </button>
        <span className="px-2 text-sm text-slate-600">
          Page {page} of {totalPages}
        </span>
        <button
          type="button"
          className={buttonClassName()}
          disabled={page >= totalPages}
          onClick={() => onPageChange(page + 1)}
        >
          Next
        </button>
      </div>
    </div>
  );
}

export default function DeliverySettings() {
  const [zones, setZones] = useState<DeliveryZone[]>([]);
  const [locations, setLocations] = useState<DeliveryLocation[]>([]);

  const [zoneCount, setZoneCount] = useState(0);
  const [locationCount, setLocationCount] = useState(0);

  const [zonePage, setZonePage] = useState(1);
  const [locationPage, setLocationPage] = useState(1);

  const [loading, setLoading] = useState(true);
  const [savingZone, setSavingZone] = useState(false);
  const [savingLocation, setSavingLocation] = useState(false);
  const [busyZoneId, setBusyZoneId] = useState<number | null>(null);
  const [busyLocationId, setBusyLocationId] = useState<number | null>(null);

  const [error, setError] = useState("");
  const [success, setSuccess] = useState("");

  const [editingZoneId, setEditingZoneId] = useState<number | null>(null);
  const [zoneForm, setZoneForm] = useState<ZoneForm>(EMPTY_ZONE_FORM);

  const [editingLocationId, setEditingLocationId] = useState<number | null>(
    null,
  );
  const [locationForm, setLocationForm] =
    useState<LocationForm>(EMPTY_LOCATION_FORM);

  const loadData = useCallback(async (signal?: AbortSignal) => {
    setError(""); // Clear any existing errors
    try {
      const [zoneData, locationData] = await Promise.all([
        apiRequest<PaginatedResponse<DeliveryZone>>(
          `/api/admin/delivery/zones/?page=${zonePage}`,
          { signal },
        ),
        apiRequest<PaginatedResponse<DeliveryLocation>>(
          `/api/admin/delivery/locations/?page=${locationPage}`,
          { signal },
        ),
      ]);

      setError("");

      setZones(zoneData.results);
      setZoneCount(zoneData.count);
      setLocations(locationData.results);
      setLocationCount(locationData.count);
    } catch (err) {
      setError(""); // Clear any existing errors
      if (err instanceof Error && err.name === "AbortError") {
        return;
      }

      setError(
        err instanceof Error
          ? err.message
          : "Unable to load delivery settings.",
      );
    } finally {
      if (!signal?.aborted) {
        setLoading(false);
      }
    }
  }, [zonePage, locationPage]);

useEffect(() => {
  const controller = new AbortController();

  void Promise.resolve().then(() => loadData(controller.signal));

  return () => controller.abort();
}, [loadData]);


  function resetZoneForm() {
    setEditingZoneId(null);
    setZoneForm(EMPTY_ZONE_FORM);
  }

  function resetLocationForm() {
    setEditingLocationId(null);
    setLocationForm(EMPTY_LOCATION_FORM);
  }

  function startEditingZone(zone: DeliveryZone) {
    setEditingZoneId(zone.id);
    setZoneForm({
      name: zone.name,
      sort_order: String(zone.sort_order),
    });
    setSuccess("");
    setError("");
  }

  function startEditingLocation(location: DeliveryLocation) {
    setEditingLocationId(location.id);
    setLocationForm({
      zone: String(location.zone),
      name: location.name,
      delivery_fee: location.delivery_fee,
      free_delivery_threshold: location.free_delivery_threshold ?? "",
      sort_order: String(location.sort_order),
    });
    setSuccess("");
    setError("");
  }

  async function handleZoneSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setSavingZone(true);
    setError("");
    setSuccess("");

    const payload = {
      name: zoneForm.name.trim(),
      sort_order: Number(zoneForm.sort_order),
      is_active: editingZoneId
        ? zones.find((zone) => zone.id === editingZoneId)?.is_active ?? true
        : true,
    };

    try {
      if (editingZoneId !== null) {
        await apiRequest<DeliveryZone>(
          `/api/admin/delivery/zones/${editingZoneId}/`,
          {
            method: "PATCH",
            body: JSON.stringify(payload),
          },
        );
        setSuccess("Delivery zone updated successfully.");
      } else {
        await apiRequest<DeliveryZone>("/api/admin/delivery/zones/", {
          method: "POST",
          body: JSON.stringify(payload),
        });
        setSuccess("Delivery zone created successfully.");
        setZonePage(1);
      }

      resetZoneForm();
      await loadData();
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "Unable to save the delivery zone.",
      );
    } finally {
      setSavingZone(false);
    }
  }

  async function toggleZone(zone: DeliveryZone) {
    setBusyZoneId(zone.id);
    setError("");
    setSuccess("");

    try {
      await apiRequest<DeliveryZone>(
        `/api/admin/delivery/zones/${zone.id}/`,
        {
          method: "PATCH",
          body: JSON.stringify({ is_active: !zone.is_active }),
        },
      );

      setSuccess(
        `Delivery zone ${zone.is_active ? "deactivated" : "activated"}.`,
      );
      await loadData();
    } catch (err) {
      setError(
        err instanceof Error
          ? err.message
          : "Unable to update the delivery zone.",
      );
    } finally {
      setBusyZoneId(null);
    }
  }

  async function handleLocationSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setSavingLocation(true);
    setError("");
    setSuccess("");

    const payload = {
      zone: Number(locationForm.zone),
      name: locationForm.name.trim(),
      delivery_fee: locationForm.delivery_fee,
      free_delivery_threshold:
        locationForm.free_delivery_threshold.trim() === ""
          ? null
          : locationForm.free_delivery_threshold.trim(),
      sort_order: Number(locationForm.sort_order),
      is_active: editingLocationId
        ? locations.find((location) => location.id === editingLocationId)
            ?.is_active ?? true
        : true,
    };

    try {
      if (editingLocationId !== null) {
        await apiRequest<DeliveryLocation>(
          `/api/admin/delivery/locations/${editingLocationId}/`,
          {
            method: "PATCH",
            body: JSON.stringify(payload),
          },
        );
        setSuccess("Delivery location updated successfully.");
      } else {
        await apiRequest<DeliveryLocation>(
          "/api/admin/delivery/locations/",
          {
            method: "POST",
            body: JSON.stringify(payload),
          },
        );
        setSuccess("Delivery location created successfully.");
        setLocationPage(1);
      }

      resetLocationForm();
      await loadData();
    } catch (err) {
      setError(
        err instanceof Error
          ? err.message
          : "Unable to save the delivery location.",
      );
    } finally {
      setSavingLocation(false);
    }
  }

  async function toggleLocation(location: DeliveryLocation) {
    setBusyLocationId(location.id);
    setError("");
    setSuccess("");

    try {
      await apiRequest<DeliveryLocation>(
        `/api/admin/delivery/locations/${location.id}/`,
        {
          method: "PATCH",
          body: JSON.stringify({ is_active: !location.is_active }),
        },
      );

      setSuccess(
        `Delivery location ${location.is_active ? "deactivated" : "activated"}.`,
      );
      await loadData();
    } catch (err) {
      setError(
        err instanceof Error
          ? err.message
          : "Unable to update the delivery location.",
      );
    } finally {
      setBusyLocationId(null);
    }
  }

  return (
    <section className="space-y-6">
      <div>
        <h2 className="text-xl font-semibold text-slate-900">
          Delivery settings
        </h2>
        <p className="mt-1 text-sm text-slate-600">
          Configure the areas you deliver to and the fees customers pay at
          checkout. Only active zones and locations are available to customers.
        </p>
      </div>

      {error && (
        <div
          role="alert"
          className="rounded-lg border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-700"
        >
          {error}
        </div>
      )}

      {success && (
        <div
          role="status"
          className="rounded-lg border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm text-emerald-800"
        >
          {success}
        </div>
      )}

      {loading && zones.length === 0 && locations.length === 0 ? (
        <div className="rounded-xl border border-slate-200 bg-white p-6 text-sm text-slate-500">
          Loading delivery settings…
        </div>
      ) : (
        <>
          {/* Delivery zones */}
          <section className="space-y-5 rounded-xl border border-slate-200 bg-white p-5 shadow-sm sm:p-6">
            <div>
              <h3 className="text-lg font-semibold text-slate-900">
                Delivery zones
              </h3>
              <p className="mt-1 text-sm text-slate-600">
                Group delivery locations into manageable areas, such as
                counties, towns or service regions.
              </p>
            </div>

            <form
              onSubmit={handleZoneSubmit}
              className="grid grid-cols-1 gap-4 rounded-lg bg-slate-50 p-4 sm:grid-cols-[minmax(0,1fr)_140px_auto] sm:items-end"
            >
              <div>
                <label className={labelClassName()} htmlFor="delivery-zone-name">
                  Zone name
                </label>
                <input
                  id="delivery-zone-name"
                  className={inputClassName()}
                  value={zoneForm.name}
                  onChange={(event) =>
                    setZoneForm((current) => ({
                      ...current,
                      name: event.target.value,
                    }))
                  }
                  placeholder="e.g. Kiambu County"
                  maxLength={120}
                  required
                />
              </div>

              <div>
                <label
                  className={labelClassName()}
                  htmlFor="delivery-zone-order"
                >
                  Display order
                </label>
                <input
                  id="delivery-zone-order"
                  className={inputClassName()}
                  type="number"
                  min="0"
                  step="1"
                  value={zoneForm.sort_order}
                  onChange={(event) =>
                    setZoneForm((current) => ({
                      ...current,
                      sort_order: event.target.value,
                    }))
                  }
                  required
                />
              </div>

              <div className="flex gap-2">
                <button
                  type="submit"
                  className={buttonClassName("primary")}
                  disabled={savingZone}
                >
                  {savingZone
                    ? "Saving…"
                    : editingZoneId !== null
                      ? "Save changes"
                      : "Add zone"}
                </button>
                {editingZoneId !== null && (
                  <button
                    type="button"
                    className={buttonClassName()}
                    onClick={resetZoneForm}
                    disabled={savingZone}
                  >
                    Cancel
                  </button>
                )}
              </div>
            </form>

            {zones.length === 0 ? (
              <p className="rounded-lg border border-dashed border-slate-300 p-5 text-center text-sm text-slate-500">
                No delivery zones have been configured yet.
              </p>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full min-w-[620px] text-left text-sm">
                  <thead>
                    <tr className="border-b border-slate-200 text-xs uppercase tracking-wide text-slate-500">
                      <th className="px-3 py-3 font-medium">Zone</th>
                      <th className="px-3 py-3 font-medium">Order</th>
                      <th className="px-3 py-3 font-medium">Status</th>
                      <th className="px-3 py-3 text-right font-medium">
                        Actions
                      </th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {zones.map((zone) => (
                      <tr key={zone.id}>
                        <td className="px-3 py-4 font-medium text-slate-900">
                          {zone.name}
                        </td>
                        <td className="px-3 py-4 text-slate-600">
                          {zone.sort_order}
                        </td>
                        <td className="px-3 py-4">
                          <StatusLabel active={zone.is_active} />
                        </td>
                        <td className="px-3 py-4">
                          <div className="flex justify-end gap-2">
                            <button
                              type="button"
                              className={buttonClassName()}
                              onClick={() => startEditingZone(zone)}
                            >
                              Edit
                            </button>
                            <button
                              type="button"
                              className={buttonClassName(
                                zone.is_active ? "danger" : "secondary",
                              )}
                              disabled={busyZoneId === zone.id}
                              onClick={() => void toggleZone(zone)}
                            >
                              {busyZoneId === zone.id
                                ? "Updating…"
                                : zone.is_active
                                  ? "Deactivate"
                                  : "Activate"}
                            </button>
                          </div>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}

            <Pagination
              page={zonePage}
              count={zoneCount}
              onPageChange={setZonePage}
            />
          </section>

          {/* Delivery locations */}
          <section className="space-y-5 rounded-xl border border-slate-200 bg-white p-5 shadow-sm sm:p-6">
            <div>
              <h3 className="text-lg font-semibold text-slate-900">
                Delivery locations and fees
              </h3>
              <p className="mt-1 text-sm text-slate-600">
                Set the delivery fee for each location. A free-delivery
                threshold is optional and is based on the product subtotal.
              </p>
            </div>

            {zones.length === 0 ? (
              <p className="rounded-lg border border-amber-200 bg-amber-50 p-4 text-sm text-amber-800">
                Create a delivery zone before adding delivery locations.
              </p>
            ) : (
              <form
                onSubmit={handleLocationSubmit}
                className="grid grid-cols-1 gap-4 rounded-lg bg-slate-50 p-4 sm:grid-cols-2 lg:grid-cols-3"
              >
                <div>
                  <label
                    className={labelClassName()}
                    htmlFor="delivery-location-zone"
                  >
                    Delivery zone
                  </label>
                  <select
                    id="delivery-location-zone"
                    className={inputClassName()}
                    value={locationForm.zone}
                    onChange={(event) =>
                      setLocationForm((current) => ({
                        ...current,
                        zone: event.target.value,
                      }))
                    }
                    required
                  >
                    <option value="">Select a zone</option>
                    {zones.map((zone) => (
                      <option
                        key={zone.id}
                        value={zone.id}
                        disabled={!zone.is_active}
                      >
                        {zone.name}
                        {!zone.is_active ? " (Inactive)" : ""}
                      </option>
                    ))}
                  </select>
                </div>

                <div>
                  <label
                    className={labelClassName()}
                    htmlFor="delivery-location-name"
                  >
                    Location name
                  </label>
                  <input
                    id="delivery-location-name"
                    className={inputClassName()}
                    value={locationForm.name}
                    onChange={(event) =>
                      setLocationForm((current) => ({
                        ...current,
                        name: event.target.value,
                      }))
                    }
                    placeholder="e.g. Juja"
                    maxLength={120}
                    required
                  />
                </div>

                <div>
                  <label
                    className={labelClassName()}
                    htmlFor="delivery-location-fee"
                  >
                    Delivery fee (KES)
                  </label>
                  <input
                    id="delivery-location-fee"
                    className={inputClassName()}
                    type="number"
                    min="0"
                    step="0.01"
                    value={locationForm.delivery_fee}
                    onChange={(event) =>
                      setLocationForm((current) => ({
                        ...current,
                        delivery_fee: event.target.value,
                      }))
                    }
                    placeholder="0.00"
                    required
                  />
                </div>

                <div>
                  <label
                    className={labelClassName()}
                    htmlFor="delivery-location-threshold"
                  >
                    Free-delivery threshold (KES)
                  </label>
                  <input
                    id="delivery-location-threshold"
                    className={inputClassName()}
                    type="number"
                    min="0"
                    step="0.01"
                    value={locationForm.free_delivery_threshold}
                    onChange={(event) =>
                      setLocationForm((current) => ({
                        ...current,
                        free_delivery_threshold: event.target.value,
                      }))
                    }
                    placeholder="Leave blank to disable"
                  />
                  <p className="mt-1 text-xs text-slate-500">
                    Optional. Leave blank when free delivery is not offered.
                  </p>
                </div>

                <div>
                  <label
                    className={labelClassName()}
                    htmlFor="delivery-location-order"
                  >
                    Display order
                  </label>
                  <input
                    id="delivery-location-order"
                    className={inputClassName()}
                    type="number"
                    min="0"
                    step="1"
                    value={locationForm.sort_order}
                    onChange={(event) =>
                      setLocationForm((current) => ({
                        ...current,
                        sort_order: event.target.value,
                      }))
                    }
                    required
                  />
                </div>

                <div className="flex flex-wrap items-end gap-2">
                  <button
                    type="submit"
                    className={buttonClassName("primary")}
                    disabled={savingLocation}
                  >
                    {savingLocation
                      ? "Saving…"
                      : editingLocationId !== null
                        ? "Save changes"
                        : "Add location"}
                  </button>
                  {editingLocationId !== null && (
                    <button
                      type="button"
                      className={buttonClassName()}
                      onClick={resetLocationForm}
                      disabled={savingLocation}
                    >
                      Cancel
                    </button>
                  )}
                </div>
              </form>
            )}

            {locations.length === 0 ? (
              <p className="rounded-lg border border-dashed border-slate-300 p-5 text-center text-sm text-slate-500">
                No delivery locations have been configured yet.
              </p>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full min-w-[850px] text-left text-sm">
                  <thead>
                    <tr className="border-b border-slate-200 text-xs uppercase tracking-wide text-slate-500">
                      <th className="px-3 py-3 font-medium">Location</th>
                      <th className="px-3 py-3 font-medium">Zone</th>
                      <th className="px-3 py-3 font-medium">Delivery fee</th>
                      <th className="px-3 py-3 font-medium">
                        Free-delivery threshold
                      </th>
                      <th className="px-3 py-3 font-medium">Status</th>
                      <th className="px-3 py-3 text-right font-medium">
                        Actions
                      </th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {locations.map((location) => (
                      <tr key={location.id}>
                        <td className="px-3 py-4 font-medium text-slate-900">
                          {location.name}
                        </td>
                        <td className="px-3 py-4 text-slate-600">
                          {location.zone_name}
                        </td>
                        <td className="px-3 py-4 tabular-nums text-slate-700">
                          KES {location.delivery_fee}
                        </td>
                        <td className="px-3 py-4 tabular-nums text-slate-600">
                          {location.free_delivery_threshold
                            ? `KES ${location.free_delivery_threshold}`
                            : "Not offered"}
                        </td>
                        <td className="px-3 py-4">
                          <StatusLabel active={location.is_active} />
                        </td>
                        <td className="px-3 py-4">
                          <div className="flex justify-end gap-2">
                            <button
                              type="button"
                              className={buttonClassName()}
                              onClick={() => startEditingLocation(location)}
                            >
                              Edit
                            </button>
                            <button
                              type="button"
                              className={buttonClassName(
                                location.is_active ? "danger" : "secondary",
                              )}
                              disabled={busyLocationId === location.id}
                              onClick={() => void toggleLocation(location)}
                            >
                              {busyLocationId === location.id
                                ? "Updating…"
                                : location.is_active
                                  ? "Deactivate"
                                  : "Activate"}
                            </button>
                          </div>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}

            <Pagination
              page={locationPage}
              count={locationCount}
              onPageChange={setLocationPage}
            />
          </section>
        </>
      )}
    </section>
  );
}
