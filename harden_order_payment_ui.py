from pathlib import Path
from datetime import datetime
import shutil

root = Path.cwd()
target = root / "frontend/src/features/admin/orders/components/OrderManagement.tsx"

if not target.is_file():
    raise SystemExit("OrderManagement.tsx not found. Run from ~/agrovet-website.")

original = target.read_text()
updated = original

def replace_once(old, new, label):
    global updated
    count = updated.count(old)
    if count != 1:
        raise SystemExit(
            f"{label}: expected exactly one match, found {count}. No changes made."
        )
    updated = updated.replace(old, new, 1)

# Do not switch orders while a payment action is running or unresolved.
# Reset payment-specific state when a new order is opened.
replace_once(
'''  async function openOrder(order: AdminOrderListItem) {
    setSelectedOrder(null);
    setDetailError("");
    setDetailLoading(true);''',
'''  async function openOrder(order: AdminOrderListItem) {
    if (
      paymentActionLoading ||
      paymentActionNeedsRefresh ||
      transitionLoading
    ) {
      return;
    }

    setSelectedOrder(null);
    setDetailError("");
    setPaymentActionMessage("");
    setPaymentActionNeedsRefresh(false);
    setPaymentActionLoading(false);
    setDetailLoading(true);''',
"open order state reset and lock",
)

# Enforce eligibility again in the parent handler, not just in button rendering.
replace_once(
'''    const orderId = selectedOrder.id;
    setPaymentActionLoading(true);''',
'''    const order = selectedOrder;

    const isEligibleForDeliveryPayment =
      order.payment_method === "mpesa" &&
      order.payment_timing === "on_delivery" &&
      order.status === "delivered";

    const canRequestPayment =
      isEligibleForDeliveryPayment &&
      ((order.payment_status === "unpaid" &&
        order.latest_payment === null) ||
        (order.payment_status === "failed" &&
          order.latest_payment?.status === "failed"));

    const canReconcilePayment =
      isEligibleForDeliveryPayment &&
      order.payment_status === "pending" &&
      order.latest_payment?.status === "pending" &&
      order.latest_payment.can_reconcile;

    if (
      (action === "request" && !canRequestPayment) ||
      (action === "reconcile" && !canReconcilePayment)
    ) {
      setPaymentActionMessage(
        "The latest order state does not permit this payment action. Refresh the order and verify its payment status.",
      );
      return;
    }

    const orderId = order.id;
    setPaymentActionLoading(true);''',
"payment action eligibility guard",
)

# Only offer a new STK request when there is no previous attempt,
# or when the latest attempt is explicitly failed.
replace_once(
'''                        {(order.payment_status === "unpaid" ||
                          (order.payment_status === "failed" &&
                            order.latest_payment?.status === "failed")) && (''',
'''                        {((order.payment_status === "unpaid" &&
                          order.latest_payment === null) ||
                          (order.payment_status === "failed" &&
                            order.latest_payment?.status === "failed")) && (''',
"request button eligibility",
)

# Explain an unpaid order that already has a payment attempt.
replace_once(
'''                        {order.payment_status === "failed" &&
                          order.latest_payment?.status !== "failed" && (''',
'''                        {order.payment_status === "unpaid" &&
                          order.latest_payment !== null && (
                            <p className="rounded-lg border border-amber-200 bg-amber-50 p-3 text-xs leading-5 text-amber-900">
                              This order is marked unpaid but already has a
                              payment attempt. Do not issue another STK prompt
                              until the existing attempt has been investigated.
                            </p>
                          )}

                        {order.payment_status === "failed" &&
                          order.latest_payment?.status !== "failed" && (''',
"unpaid order with existing attempt warning",
)

if updated == original:
    raise SystemExit("No changes were produced.")

backup_dir = root / ".patch-backups" / (
    "payment-ui-hardening-" + datetime.now().strftime("%Y%m%d-%H%M%S-%f")
)
backup_dir.mkdir(parents=True, exist_ok=False)
backup = backup_dir / target.relative_to(root)
backup.parent.mkdir(parents=True, exist_ok=True)
shutil.copy2(target, backup)

try:
    target.write_text(updated)
except Exception:
    target.write_text(original)
    raise

print("Payment UI safety corrections applied.")
print(f"Backup: {backup}")
