import { NextResponse } from "next/server";
import { z } from "zod";

import { updateAdminOrderDelivery } from "@/lib/api/admin-orders";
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

const deliveryUpdateSchema = z.object({
  delivery_speed: z.enum(["standard", "express"]).or(z.literal("")),
  estimated_delivery_start: z.string().date().nullable(),
  estimated_delivery_end: z.string().date().nullable(),
});

export async function PATCH(request: Request, context: RouteContext) {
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

  const validation = deliveryUpdateSchema.safeParse(parsed.body);

  if (!validation.success) {
    return ordersErrorResponse(
      "The supplied delivery details are invalid.",
      400,
    );
  }

  try {
    const result = await updateAdminOrderDelivery(orderId, validation.data);

    return NextResponse.json(result, {
      status: 200,
      headers: { "Cache-Control": "no-store" },
    });
  } catch (error) {
    const result = getOrdersApiError(error, "delivery update");
    return ordersErrorResponse(result.message, result.status);
  }
}
