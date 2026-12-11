

import "server-only";

import { z } from "zod";

import { getBackendOrigin } from "@/config/backend";
import { withAdminAccessToken } from "@/lib/api/admin-session";
import { ApiError } from "@/lib/api/errors";

const DELIVERY_PATH = "/api/v1/admin/site/delivery/";
const TIMEOUT_MS = 8_000;

// -----------------------------------------------------------------------------
// Response schemas
// -----------------------------------------------------------------------------

export const deliveryZoneSchema = z.object({
  id: z.number(),
  name: z.string(),
  is_active: z.boolean(),
  sort_order: z.number(),
  created_at: z.string(),
  updated_at: z.string(),
});

export const deliveryZonePageSchema = z.object({
  count: z.number(),
  next: z.string().nullable(),
  previous: z.string().nullable(),
  results: z.array(deliveryZoneSchema),
});

export const deliveryLocationSchema = z.object({
  id: z.number(),
  zone: z.number(),
  zone_name: z.string(),
  name: z.string(),
  delivery_fee: z.string(),
  free_delivery_threshold: z.string().nullable(),
  is_active: z.boolean(),
  sort_order: z.number(),
  created_at: z.string(),
  updated_at: z.string(),
});

export const deliveryLocationPageSchema = z.object({
  count: z.number(),
  next: z.string().nullable(),
  previous: z.string().nullable(),
  results: z.array(deliveryLocationSchema),
});

// -----------------------------------------------------------------------------
// Types
// -----------------------------------------------------------------------------

export type DeliveryZone = z.infer<typeof deliveryZoneSchema>;
export type DeliveryZonePage = z.infer<typeof deliveryZonePageSchema>;
export type DeliveryLocation = z.infer<typeof deliveryLocationSchema>;
export type DeliveryLocationPage = z.infer<
  typeof deliveryLocationPageSchema
>;

export type DeliveryZoneInput = {
  name: string;
  is_active: boolean;
  sort_order: number;
};

export type DeliveryLocationInput = {
  zone: number;
  name: string;
  delivery_fee: string;
  free_delivery_threshold: string | null;
  is_active: boolean;
  sort_order: number;
};

// -----------------------------------------------------------------------------
// Backend request helper
// -----------------------------------------------------------------------------

async function requestDeliveryBackend<T>(
  path: string,
  accessToken: string,
  schema: z.ZodType<T>,
  params: Record<string, string | number | undefined> = {},
  options: {
    method?: "GET" | "POST" | "PATCH";
    body?: unknown;
  } = {},
): Promise<T> {
  const url = new URL(path, getBackendOrigin());
  for (const [key, value] of Object.entries(params)) {
    if (value !== undefined && value !== "") {
      url.searchParams.set(key, String(value));
    }
  }


  let response: Response;

  try {
    response = await fetch(url, {
      method: options.method ?? "GET",
      headers: {
        Accept: "application/json",
        Authorization: `Bearer ${accessToken}`,
        ...(options.body !== undefined
          ? { "Content-Type": "application/json" }
          : {}),
      },
      body:
        options.body === undefined
          ? undefined
          : JSON.stringify(options.body),
      cache: "no-store",
      signal: AbortSignal.timeout(TIMEOUT_MS),
    });
  } catch (cause) {
    throw new ApiError(
      "unreachable",
      path,
      "The delivery service could not be reached.",
      { cause },
    );
  }

  if (!response.ok) {
    const responseBody = await response.text();

    throw new ApiError(
      "http",
      path,
      "The delivery request was rejected.",
      {
        status: response.status,
        responseBody,
      },
    );
  }

  let payload: unknown;

  try {
    payload = await response.json();
  } catch (cause) {
    throw new ApiError(
      "bad_response",
      path,
      "The delivery service returned invalid JSON.",
      { cause },
    );
  }

  const result = schema.safeParse(payload);

  if (!result.success) {
    console.error(
      "Delivery response schema validation failed:",
      JSON.stringify(result.error.issues, null, 2),
    );

    throw new ApiError(
      "bad_response",
      path,
      "The delivery service returned an unexpected response.",
    );
  }

  return result.data;
}

// -----------------------------------------------------------------------------
// Delivery zones
// -----------------------------------------------------------------------------

export async function getAdminDeliveryZones(
  page = 1,
): Promise<DeliveryZonePage> {
  const path = `${DELIVERY_PATH}zones/`;

  return withAdminAccessToken(path, (accessToken) =>
    requestDeliveryBackend(
      path,
      accessToken,
      deliveryZonePageSchema,
      {page},
      {
        method: "GET",
      },
    ).then((result) => result),
  );
}

export async function createAdminDeliveryZone(
  input: DeliveryZoneInput,
): Promise<DeliveryZone> {
  const path = `${DELIVERY_PATH}zones/`;

  return withAdminAccessToken(path, (accessToken) =>
    requestDeliveryBackend(
      path,
      accessToken,
      deliveryZoneSchema,
      {},
      {
        method: "POST",
        body: input,
      },
    ),
  );
}

export async function updateAdminDeliveryZone(
  zoneId: number,
  input: Partial<DeliveryZoneInput>,
): Promise<DeliveryZone> {
  const path = `${DELIVERY_PATH}zones/${zoneId}/`;

  return withAdminAccessToken(path, (accessToken) =>
    requestDeliveryBackend(
      path,
      accessToken,
      deliveryZoneSchema,
      {},
      {
        method: "PATCH",
        body: input,
      },
    ),
  );
}

// -----------------------------------------------------------------------------
// Delivery locations
// -----------------------------------------------------------------------------

export async function getAdminDeliveryLocations(
  page = 1,
): Promise<DeliveryLocationPage> {
  const path = `${DELIVERY_PATH}locations/`;

  return withAdminAccessToken(path, (accessToken) =>
    requestDeliveryBackend(
      path,
      accessToken,
      deliveryLocationPageSchema,
        {page},
      {
        method: "GET",
      },
    ).then((result) => result),
  );
}

export async function createAdminDeliveryLocation(
  input: DeliveryLocationInput,
): Promise<DeliveryLocation> {
  const path = `${DELIVERY_PATH}locations/`;

  return withAdminAccessToken(path, (accessToken) =>
    requestDeliveryBackend(
      path,
      accessToken,
      deliveryLocationSchema,
      {},
      {
        method: "POST",
        body: input,
      },
    ),
  );
}

export async function updateAdminDeliveryLocation(
  locationId: number,
  input: Partial<DeliveryLocationInput>,
): Promise<DeliveryLocation> {
  const path = `${DELIVERY_PATH}locations/${locationId}/`;

  return withAdminAccessToken(path, (accessToken) =>
    requestDeliveryBackend(
      path,
      accessToken,
      deliveryLocationSchema,
      {},
      {
        method: "PATCH",
        body: input,
      },
    ),
  );
}
