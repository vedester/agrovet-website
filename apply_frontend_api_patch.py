from pathlib import Path
from datetime import datetime
import shutil

ROOT = Path.cwd()
API = ROOT / "frontend/src/lib/api/admin-orders.ts"
PROXY = ROOT / "frontend/src/lib/api/admin-orders-proxy.ts"
REQUEST_ROUTE = ROOT / "frontend/src/app/api/admin/orders/[orderId]/payment/request/route.ts"
RECONCILE_ROUTE = ROOT / "frontend/src/app/api/admin/orders/[orderId]/payment/reconcile/route.ts"

if not (ROOT / "frontend/package.json").exists():
    raise SystemExit("Run this script from ~/agrovet-website.")

def replace_once(content, old, new, label):
    count = content.count(old)
    if count != 1:
        raise SystemExit(
            f"{label}: expected exactly one match, found {count}. No files changed."
        )
    return content.replace(old, new, 1)

if not API.is_file() or not PROXY.is_file():
    raise SystemExit("A required frontend API source file is missing.")

for path in (REQUEST_ROUTE, RECONCILE_ROUTE):
    if path.exists():
        raise SystemExit(f"Refusing to overwrite existing route: {path}")

originals = {
    API: API.read_text(),
    PROXY: PROXY.read_text(),
}
updated = dict(originals)

updated[API] = replace_once(
    updated[API],
    '''export const paymentMethodSchema = z.enum([
  "mpesa",
  "cash_on_delivery",
]);
''',
    '''export const paymentMethodSchema = z.enum([
  "mpesa",
  "cash_on_delivery",
]);

export const paymentTimingSchema = z.enum(["upfront", "on_delivery"]);
export const fulfilmentMethodSchema = z.enum(["delivery", "collection"]);
export const paymentAttemptStatusSchema = z.enum([
  "pending",
  "successful",
  "failed",
]);

export const adminOrderPaymentAttemptSchema = z.object({
  id: z.number(),
  amount: decimalSchema,
  phone_number: z.string(),
  status: paymentAttemptStatusSchema,
  status_label: z.string(),
  mpesa_receipt_number: z.string().nullable(),
  created_at: z.string(),
  can_reconcile: z.boolean(),
});

const latestPaymentSchema = adminOrderPaymentAttemptSchema.nullable();

export const adminDeliveryMpesaRequestResponseSchema = z.object({
  detail: z.string(),
  payment_status: paymentStatusSchema,
  payment_attempt_status: paymentAttemptStatusSchema.optional(),
  payment_attempt_id: z.number().optional(),
  amount: decimalSchema.optional(),
  phone_number: z.string().optional(),
  customer_message: z.string().optional(),
});

export const adminDeliveryMpesaReconcileResponseSchema = z.object({
  detail: z.string(),
  payment_status: paymentStatusSchema,
  payment_attempt_status: paymentAttemptStatusSchema.optional(),
  payment_attempt_id: z.number().optional(),
});
''',
    "payment schemas",
)

updated[API] = replace_once(
    updated[API],
    '''  payment_method_label: z.string(),
  payment_status: paymentStatusSchema,
  payment_status_label: z.string(),
''',
    '''  payment_method_label: z.string(),
  payment_timing: paymentTimingSchema,
  payment_timing_label: z.string(),
  payment_status: paymentStatusSchema,
  payment_status_label: z.string(),
  latest_payment: latestPaymentSchema,
''',
    "order list payment fields",
)

updated[API] = replace_once(
    updated[API],
    '''  customer: z.number().nullable(),
  delivery_address: z.string(),
''',
    '''  customer: z.number().nullable(),
  fulfilment_method: fulfilmentMethodSchema,
  delivery_address: z.string(),
''',
    "order detail fulfilment field",
)

updated[API] = replace_once(
    updated[API],
    '''export type AdminPaymentMethod = z.infer<typeof paymentMethodSchema>;
''',
    '''export type AdminPaymentMethod = z.infer<typeof paymentMethodSchema>;
export type AdminPaymentTiming = z.infer<typeof paymentTimingSchema>;
export type AdminFulfilmentMethod = z.infer<typeof fulfilmentMethodSchema>;
export type AdminPaymentAttempt = z.infer<typeof adminOrderPaymentAttemptSchema>;
export type AdminDeliveryMpesaRequestResponse = z.infer<
  typeof adminDeliveryMpesaRequestResponseSchema
>;
export type AdminDeliveryMpesaReconcileResponse = z.infer<
  typeof adminDeliveryMpesaReconcileResponseSchema
>;
''',
    "API types",
)

updated[API] = replace_once(
    updated[API],
    '''export async function transitionAdminOrder(
  orderId: number,
  input: OrderTransitionInput,
): Promise<{ detail: string; order: AdminOrderDetail }> {
  const path = `${ORDERS_PATH}${orderId}/transition/`;

  return withAdminAccessToken(path, (accessToken) =>
    requestOrdersBackend(path, accessToken, transitionResponseSchema, {}, {
      method: "POST",
      body: input,
    }),
  );
}
''',
    '''export async function transitionAdminOrder(
  orderId: number,
  input: OrderTransitionInput,
): Promise<{ detail: string; order: AdminOrderDetail }> {
  const path = `${ORDERS_PATH}${orderId}/transition/`;

  return withAdminAccessToken(path, (accessToken) =>
    requestOrdersBackend(path, accessToken, transitionResponseSchema, {}, {
      method: "POST",
      body: input,
    }),
  );
}

export async function requestAdminDeliveryMpesaPayment(
  orderId: number,
): Promise<AdminDeliveryMpesaRequestResponse> {
  const path = `${ORDERS_PATH}${orderId}/payment/request/`;

  return withAdminAccessToken(path, (accessToken) =>
    requestOrdersBackend(
      path,
      accessToken,
      adminDeliveryMpesaRequestResponseSchema,
      {},
      { method: "POST", body: {} },
    ),
  );
}

export async function reconcileAdminDeliveryMpesaPayment(
  orderId: number,
): Promise<AdminDeliveryMpesaReconcileResponse> {
  const path = `${ORDERS_PATH}${orderId}/payment/reconcile/`;

  return withAdminAccessToken(path, (accessToken) =>
    requestOrdersBackend(
      path,
      accessToken,
      adminDeliveryMpesaReconcileResponseSchema,
      {},
      { method: "POST", body: {} },
    ),
  );
}
''',
    "payment API functions",
)

updated[PROXY] = replace_once(
    updated[PROXY],
    '''    if (error.status === 404) {
      return {
        message: "The requested order could not be found.",
        status: 404,
      };
    }
''',
    '''    if (error.status === 404) {
      return {
        message: "The requested order could not be found.",
        status: 404,
      };
    }

    if (error.status === 409) {
      return {
        message: "The order's payment state has changed. Refresh its details before taking another action.",
        status: 409,
      };
    }

    if (
      error.status === 502 ||
      error.status === 503 ||
      error.status === 504
    ) {
      return {
        message: "The M-Pesa service is temporarily unavailable. Refresh the order before retrying.",
        status: 503,
      };
    }
''',
    "payment error handling",
)

request_route = '''import { NextResponse } from "next/server";
import { z } from "zod";

import { requestAdminDeliveryMpesaPayment } from "@/lib/api/admin-orders";
import {
  getOrderId,
  getOrdersApiError,
  isSameOrigin,
  ordersErrorResponse,
  readOrdersJsonBody,
} from "@/lib/api/admin-orders-proxy";

type RouteContext = { params: Promise<{ orderId: string }> };
const emptyBodySchema = z.object({}).strict();

export async function POST(request: Request, context: RouteContext) {
  if (!isSameOrigin(request)) {
    return ordersErrorResponse("Invalid request origin.", 403);
  }

  const orderId = await getOrderId(context);
  if (orderId === null) {
    return ordersErrorResponse("Invalid order ID.", 400);
  }

  const parsed = await readOrdersJsonBody(request);
  if ("response" in parsed) return parsed.response;

  const validation = emptyBodySchema.safeParse(parsed.body);
  if (!validation.success) {
    return ordersErrorResponse(
      "This payment action does not accept payment details from the browser.",
      400,
    );
  }

  try {
    const result = await requestAdminDeliveryMpesaPayment(orderId);
    return NextResponse.json(result, {
      status: 200,
      headers: { "Cache-Control": "no-store" },
    });
  } catch (error) {
    const result = getOrdersApiError(error, "request M-Pesa payment");
    return ordersErrorResponse(result.message, result.status);
  }
}
'''

reconcile_route = '''import { NextResponse } from "next/server";
import { z } from "zod";

import { reconcileAdminDeliveryMpesaPayment } from "@/lib/api/admin-orders";
import {
  getOrderId,
  getOrdersApiError,
  isSameOrigin,
  ordersErrorResponse,
  readOrdersJsonBody,
} from "@/lib/api/admin-orders-proxy";

type RouteContext = { params: Promise<{ orderId: string }> };
const emptyBodySchema = z.object({}).strict();

export async function POST(request: Request, context: RouteContext) {
  if (!isSameOrigin(request)) {
    return ordersErrorResponse("Invalid request origin.", 403);
  }

  const orderId = await getOrderId(context);
  if (orderId === null) {
    return ordersErrorResponse("Invalid order ID.", 400);
  }

  const parsed = await readOrdersJsonBody(request);
  if ("response" in parsed) return parsed.response;

  const validation = emptyBodySchema.safeParse(parsed.body);
  if (!validation.success) {
    return ordersErrorResponse(
      "This reconciliation action does not accept payment details from the browser.",
      400,
    );
  }

  try {
    const result = await reconcileAdminDeliveryMpesaPayment(orderId);
    return NextResponse.json(result, {
      status: 200,
      headers: { "Cache-Control": "no-store" },
    });
  } catch (error) {
    const result = getOrdersApiError(error, "reconcile M-Pesa payment");
    return ordersErrorResponse(result.message, result.status);
  }
}
'''

backup_dir = ROOT / ".patch-backups" / (
    "frontend-api-" + datetime.now().strftime("%Y%m%d-%H%M%S-%f")
)
backup_dir.mkdir(parents=True, exist_ok=False)

written = []
try:
    for path, content in originals.items():
        backup = backup_dir / path.relative_to(ROOT)
        backup.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, backup)

    for path, content in updated.items():
        path.write_text(content)
        written.append(path)

    REQUEST_ROUTE.parent.mkdir(parents=True, exist_ok=True)
    REQUEST_ROUTE.write_text(request_route)
    written.append(REQUEST_ROUTE)

    RECONCILE_ROUTE.parent.mkdir(parents=True, exist_ok=True)
    RECONCILE_ROUTE.write_text(reconcile_route)
    written.append(RECONCILE_ROUTE)

except Exception:
    for path in written:
        if path in originals:
            path.write_text(originals[path])
        elif path.exists():
            path.unlink()
    raise

print("Frontend API patch applied successfully.")
print(f"Backups saved to: {backup_dir}")
for path in (*updated.keys(), REQUEST_ROUTE, RECONCILE_ROUTE):
    print(f"  {path.relative_to(ROOT)}")
