import {
  customerErrorResponse,
  forwardCustomerBackendResponse,
  getCustomerBackendUrl,
  getCustomerPhoneSession,
} from "@/lib/api/shop-customer-proxy";

export async function GET() {
  const token = await getCustomerPhoneSession();

  if (!token) {
    return customerErrorResponse(
      "Please verify your phone number to view your orders.",
      401,
    );
  }

  try {
    const response = await fetch(
      getCustomerBackendUrl("/api/v1/orders/customer/phone/mine/"),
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
      "We could not retrieve your orders. Please try again shortly.",
      503,
    );
  }
}
