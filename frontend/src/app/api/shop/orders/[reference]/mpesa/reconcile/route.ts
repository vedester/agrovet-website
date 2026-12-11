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

export async function POST(request: Request, context: RouteContext) {
  const origin = request.headers.get("origin");

  if (!origin || origin !== new URL(request.url).origin) {
    return errorResponse("Invalid request origin.", 403);
  }

  const { reference } = await context.params;

  if (!isValidOrderReference(reference)) {
    return errorResponse("Order not found.", 404);
  }

  const token = await getOrderAccessToken(reference);

  if (!token) {
    return errorResponse("Order not found.", 404);
  }

  try {
    const response = await fetch(
      getBackendOrderUrl(reference, "mpesa/reconcile/"),
      {
        method: "POST",
        headers: {
          Accept: "application/json",
          "X-Order-Payment-Token": token,
        },
        cache: "no-store",
        signal: AbortSignal.timeout(25_000),
      },
    );

    return forwardBackendResponse(response);
  } catch {
    return errorResponse(
      "We could not check the payment status. Please try again shortly.",
      503,
    );
  }
}
