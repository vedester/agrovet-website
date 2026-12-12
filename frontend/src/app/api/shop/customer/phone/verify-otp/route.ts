import { NextResponse } from "next/server";
import { z } from "zod";

import {
  CUSTOMER_PHONE_SESSION_COOKIE,
  customerErrorResponse,
  getCustomerBackendUrl,
  isSameOriginRequest,
} from "@/lib/api/shop-customer-proxy";

const verifySchema = z
  .object({
    phone_number: z.string().trim().min(7).max(30),
    email: z.string().trim().min(1).max(254).email(),
    code: z.string().regex(/^\d{6}$/),
  })
  .strict();

export async function POST(request: Request) {
  if (!isSameOriginRequest(request)) {
    return customerErrorResponse("Invalid request origin.", 403);
  }

  if (!request.headers.get("content-type")?.includes("application/json")) {
    return customerErrorResponse(
      "Content-Type must be application/json.",
      415,
    );
  }

  let body: unknown;

  try {
    body = await request.json();
  } catch {
    return customerErrorResponse("Invalid JSON request body.", 400);
  }

  const parsed = verifySchema.safeParse(body);

  if (!parsed.success) {
    return customerErrorResponse(
      "Enter a valid phone number, email address, and six-digit verification code.",
      400,
    );
  }

  try {
    const response = await fetch(
      getCustomerBackendUrl("/api/v1/auth/customer/phone/verify-otp/"),
      {
        method: "POST",
        headers: {
          Accept: "application/json",
          "Content-Type": "application/json",
        },
        body: JSON.stringify(parsed.data),
        cache: "no-store",
        signal: AbortSignal.timeout(12_000),
      },
    );

    const responseText = await response.text();

    let payload: unknown;

    try {
      payload = JSON.parse(responseText);
    } catch {
      return customerErrorResponse(
        "The verification service returned an invalid response.",
        502,
      );
    }

    if (!response.ok) {
      return NextResponse.json(payload, {
        status: response.status,
        headers: { "Cache-Control": "no-store" },
      });
    }

    if (
      !payload ||
      typeof payload !== "object" ||
      !("session_token" in payload) ||
      typeof payload.session_token !== "string" ||
      payload.session_token.length < 32 ||
      !("phone_number" in payload) ||
      typeof payload.phone_number !== "string" ||
      !("expires_in" in payload) ||
      typeof payload.expires_in !== "number" ||
      !Number.isFinite(payload.expires_in) ||
      payload.expires_in <= 0
    ) {
      return customerErrorResponse(
        "The verification service returned an incomplete session.",
        502,
      );
    }

    const sessionToken = payload.session_token;
    const expiresIn = Math.min(
      Math.floor(payload.expires_in),
      60 * 60 * 24 * 30,
    );

    const nextResponse = NextResponse.json(
      {
        phone_number: payload.phone_number,
        expires_in: expiresIn,
      },
      {
        status: response.status,
        headers: { "Cache-Control": "no-store" },
      },
    );

    nextResponse.cookies.set({
      name: CUSTOMER_PHONE_SESSION_COOKIE,
      value: sessionToken,
      httpOnly: true,
      secure: process.env.NODE_ENV === "production",
      sameSite: "lax",
      path: "/api/shop/customer",
      maxAge: expiresIn,
    });

    return nextResponse;
  } catch {
    return customerErrorResponse(
      "We could not verify your code. Please try again shortly.",
      503,
    );
  }
}
