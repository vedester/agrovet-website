import { cookies } from "next/headers";
import { NextResponse } from "next/server";

import { getBackendOrigin } from "@/config/backend";

const ORDER_REFERENCE_PATTERN = /^AGV-[A-F0-9]{12}$/i;

export function isValidOrderReference(reference: string): boolean {
  return ORDER_REFERENCE_PATTERN.test(reference);
}

export function errorResponse(message: string, status: number) {
  return NextResponse.json(
    { detail: message },
    {
      status,
      headers: { "Cache-Control": "no-store" },
    },
  );
}

export async function getOrderAccessToken(
  reference: string,
): Promise<string | null> {
  const cookieStore = await cookies();
  return cookieStore.get(`order_access_${reference}`)?.value ?? null;
}

export function getBackendOrderUrl(
  reference: string,
  endpoint = "",
): URL {
  return new URL(
    `/api/v1/orders/${reference}/${endpoint}`,
    getBackendOrigin(),
  );
}

export async function forwardBackendResponse(response: Response) {
  const responseText = await response.text();

  let payload: unknown;

  try {
    payload = JSON.parse(responseText);
  } catch {
    return errorResponse(
      "The order service returned an invalid response. Please try again.",
      502,
    );
  }

  return NextResponse.json(payload, {
    status: response.status,
    headers: { "Cache-Control": "no-store" },
  });
}
