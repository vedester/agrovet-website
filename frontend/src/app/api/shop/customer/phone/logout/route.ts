import { NextResponse } from "next/server";

import {
  CUSTOMER_PHONE_SESSION_COOKIE,
  customerErrorResponse,
  forwardCustomerBackendResponse,
  getCustomerBackendUrl,
  getCustomerPhoneSession,
  isSameOriginRequest,
} from "@/lib/api/shop-customer-proxy";

export async function POST(request: Request) {
  if (!isSameOriginRequest(request)) {
    return customerErrorResponse("Invalid request origin.", 403);
  }

  const token = await getCustomerPhoneSession();

  if (!token) {
    const response = new NextResponse(null, {
      status: 204,
      headers: { "Cache-Control": "no-store" },
    });

    response.cookies.set({
      name: CUSTOMER_PHONE_SESSION_COOKIE,
      value: "",
      httpOnly: true,
      secure: process.env.NODE_ENV === "production",
      sameSite: "lax",
      path: "/api/shop/customer",
      maxAge: 0,
    });

    return response;
  }

  try {
    const backendResponse = await fetch(
      getCustomerBackendUrl("/api/v1/auth/customer/phone/logout/"),
      {
        method: "POST",
        headers: {
          Accept: "application/json",
          "X-Customer-Phone-Session": token,
        },
        cache: "no-store",
        signal: AbortSignal.timeout(12_000),
      },
    );

    if (!backendResponse.ok) {
      return forwardCustomerBackendResponse(backendResponse);
    }

    const response = new NextResponse(null, {
      status: 204,
      headers: { "Cache-Control": "no-store" },
    });

    response.cookies.set({
      name: CUSTOMER_PHONE_SESSION_COOKIE,
      value: "",
      httpOnly: true,
      secure: process.env.NODE_ENV === "production",
      sameSite: "lax",
      path: "/api/shop/customer",
      maxAge: 0,
    });

    return response;
  } catch {
    return customerErrorResponse(
      "We could not end your session. Please try again.",
      503,
    );
  }
}
