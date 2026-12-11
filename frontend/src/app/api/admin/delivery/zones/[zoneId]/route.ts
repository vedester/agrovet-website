


import { NextResponse } from "next/server";
import { z } from "zod";

import { updateAdminDeliveryZone } from "@/lib/api/admin-delivery";
import {
  deliveryErrorResponse,
  getDeliveryApiError,
  getDeliveryResourceId,
  isSameOrigin,
  readJsonBody,
} from "@/lib/api/admin-delivery-proxy";

const updateZoneSchema = z
  .object({
    name: z.string().trim().min(1).max(120).optional(),
    is_active: z.boolean().optional(),
    sort_order: z.number().int().min(0).optional(),
  })
  .refine((value) => Object.keys(value).length > 0, {
    message: "At least one field must be provided.",
  });

type RouteContext = {
  params: Promise<{ zoneId: string }>;
};

export async function PATCH(request: Request, context: RouteContext) {
  if (!isSameOrigin(request)) {
    return deliveryErrorResponse("Invalid request origin.", 403);
  }

  const zoneId = await getDeliveryResourceId(context, "zoneId");

  if (zoneId === null) {
    return deliveryErrorResponse("Invalid delivery zone ID.", 400);
  }

  const parsed = await readJsonBody(request);

  if ("response" in parsed) {
    return parsed.response;
  }

  const validation = updateZoneSchema.safeParse(parsed.body);

  if (!validation.success) {
    return deliveryErrorResponse(
      "The supplied delivery zone changes are invalid.",
      400,
    );
  }

  try {
    const zone = await updateAdminDeliveryZone(zoneId, validation.data);

    return NextResponse.json(zone, {
      headers: { "Cache-Control": "no-store" },
    });
  } catch (error) {
    const result = getDeliveryApiError(error, "update delivery zone");
    return deliveryErrorResponse(result.message, result.status);
  }
}
