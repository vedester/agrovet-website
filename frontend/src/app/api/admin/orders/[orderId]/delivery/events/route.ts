import { NextResponse } from "next/server";
import { z } from "zod";

import { createAdminOrderDeliveryEvent } from "@/lib/api/admin-orders";
import {
  getOrderId,
  getOrdersApiError,
  isSameOrigin,
  ordersErrorResponse,
  readOrdersJsonBody,
} from "@/lib/api/admin-orders-proxy";

type RouteContext = {
  params: Promise<{ orderId: string }>;
};

const deliveryEventSchema = z.object({
  event_type: z.enum([
    "preparing",
    "dispatched",
    "arrived_at_destination",
    "ready_for_collection",
    "delivered",
    "collected",
  ]),
  message: z.string().trim().min(1).max(1000),
});

export async function POST(request: Request, context: RouteContext) {
  if (!isSameOrigin(request)) {
    return ordersErrorResponse("Invalid request origin.", 403);
  }

  const orderId = await getOrderId(context);

  if (orderId === null) {
    return ordersErrorResponse("Invalid order ID.", 400);
  }

  const parsed = await readOrdersJsonBody(request);

  if ("response" in parsed) {
    return parsed.response;
  }

  const validation = deliveryEventSchema.safeParse(parsed.body);

  if (!validation.success) {
    return ordersErrorResponse(
      "The supplied delivery milestone is invalid.",
      400,
    );
  }

  try {
    const result = await createAdminOrderDeliveryEvent(
      orderId,
      validation.data,
    );

    return NextResponse.json(result, {
      status: 201,
      headers: { "Cache-Control": "no-store" },
    });
  } catch (error) {
    const result = getOrdersApiError(error, "delivery milestone");
    return ordersErrorResponse(result.message, result.status);
  }
}
