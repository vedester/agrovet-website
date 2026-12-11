from pathlib import Path
from datetime import datetime
import shutil

ROOT = Path.cwd()
TARGET = ROOT / "frontend/src/features/admin/orders/components/OrderManagement.tsx"

if not (ROOT / "frontend/package.json").exists() or not TARGET.is_file():
    raise SystemExit("Run this script from ~/agrovet-website.")

original = TARGET.read_text()
updated = original

def replace_once(old, new, label):
    global updated
    count = updated.count(old)
    if count != 1:
        raise SystemExit(
            f"{label}: expected exactly one match, found {count}. No files changed."
        )
    updated = updated.replace(old, new, 1)

# Extend the detail panel's payment-action contract.
replace_once(
'''  onTransition,
  transitionLoading,
}: {
  order: AdminOrderDetail | null;
  loading: boolean;
  error: string;
  onClose: () => void;
  onTransition: (status: AdminOrderStatus, note: string, manualStockVerified: boolean, deliveryFee?: string) => void;
  transitionLoading: boolean;
}) {''',
'''  onTransition,
  transitionLoading,
  onPaymentAction,
  onRefreshOrder,
  paymentActionLoading,
  paymentActionNeedsRefresh,
  paymentActionMessage,
}: {
  order: AdminOrderDetail | null;
  loading: boolean;
  error: string;
  onClose: () => void;
  onTransition: (status: AdminOrderStatus, note: string, manualStockVerified: boolean, deliveryFee?: string) => void;
  transitionLoading: boolean;
  onPaymentAction: (action: "request" | "reconcile") => void;
  onRefreshOrder: () => void;
  paymentActionLoading: boolean;
  paymentActionNeedsRefresh: boolean;
  paymentActionMessage: string;
}) {''',
"detail panel props",
)

# Hide completion until an on-delivery M-Pesa payment is verified.
replace_once(
'''  const availableTransitions = order
    ? TRANSITIONS[order.status] ?? []
    : [];''',
'''  const requiresDeliveryPayment =
    order?.payment_method === "mpesa" &&
    order.payment_timing === "on_delivery";

  const availableTransitions = order
    ? (TRANSITIONS[order.status] ?? []).filter(
        (transition) =>
          !(
            transition.value === "completed" &&
            requiresDeliveryPayment &&
            order.payment_status !== "paid"
          ),
      )
    : [];''',
"completion transition gate",
)

# Render collection details correctly.
replace_once(
'''                  <DetailRow label="Customer" value={order.customer_name} />
                  <DetailRow label="Phone" value={order.customer_phone} />
                  <DetailRow label="Email" value={order.customer_email} />
                  <DetailRow label="Delivery address" value={order.delivery_address} />
                  <DetailRow
                    label="Instructions"
                    value={order.delivery_instructions}
                  />''',
'''                  <DetailRow label="Customer" value={order.customer_name} />
                  <DetailRow label="Phone" value={order.customer_phone} />
                  <DetailRow label="Email" value={order.customer_email} />
                  <DetailRow
                    label="Fulfilment"
                    value={
                      order.fulfilment_method === "collection"
                        ? "Customer collection"
                        : "Delivery"
                    }
                  />
                  {order.fulfilment_method === "delivery" ? (
                    <>
                      <DetailRow
                        label="Delivery address"
                        value={order.delivery_address}
                      />
                      <DetailRow
                        label="Instructions"
                        value={order.delivery_instructions}
                      />
                    </>
                  ) : (
                    <p className="py-3 text-xs leading-5 text-slate-500">
                      This order is for customer collection. No delivery
                      address or delivery instructions are required.
                    </p>
                  )}''',
"fulfilment details",
)

# Replace the payment information section with attempt details and actions.
replace_once(
'''              <section>
                <h3 className="text-sm font-bold text-slate-900">
                  Payment information
                </h3>
                <div className="mt-3 rounded-xl border border-slate-200 px-4 py-3">
                  <div className="flex items-center justify-between gap-3">
                    <div>
                      <p className="text-xs text-slate-500">Payment method</p>
                      <p className="mt-1 text-sm font-semibold text-slate-800">
                        {order.payment_method_label}
                      </p>
                    </div>
                    <div className="text-right">
                      <p className="text-xs text-slate-500">Payment status</p>
                      <div className="mt-1">
                        <PaymentBadge status={order.payment_status} />
                      </div>
                    </div>
                  </div>
                  <p className="mt-3 text-[11px] leading-5 text-slate-500">
                    Payment status is displayed separately and is not changed by fulfilment actions.
                  </p>
                </div>
              </section>''',
'''              <section>
                <h3 className="text-sm font-bold text-slate-900">
                  Payment information
                </h3>
                <div className="mt-3 space-y-3 rounded-xl border border-slate-200 px-4 py-3">
                  <div className="flex items-center justify-between gap-3">
                    <div>
                      <p className="text-xs text-slate-500">Payment method</p>
                      <p className="mt-1 text-sm font-semibold text-slate-800">
                        {order.payment_method_label}
                      </p>
                    </div>
                    <div className="text-right">
                      <p className="text-xs text-slate-500">Payment status</p>
                      <div className="mt-1">
                        <PaymentBadge status={order.payment_status} />
                      </div>
                    </div>
                  </div>

                  <div className="grid gap-2 border-t border-slate-100 pt-3 sm:grid-cols-2">
                    <div>
                      <p className="text-[11px] text-slate-500">Payment timing</p>
                      <p className="mt-1 text-xs font-semibold text-slate-800">
                        {order.payment_timing_label}
                      </p>
                    </div>
                    <div>
                      <p className="text-[11px] text-slate-500">Fulfilment</p>
                      <p className="mt-1 text-xs font-semibold text-slate-800">
                        {order.fulfilment_method === "collection"
                          ? "Customer collection"
                          : "Delivery"}
                      </p>
                    </div>
                  </div>

                  {order.latest_payment && (
                    <div className="space-y-2 border-t border-slate-100 pt-3">
                      <p className="text-xs font-semibold text-slate-800">
                        Latest M-Pesa attempt
                      </p>
                      <div className="grid gap-2 sm:grid-cols-2">
                        <div>
                          <p className="text-[11px] text-slate-500">Attempt status</p>
                          <p className="mt-1 text-xs font-semibold text-slate-800">
                            {order.latest_payment.status_label}
                          </p>
                        </div>
                        <div>
                          <p className="text-[11px] text-slate-500">Amount</p>
                          <p className="mt-1 text-xs font-semibold text-slate-800">
                            {formatMoney(order.latest_payment.amount)}
                          </p>
                        </div>
                        <div>
                          <p className="text-[11px] text-slate-500">Phone number</p>
                          <p className="mt-1 text-xs font-semibold text-slate-800">
                            {order.latest_payment.phone_number}
                          </p>
                        </div>
                        <div>
                          <p className="text-[11px] text-slate-500">Attempt date</p>
                          <p className="mt-1 text-xs font-semibold text-slate-800">
                            {formatDate(order.latest_payment.created_at)}
                          </p>
                        </div>
                      </div>
                      {order.latest_payment.mpesa_receipt_number && (
                        <div>
                          <p className="text-[11px] text-slate-500">
                            M-Pesa receipt
                          </p>
                          <p className="mt-1 text-xs font-bold tracking-wide text-emerald-800">
                            {order.latest_payment.mpesa_receipt_number}
                          </p>
                        </div>
                      )}
                    </div>
                  )}

                  {order.payment_method === "mpesa" &&
                    order.payment_timing === "on_delivery" &&
                    order.status === "delivered" &&
                    order.payment_status !== "paid" && (
                      <div className="space-y-3 border-t border-slate-100 pt-3">
                        <div>
                          <p className="text-xs font-semibold text-slate-800">
                            M-Pesa collection
                          </p>
                          <p className="mt-1 text-[11px] leading-5 text-slate-500">
                            Request payment using the customer's saved phone
                            number. A payment is confirmed only after verified
                            callback or reconciliation evidence.
                          </p>
                        </div>

                        {order.payment_status === "pending" &&
                          order.latest_payment?.can_reconcile && (
                            <button
                              type="button"
                              onClick={() => onPaymentAction("reconcile")}
                              disabled={
                                paymentActionLoading ||
                                paymentActionNeedsRefresh ||
                                transitionLoading
                              }
                              className="inline-flex w-full items-center justify-center rounded-xl border border-blue-200 bg-blue-50 px-4 py-3 text-sm font-semibold text-blue-800 transition hover:bg-blue-100 disabled:cursor-not-allowed disabled:opacity-50"
                            >
                              {paymentActionLoading
                                ? "Checking payment..."
                                : "Reconcile pending payment"}
                            </button>
                          )}

                        {order.payment_status === "pending" &&
                          !order.latest_payment?.can_reconcile && (
                            <p className="rounded-lg border border-amber-200 bg-amber-50 p-3 text-xs leading-5 text-amber-900">
                              The payment outcome is still unresolved and
                              cannot currently be reconciled. Do not send
                              another STK prompt. Refresh the order or check
                              the M-Pesa transaction before retrying.
                            </p>
                          )}

                        {(order.payment_status === "unpaid" ||
                          (order.payment_status === "failed" &&
                            order.latest_payment?.status === "failed")) && (
                          <button
                            type="button"
                            onClick={() => onPaymentAction("request")}
                            disabled={
                              paymentActionLoading ||
                              paymentActionNeedsRefresh ||
                              transitionLoading
                            }
                            className="inline-flex w-full items-center justify-center rounded-xl bg-emerald-600 px-4 py-3 text-sm font-semibold text-white shadow-sm transition hover:bg-emerald-700 disabled:cursor-not-allowed disabled:opacity-50"
                          >
                            {paymentActionLoading
                              ? "Requesting M-Pesa payment..."
                              : "Request M-Pesa payment"}
                          </button>
                        )}

                        {order.payment_status === "failed" &&
                          order.latest_payment?.status !== "failed" && (
                            <p className="rounded-lg border border-amber-200 bg-amber-50 p-3 text-xs leading-5 text-amber-900">
                              The order is marked failed, but its latest
                              payment attempt is not confirmed failed. Do not
                              issue another prompt until the payment state is
                              investigated.
                            </p>
                          )}

                        {order.payment_status === "pending" &&
                          order.latest_payment?.status === "successful" && (
                            <p className="rounded-lg border border-amber-200 bg-amber-50 p-3 text-xs leading-5 text-amber-900">
                              The latest attempt is successful but the order
                              is not marked paid. Refresh and verify the
                              payment state before taking further action.
                            </p>
                          )}

                        {paymentActionNeedsRefresh && (
                          <div className="rounded-lg border border-amber-200 bg-amber-50 p-3">
                            <p className="text-xs leading-5 text-amber-900">
                              The payment action's outcome has not yet been
                              confirmed by a fresh order read. Another payment
                              request is blocked until the order is refreshed.
                            </p>
                            <button
                              type="button"
                              onClick={onRefreshOrder}
                              disabled={paymentActionLoading}
                              className="mt-2 text-xs font-bold text-amber-900 underline underline-offset-2 disabled:opacity-50"
                            >
                              Refresh order details
                            </button>
                          </div>
                        )}

                        {paymentActionMessage && (
                          <p
                            role="status"
                            className="text-xs leading-5 text-slate-600"
                          >
                            {paymentActionMessage}
                          </p>
                        )}
                      </div>
                    )}

                  {requiresDeliveryPayment &&
                    order.status === "delivered" &&
                    order.payment_status !== "paid" && (
                      <p className="rounded-lg border border-amber-200 bg-amber-50 p-3 text-xs leading-5 text-amber-900">
                        This order cannot be completed until its M-Pesa
                        payment has been verified as paid.
                      </p>
                    )}

                  <p className="text-[11px] leading-5 text-slate-500">
                    Fulfilment actions do not independently change payment
                    status. Only verified payment evidence can confirm payment.
                  </p>
                </div>
              </section>''',
"payment information section",
)

# Disable fulfilment transitions while payment state needs refreshing.
replace_once(
'''                      disabled={!selectedTransition || transitionLoading}''',
'''                      disabled={
                        !selectedTransition ||
                        transitionLoading ||
                        paymentActionLoading ||
                        paymentActionNeedsRefresh
                      }''',
"transition submit lock",
)

# Also explain why completion is not offered.
replace_once(
'''              {availableTransitions.length === 0 && (
                <div className="rounded-xl border border-slate-200 bg-slate-50 p-4">''',
'''              {order &&
                order.status === "delivered" &&
                requiresDeliveryPayment &&
                order.payment_status !== "paid" && (
                  <div className="rounded-xl border border-amber-200 bg-amber-50 p-4">
                    <p className="text-sm font-semibold text-amber-900">
                      Payment verification required
                    </p>
                    <p className="mt-1 text-xs leading-5 text-amber-800">
                      Completion will become available after the backend
                      confirms this on-delivery M-Pesa payment as paid.
                    </p>
                  </div>
                )}

              {availableTransitions.length === 0 && (
                <div className="rounded-xl border border-slate-200 bg-slate-50 p-4">''',
"completion explanation",
)

# Add parent-level payment action state.
replace_once(
'''  const [transitionLoading, setTransitionLoading] = useState(false);
  const [successMessage, setSuccessMessage] = useState("");''',
'''  const [transitionLoading, setTransitionLoading] = useState(false);
  const [paymentActionLoading, setPaymentActionLoading] = useState(false);
  const [paymentActionNeedsRefresh, setPaymentActionNeedsRefresh] =
    useState(false);
  const [paymentActionMessage, setPaymentActionMessage] = useState("");
  const [successMessage, setSuccessMessage] = useState("");''',
"parent payment state",
)

# Insert payment action and safe manual refresh handlers before fulfilment transitions.
replace_once(
'''  async function handleTransition(
    nextStatus: AdminOrderStatus,''',
'''  async function refreshSelectedOrder(): Promise<boolean> {
    if (!selectedOrder) return false;

    try {
      const response = await fetch(
        `/api/admin/orders/${selectedOrder.id}`,
        {
          method: "GET",
          credentials: "same-origin",
          cache: "no-store",
        },
      );

      if (!response.ok) {
        throw new Error(await getErrorMessage(response));
      }

      const payload = (await response.json()) as AdminOrderDetail;
      setSelectedOrder(payload);
      setPaymentActionNeedsRefresh(false);
      setPaymentActionMessage("Order details refreshed from the backend.");
      refreshOrders();
      return true;
    } catch (error) {
      setPaymentActionMessage(
        error instanceof Error
          ? `${error.message} Payment actions remain blocked until the order can be refreshed.`
          : "Unable to refresh the order. Payment actions remain blocked.",
      );
      return false;
    }
  }

  async function handleDeliveryPaymentAction(
    action: "request" | "reconcile",
  ) {
    if (
      !selectedOrder ||
      paymentActionLoading ||
      paymentActionNeedsRefresh ||
      transitionLoading
    ) {
      return;
    }

    const orderId = selectedOrder.id;
    setPaymentActionLoading(true);
    setPaymentActionNeedsRefresh(true);
    setPaymentActionMessage("");

    let actionMessage = "";

    try {
      const endpoint =
        action === "request"
          ? `/api/admin/orders/${orderId}/payment/request`
          : `/api/admin/orders/${orderId}/payment/reconcile`;

      const response = await fetch(endpoint, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        credentials: "same-origin",
        cache: "no-store",
        body: JSON.stringify({}),
      });

      if (!response.ok) {
        actionMessage = await getErrorMessage(response);
      } else {
        const payload: unknown = await response.json();
        if (
          typeof payload === "object" &&
          payload !== null &&
          "detail" in payload &&
          typeof payload.detail === "string"
        ) {
          actionMessage = payload.detail;
        } else {
          actionMessage =
            "The payment action was accepted. Refreshing the order status.";
        }

        if (
          typeof payload === "object" &&
          payload !== null &&
          "customer_message" in payload &&
          typeof payload.customer_message === "string"
        ) {
          actionMessage = payload.customer_message;
        }
      }
    } catch {
      actionMessage =
        "The payment request outcome is uncertain. Refreshing the order before allowing another action.";
    }

    // Always read authoritative order state after the POST, even on errors.
    try {
      const refreshResponse = await fetch(
        `/api/admin/orders/${orderId}`,
        {
          method: "GET",
          credentials: "same-origin",
          cache: "no-store",
        },
      );

      if (!refreshResponse.ok) {
        throw new Error(await getErrorMessage(refreshResponse));
      }

      const refreshedOrder =
        (await refreshResponse.json()) as AdminOrderDetail;

      setSelectedOrder(refreshedOrder);
      setPaymentActionNeedsRefresh(false);
      setPaymentActionMessage(actionMessage);
      refreshOrders();
    } catch (error) {
      setPaymentActionNeedsRefresh(true);
      setPaymentActionMessage(
        `${actionMessage ? `${actionMessage} ` : ""}${
          error instanceof Error
            ? error.message
            : "The latest order state could not be loaded."
        } Refresh the order before retrying. No further payment request is allowed yet.`,
      );
    } finally {
      setPaymentActionLoading(false);
    }
  }

  async function handleTransition(
    nextStatus: AdminOrderStatus,''',
"payment action handlers",
)

# Prevent fulfilment updates during an active or uncertain payment operation.
replace_once(
'''    if (!selectedOrder) return;

    setTransitionLoading(true);''',
'''    if (
      !selectedOrder ||
      paymentActionLoading ||
      paymentActionNeedsRefresh
    ) return;

    setTransitionLoading(true);''',
"transition concurrency guard",
)

# Pass payment state and handlers into the panel.
replace_once(
'''          onTransition={handleTransition}
          transitionLoading={transitionLoading}
        />''',
'''          onTransition={handleTransition}
          transitionLoading={transitionLoading}
          onPaymentAction={handleDeliveryPaymentAction}
          onRefreshOrder={refreshSelectedOrder}
          paymentActionLoading={paymentActionLoading}
          paymentActionNeedsRefresh={paymentActionNeedsRefresh}
          paymentActionMessage={paymentActionMessage}
        />''',
"panel payment props",
)

# Do not close the panel while a payment operation is unresolved.
replace_once(
'''            if (transitionLoading) return;''',
'''            if (
              transitionLoading ||
              paymentActionLoading ||
              paymentActionNeedsRefresh
            ) return;''',
"close guard",
)

backup_dir = ROOT / ".patch-backups" / (
    "order-management-" + datetime.now().strftime("%Y%m%d-%H%M%S-%f")
)
backup_dir.mkdir(parents=True, exist_ok=False)
backup = backup_dir / TARGET.relative_to(ROOT)
backup.parent.mkdir(parents=True, exist_ok=True)
shutil.copy2(TARGET, backup)

try:
    TARGET.write_text(updated)
except Exception:
    TARGET.write_text(original)
    raise

print("Order-management UI patch applied successfully.")
print(f"Backup: {backup}")
print(f"Updated: {TARGET.relative_to(ROOT)}")
