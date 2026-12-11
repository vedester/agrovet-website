
import { NextResponse } from "next/server";
import { z } from "zod";

import { getBackendOrigin } from "@/config/backend";

const orderSchema = z
  .object({
    customer_name: z.string().trim().min(1).max(200),
    customer_email: z
      .string()
      .trim()
      .max(254)
      .email()
      .or(z.literal(""))
      .optional(),
    customer_phone: z.string().trim().min(1).max(30),

    fulfilment_method: z.enum(["delivery", "collection"]),
    delivery_location_id: z.number().int().positive().optional(),
    delivery_address: z.string().trim().max(2000).optional(),
    delivery_instructions: z.string().max(2000).optional(),

    payment_method: z.literal("mpesa"),
    payment_timing: z.enum(["upfront", "on_delivery"]),
    items: z
      .array(
        z
          .object({
            product_id: z.number().int().positive(),
            quantity: z.number().int().min(1).max(10000),
          })
          .strict(),
      )
      .min(1)
      .max(100),
  })
  .strict()
  .superRefine((order, context) => {
    if (order.fulfilment_method === "delivery") {
      if (order.delivery_location_id === undefined) {
        context.addIssue({
          code: "custom",
          path: ["delivery_location_id"],
          message: "Select a delivery location.",
        });
      }

      if (!order.delivery_address?.trim()) {
        context.addIssue({
          code: "custom",
          path: ["delivery_address"],
          message: "Enter your delivery address or landmark.",
        });
      }
    }

    if (order.fulfilment_method === "collection") {
      if (order.delivery_location_id !== undefined) {
        context.addIssue({
          code: "custom",
          path: ["delivery_location_id"],
          message: "A delivery location is not required for collection.",
        });
      }

      if (order.delivery_address?.trim()) {
        context.addIssue({
          code: "custom",
          path: ["delivery_address"],
          message: "A delivery address is not required for collection.",
        });
      }
    }
  });

const idempotencyKeySchema = z.string().uuid();

function errorResponse(message: string, status: number) {
  return NextResponse.json(
    { detail: message },
    {
      status,
      headers: { "Cache-Control": "no-store" },
    },
  );
}

export async function POST(request: Request) {
  const origin = request.headers.get("origin");

  if (!origin || origin !== new URL(request.url).origin) {
    return errorResponse("Invalid request origin.", 403);
  }

  if (!request.headers.get("content-type")?.includes("application/json")) {
    return errorResponse("Content-Type must be application/json.", 415);
  }

  const rawIdempotencyKey = request.headers.get("Idempotency-Key");
  const parsedKey = idempotencyKeySchema.safeParse(rawIdempotencyKey);

  if (!parsedKey.success) {
    return errorResponse(
      "A valid checkout idempotency key is required. Please refresh checkout and try again.",
      400,
    );
  }

  let body: unknown;

  try {
    body = await request.json();
  } catch {
    return errorResponse("Invalid JSON request body.", 400);
  }

  const parsed = orderSchema.safeParse(body);

  if (!parsed.success) {
    return NextResponse.json(
      {
        detail: "Please check the order details and try again.",
        errors: parsed.error.flatten().fieldErrors,
      },
      {
        status: 400,
        headers: { "Cache-Control": "no-store" },
      },
    );
  }

  try {
    const backendUrl = new URL("/api/v1/orders/", getBackendOrigin());

    const response = await fetch(backendUrl, {
      method: "POST",
      headers: {
        Accept: "application/json",
        "Content-Type": "application/json",
        "Idempotency-Key": parsedKey.data,
      },
      body: JSON.stringify(parsed.data),
      cache: "no-store",
      signal: AbortSignal.timeout(12_000),
    });

    const responseText = await response.text();

    let payload: unknown;

    try {
      payload = JSON.parse(responseText);
    } catch {
      return errorResponse(
        "The order service returned an invalid response. Please retry using the same checkout.",
        502,
      );
    }

    if (response.ok) {
      if (!payload || typeof payload !== "object") {
        return errorResponse(
          "The order service returned an incomplete response.",
          502,
        );
      }

      const responseData = payload as Record<string, unknown>;
      const order = responseData.order;

      if (
        typeof responseData.payment_access_token !== "string" ||
        responseData.payment_access_token.length < 40 ||
        !order ||
        typeof order !== "object" ||
        !("reference" in order) ||
        typeof order.reference !== "string" ||
        !/^AGV-[A-F0-9]{12}$/i.test(order.reference)
      ) {
        return errorResponse(
          "The order service returned an incomplete response.",
          502,
        );
      }

      const paymentAccessToken = responseData.payment_access_token;
      const orderReference = order.reference;

      // Never expose the guest order-access token to browser JavaScript.
      delete responseData.payment_access_token;

      const nextResponse = NextResponse.json(responseData, {
        status: response.status,
        headers: { "Cache-Control": "no-store" },
      });

      nextResponse.cookies.set({
        name: `order_access_${orderReference}`,
        value: paymentAccessToken,
        httpOnly: true,
        secure: process.env.NODE_ENV === "production",
        sameSite: "lax",
        path: `/api/shop/orders/${orderReference}`,
        maxAge: 60 * 60 * 24 * 30,
      });

      return nextResponse;
    }

    return NextResponse.json(payload, {
      status: response.status,
      headers: { "Cache-Control": "no-store" },
    });
  } catch {
    return errorResponse(
      "We could not confirm whether your order was received. Retry the same checkout; do not start a new order.",
      503,
    );
  }
}
