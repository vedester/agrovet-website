


import { NextResponse } from "next/server";
import { z } from "zod";

import { updateAdminDeliveryLocation } from "@/lib/api/admin-delivery";
import {
  deliveryErrorResponse,
  getDeliveryApiError,
  getDeliveryResourceId,
  isSameOrigin,
  readJsonBody,
} from "@/lib/api/admin-delivery-proxy";

const updateLocationSchema = z
  .object({
    zone: z.number().int().positive().optional(),
    name: z.string().trim().min(1).max(120).optional(),
    delivery_fee: z.string().regex(/^\d{1,10}(\.\d{1,2})?$/).optional(),
    free_delivery_threshold: z
      .string()
      .regex(/^\d{1,10}(\.\d{1,2})?$/)
      .nullable()
      .optional(),
    is_active: z.boolean().optional(),
    sort_order: z.number().int().min(0).optional(),
  })
  .refine((value) => Object.keys(value).length > 0, {
    message: "At least one field must be provided.",
  });

type RouteContext = {
  params: Promise<{ locationId: string }>;
};

export async function PATCH(request: Request, context: RouteContext) {
  if (!isSameOrigin(request)) {
    return deliveryErrorResponse("Invalid request origin.", 403);
  }

  const locationId = await getDeliveryResourceId(
    context,
    "locationId",
  );

  if (locationId === null) {
    return deliveryErrorResponse("Invalid delivery location ID.", 400);
  }

  const parsed = await readJsonBody(request);

  if ("response" in parsed) {
    return parsed.response;
  }

  const validation = updateLocationSchema.safeParse(parsed.body);

  if (!validation.success) {
    return deliveryErrorResponse(
      "The supplied delivery location changes are invalid.",
      400,
    );
  }

  try {
    const location = await updateAdminDeliveryLocation(
      locationId,
      validation.data,
    );

    return NextResponse.json(location, {
      headers: { "Cache-Control": "no-store" },
    });
  } catch (error) {
    const result = getDeliveryApiError(error, "update delivery location");
    return deliveryErrorResponse(result.message, result.status);
  }
}
