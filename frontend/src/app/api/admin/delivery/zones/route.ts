


import { NextResponse } from "next/server";
import { z } from "zod";

import {
  createAdminDeliveryZone,
  getAdminDeliveryZones,
} from "@/lib/api/admin-delivery";
import {
  deliveryErrorResponse,
  getDeliveryApiError,
  isSameOrigin,
  readJsonBody,
} from "@/lib/api/admin-delivery-proxy";

const pageSchema = z.coerce.number().int().min(1);

const createZoneSchema = z.object({
  name: z.string().trim().min(1).max(120),
  is_active: z.boolean(),
  sort_order: z.number().int().min(0),
});

export async function GET(request: Request) {
  const url = new URL(request.url);
  const parsedPage = pageSchema.safeParse(
    url.searchParams.get("page") ?? "1",
  );

  if (!parsedPage.success) {
    return deliveryErrorResponse("Invalid delivery zone page.", 400);
  }

  try {
    const result = await getAdminDeliveryZones(parsedPage.data);

    return NextResponse.json(result, {
      headers: { "Cache-Control": "no-store" },
    });
  } catch (error) {
    const result = getDeliveryApiError(error, "load delivery zones");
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

  const validation = createZoneSchema.safeParse(parsed.body);

  if (!validation.success) {
    return deliveryErrorResponse(
      "The supplied delivery zone details are invalid.",
      400,
    );
  }

  try {
    const zone = await createAdminDeliveryZone(validation.data);

    return NextResponse.json(zone, {
      status: 201,
      headers: { "Cache-Control": "no-store" },
    });
  } catch (error) {
    const result = getDeliveryApiError(error, "create delivery zone");
    return deliveryErrorResponse(result.message, result.status);
  }
}
