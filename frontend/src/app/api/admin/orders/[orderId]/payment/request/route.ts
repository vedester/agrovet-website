import { NextResponse } from "next/server";
import { z } from "zod";

import { requestAdminDeliveryMpesaPayment } from "@/lib/api/admin-orders";
import {
  getOrderId,
  getOrdersApiError,
  isSameOrigin,
  ordersErrorResponse,
  readOrdersJsonBody,
} from "@/lib/api/admin-orders-proxy";

type RouteContext = { params: Promise<{ orderId: string }> };
const emptyBodySchema = z.object({}).strict();

export async function POST(request: Request, context: RouteContext) {
  if (!isSameOrigin(request)) {
    return ordersErrorResponse("Invalid request origin.", 403);
  }

  const orderId = await getOrderId(context);
  if (orderId === null) {
    return ordersErrorResponse("Invalid order ID.", 400);
  }

  const parsed = await readOrdersJsonBody(request);
  if ("response" in parsed) return parsed.response;

  const validation = emptyBodySchema.safeParse(parsed.body);
  if (!validation.success) {
    return ordersErrorResponse(
      "This payment action does not accept payment details from the browser.",
      400,
    );
  }

  try {
    const result = await requestAdminDeliveryMpesaPayment(orderId);
    return NextResponse.json(result, {
      status: 200,
      headers: { "Cache-Control": "no-store" },
    });
  } catch (error) {
    const result = getOrdersApiError(error, "request M-Pesa payment");
    return ordersErrorResponse(result.message, result.status);
  }
}
