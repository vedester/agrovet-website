


import { NextResponse } from "next/server";
import { z } from "zod";

import {
  createAdminDeliveryLocation,
  getAdminDeliveryLocations,
} from "@/lib/api/admin-delivery";
import {
  deliveryErrorResponse,
  getDeliveryApiError,
  isSameOrigin,
  readJsonBody,
} from "@/lib/api/admin-delivery-proxy";

const pageSchema = z.coerce.number().int().min(1);

const createLocationSchema = z.object({
  zone: z.number().int().positive(),
  name: z.string().trim().min(1).max(120),
  delivery_fee: z.string().regex(/^\d{1,10}(\.\d{1,2})?$/),
  free_delivery_threshold: z
    .string()
    .regex(/^\d{1,10}(\.\d{1,2})?$/)
    .nullable(),
  is_active: z.boolean(),
  sort_order: z.number().int().min(0),
});

export async function GET(request: Request) {
  const url = new URL(request.url);
  const parsedPage = pageSchema.safeParse(
    url.searchParams.get("page") ?? "1",
  );

  if (!parsedPage.success) {
    return deliveryErrorResponse("Invalid delivery location page.", 400);
  }

  try {
    const result = await getAdminDeliveryLocations(parsedPage.data);

    return NextResponse.json(result, {
      headers: { "Cache-Control": "no-store" },
    });
  } catch (error) {
    const result = getDeliveryApiError(error, "load delivery locations");
    return deliveryErrorResponse(result.message, result.status);
  }
}

export async function POST(request: Request) {
  if (!isSameOrigin(request)) {
    return deliveryErrorResponse("Invalid request origin.", 403);
  }

  const parsed = await readJsonBody(request);

  if ("response" in parsed) {
    return parsed.response;
  }

  const validation = createLocationSchema.safeParse(parsed.body);

  if (!validation.success) {
    return deliveryErrorResponse(
      "The supplied delivery location details are invalid.",
      400,
    );
  }

  try {
    const location = await createAdminDeliveryLocation(validation.data);

    return NextResponse.json(location, {
      status: 201,
      headers: { "Cache-Control": "no-store" },
    });
  } catch (error) {
    const result = getDeliveryApiError(error, "create delivery location");
    return deliveryErrorResponse(result.message, result.status);
  }
}
