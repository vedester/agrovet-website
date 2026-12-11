import { NextResponse } from "next/server";
import { z } from "zod";

import {
  errorResponse,
  forwardBackendResponse,
  getBackendOrderUrl,
  getOrderAccessToken,
  isValidOrderReference,
} from "@/lib/api/shop-order-proxy";

const paymentSchema = z
  .object({
    phone_number: z.string().trim().min(1).max(30),
  })
  .strict();

type RouteContext = {
  params: Promise<{ reference: string }>;
};

export async function POST(request: Request, context: RouteContext) {
  const origin = request.headers.get("origin");

  if (!origin || origin !== new URL(request.url).origin) {
    return errorResponse("Invalid request origin.", 403);
  }

  if (!request.headers.get("content-type")?.includes("application/json")) {
    return errorResponse("Content-Type must be application/json.", 415);
  }

  const { reference } = await context.params;

  if (!isValidOrderReference(reference)) {
    return errorResponse("Order not found.", 404);
  }

  const token = await getOrderAccessToken(reference);

  if (!token) {
    return errorResponse("Order not found.", 404);
  }

  let body: unknown;

  try {
    body = await request.json();
  } catch {
    return errorResponse("Invalid JSON request body.", 400);
  }

  const parsed = paymentSchema.safeParse(body);

  if (!parsed.success) {
    return NextResponse.json(
      {
        detail: "Enter a valid M-Pesa phone number.",
        errors: parsed.error.flatten().fieldErrors,
      },
      {
        status: 400,
        headers: { "Cache-Control": "no-store" },
      },
    );
  }

  try {
    const response = await fetch(
      getBackendOrderUrl(reference, "mpesa/"),
      {
        method: "POST",
        headers: {
          Accept: "application/json",
          "Content-Type": "application/json",
          "X-Order-Payment-Token": token,
        },
        body: JSON.stringify(parsed.data),
        cache: "no-store",
        signal: AbortSignal.timeout(20_000),
      },
    );

    return forwardBackendResponse(response);
  } catch {
    return errorResponse(
      "We could not confirm the M-Pesa request response. Check your order payment status before trying again.",
      503,
    );
  }
}
