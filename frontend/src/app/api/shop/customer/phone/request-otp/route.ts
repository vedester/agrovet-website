import { z } from "zod";

import {
  customerErrorResponse,
  forwardCustomerBackendResponse,
  getCustomerBackendUrl,
  isSameOriginRequest,
} from "@/lib/api/shop-customer-proxy";

const requestSchema = z
  .object({
    phone_number: z.string().trim().min(7).max(30),
    email: z.string().trim().min(1).max(254).email(),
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

  const parsed = requestSchema.safeParse(body);

  if (!parsed.success) {
    return customerErrorResponse(
      "Enter a valid phone number and email address, then try again.",
      400,
    );
  }

  try {
    const response = await fetch(
      getCustomerBackendUrl("/api/v1/auth/customer/phone/request-otp/"),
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

    return forwardCustomerBackendResponse(response);
  } catch {
    return customerErrorResponse(
      "We could not request a verification code. Please try again shortly.",
      503,
    );
  }
}
