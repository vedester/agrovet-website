import { cookies } from "next/headers";
import { NextResponse } from "next/server";

import { getBackendOrigin } from "@/config/backend";

export const CUSTOMER_PHONE_SESSION_COOKIE = "customer_phone_session";

export function customerErrorResponse(message: string, status: number) {
  return NextResponse.json(
    { detail: message },
    {
      status,
      headers: { "Cache-Control": "no-store" },
    },
  );
}

export function isSameOriginRequest(request: Request): boolean {
  const origin = request.headers.get("origin");

  return Boolean(origin && origin === new URL(request.url).origin);
}

export async function getCustomerPhoneSession(): Promise<string | null> {
  const cookieStore = await cookies();

  return (
    cookieStore.get(CUSTOMER_PHONE_SESSION_COOKIE)?.value ?? null
  );
}

export function getCustomerBackendUrl(path: string): URL {
  return new URL(path, getBackendOrigin());
}

export async function forwardCustomerBackendResponse(
  response: Response,
) {
  const responseText = await response.text();

  if (!responseText) {
    return new NextResponse(null, {
      status: response.status,
      headers: { "Cache-Control": "no-store" },
    });
  }

  let payload: unknown;

  try {
    payload = JSON.parse(responseText);
  } catch {
    return customerErrorResponse(
      "The customer service returned an invalid response. Please try again.",
      502,
    );
  }

  return NextResponse.json(payload, {
    status: response.status,
    headers: { "Cache-Control": "no-store" },
  });
}

export function isValidOrderReference(reference: string): boolean {
  return /^AGV-[A-F0-9]{12}$/i.test(reference);
}
