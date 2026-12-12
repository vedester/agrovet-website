import {
  customerErrorResponse,
  forwardCustomerBackendResponse,
  getCustomerBackendUrl,
  getCustomerPhoneSession,
  isValidOrderReference,
} from "@/lib/api/shop-customer-proxy";

type RouteContext = {
  params: Promise<{ reference: string }>;
};

export async function GET(_request: Request, context: RouteContext) {
  const { reference } = await context.params;

  if (!isValidOrderReference(reference)) {
    return customerErrorResponse("Order not found.", 404);
  }

  const token = await getCustomerPhoneSession();

  if (!token) {
    return customerErrorResponse(
      "Please verify your phone number to view this order.",
      401,
    );
  }

  try {
    const response = await fetch(
      getCustomerBackendUrl(
        `/api/v1/orders/customer/phone/${encodeURIComponent(reference)}/`,
      ),
      {
        method: "GET",
        headers: {
          Accept: "application/json",
          "X-Customer-Phone-Session": token,
        },
        cache: "no-store",
        signal: AbortSignal.timeout(12_000),
      },
    );

    return forwardCustomerBackendResponse(response);
  } catch {
    return customerErrorResponse(
      "We could not retrieve this order. Please try again shortly.",
      503,
    );
  }
}
