import {
  errorResponse,
  forwardBackendResponse,
  getBackendOrderUrl,
  getOrderAccessToken,
  isValidOrderReference,
} from "@/lib/api/shop-order-proxy";

type RouteContext = {
  params: Promise<{ reference: string }>;
};

export async function GET(_request: Request, context: RouteContext) {
  const { reference } = await context.params;

  if (!isValidOrderReference(reference)) {
    return errorResponse("Order not found.", 404);
  }

  const token = await getOrderAccessToken(reference);

  if (!token) {
    return errorResponse("Order not found.", 404);
  }

  try {
    const response = await fetch(getBackendOrderUrl(reference), {
      method: "GET",
      headers: {
        Accept: "application/json",
        "X-Order-Payment-Token": token,
      },
      cache: "no-store",
      signal: AbortSignal.timeout(12_000),
    });

    return forwardBackendResponse(response);
  } catch {
    return errorResponse(
      "We could not retrieve your order. Please try again shortly.",
      503,
    );
  }
}
